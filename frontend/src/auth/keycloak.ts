import { App as CapacitorApp, type URLOpenListenerEvent } from '@capacitor/app';
import { Browser } from '@capacitor/browser';
import { getRuntimeConfig, isKeycloakConfigured, type RuntimeEnv } from '../config/runtime';
import type { AuthUser, TransientPermissions } from '../types/api';
import { reportBackendDisconnected } from '../utils/connectionStatus';
import {
  clearBiometricVault,
  enrollOfflineTokenWithBiometrics,
  getBiometricVaultStatus,
  isNativeWrapperApp,
  rotateVaultedOfflineToken,
  unlockOfflineTokenWithBiometrics,
  type BiometricAvailability,
} from './biometricVault';

// Only ephemeral PKCE handshake state crosses the OAuth2 redirect via sessionStorage
// and is deleted immediately on callback. User data, access tokens, and permissions remain strictly transient in memory.
const EPHEMERAL_PKCE_KEYS = {
  pkceVerifier: 'kc_pkce_verifier',
  oauthState: 'kc_oauth_state',
  offlineRequested: 'kc_offline_requested',
  offlineFallbackDone: 'kc_offline_fallback_done',
  autoRedirectLog: 'kc_auto_redirect_log',
};

const AUTO_REDIRECT_WINDOW_MS = 30_000;
const AUTO_REDIRECT_MAX_ATTEMPTS = 2;

function canAutoRedirect(): boolean {
  try {
    const raw = sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.autoRedirectLog);
    const now = Date.now();
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    const recent = Array.isArray(parsed)
      ? parsed.filter((ts): ts is number => typeof ts === 'number' && now - ts < AUTO_REDIRECT_WINDOW_MS)
      : [];
    if (recent.length >= AUTO_REDIRECT_MAX_ATTEMPTS) {
      return false;
    }
    recent.push(now);
    sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.autoRedirectLog, JSON.stringify(recent));
    return true;
  } catch {
    return false;
  }
}

function resetAutoRedirectGuard(): void {
  try {
    sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.autoRedirectLog);
  } catch {
    // Ignore storage access errors
  }
}

interface MemoryAuthSession {
  accessToken: string;
  refreshToken: string | null;
  idToken: string | null;
  expiresAt: number;
  offlineScopeGranted: boolean;
  user: AuthUser;
  permissions: TransientPermissions;
}

export interface AuthInitResult {
  configured: boolean;
  authenticated: boolean;
  biometricLocked: boolean;
  biometricStatus: BiometricAvailability;
  user: AuthUser | null;
  permissions: TransientPermissions | null;
  error: string | null;
}

export class OfflineSessionExpiredError extends Error {
  code = 'OFFLINE_SESSION_EXPIRED' as const;
  constructor(message = 'Keycloak offline idle session expired or was revoked.') {
    super(message);
  }
}

let memorySession: MemoryAuthSession | null = null;
let refreshInFlight: Promise<string | null> | null = null;
let pendingNativePkce: {
  state: string;
  verifier: string;
  offlineRequested: boolean;
} | null = null;
let nativeCallbackListenerRegistered = false;
let nativeCallbackHandler: ((result: AuthInitResult) => void) | null = null;

function base64UrlEncode(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function generateRandomString(byteLength = 32): string {
  const array = new Uint8Array(byteLength);
  window.crypto.getRandomValues(array);
  return base64UrlEncode(array);
}

async function generateCodeChallenge(verifier: string): Promise<string> {
  const encoded = new TextEncoder().encode(verifier);
  const digest = await window.crypto.subtle.digest('SHA-256', encoded);
  return base64UrlEncode(new Uint8Array(digest));
}

function getEndpoints(cfg: RuntimeEnv = getRuntimeConfig()) {
  const base = `${cfg.KEYCLOAK_URL}/realms/${encodeURIComponent(cfg.KEYCLOAK_REALM)}/protocol/openid-connect`;
  return {
    cfg,
    authorizeUrl: `${base}/auth`,
    tokenUrl: `${base}/token`,
    userinfoUrl: `${base}/userinfo`,
    revokeUrl: `${base}/revoke`,
    logoutUrl: `${base}/logout`,
  };
}

function getRedirectUri(cfg: RuntimeEnv): string {
  if (isNativeWrapperApp()) {
    return cfg.NATIVE_REDIRECT_URI || 'com.phedron.orderhub://oauth2redirect';
  }
  return `${window.location.origin}/`;
}

function isMatchingNativeRedirectUrl(incomingUrl: string, expectedRedirectUri: string): boolean {
  try {
    const incoming = new URL(incomingUrl);
    const expected = new URL(expectedRedirectUri);
    return (
      incoming.protocol === expected.protocol &&
      incoming.host === expected.host &&
      incoming.pathname.replace(/\/+$/, '') === expected.pathname.replace(/\/+$/, '')
    );
  } catch {
    return incomingUrl.startsWith(expectedRedirectUri);
  }
}

interface RawUserInfoPayload {
  sub?: string;
  preferred_username?: string;
  name?: string;
  email?: string;
  groups?: unknown;
  roles?: unknown;
  permissions?: unknown;
  realm_access?: { roles?: unknown };
  resource_access?: Record<string, { roles?: unknown }>;
}

function extractPermissionsFromUserInfo(
  userinfo: RawUserInfoPayload,
  cfg: RuntimeEnv
): TransientPermissions {
  const roleSet = new Set<string>();

  if (userinfo.resource_access && typeof userinfo.resource_access === 'object') {
    for (const resourceId of [cfg.ORDER_MANAGER_RESOURCE_ID, cfg.KEYCLOAK_CLIENT_ID]) {
      const resourceEntry = userinfo.resource_access[resourceId];
      if (resourceEntry && Array.isArray(resourceEntry.roles)) {
        resourceEntry.roles.forEach((r) => roleSet.add(String(r)));
      }
    }
  }

  if (Array.isArray(userinfo.roles)) {
    userinfo.roles.forEach((r) => roleSet.add(String(r)));
  }

  if (Array.isArray(userinfo.permissions)) {
    userinfo.permissions.forEach((r) => roleSet.add(String(r)));
  }

  if (userinfo.realm_access && Array.isArray(userinfo.realm_access.roles)) {
    userinfo.realm_access.roles.forEach((r) => roleSet.add(String(r)));
  }

  const groups = Array.isArray(userinfo.groups)
    ? userinfo.groups.map((g) => String(g))
    : [];

  const requiredRole = cfg.ORDER_MANAGER_ROLE;
  const prefixedRole = `${cfg.ORDER_MANAGER_RESOURCE_ID}:${requiredRole}`;
  const orderManagerOperator = roleSet.has(requiredRole) || roleSet.has(prefixedRole);

  const adminRole = cfg.ADMIN_ROLE;
  const prefixedAdminRole = `${cfg.ORDER_MANAGER_RESOURCE_ID}:${adminRole}`;
  const pacAdmin = roleSet.has(adminRole) || roleSet.has(prefixedAdminRole);

  return {
    orderManagerOperator,
    pacAdmin,
    roles: Array.from(roleSet),
    groups,
  };
}

async function fetchTransientUserInfo(
  accessToken: string,
  cfg: RuntimeEnv
): Promise<{ user: AuthUser; permissions: TransientPermissions }> {
  const { userinfoUrl } = getEndpoints(cfg);
  let response: Response;
  try {
    response = await fetch(userinfoUrl, {
      method: 'GET',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        Accept: 'application/json',
      },
    });
  } catch (err) {
    reportBackendDisconnected(err instanceof Error ? err.message : 'Network error');
    throw err;
  }

  if (!response.ok) {
    throw new Error(`Keycloak UserInfo query failed (${response.status}).`);
  }

  const payload = (await response.json()) as RawUserInfoPayload;
  const user: AuthUser = {
    sub: payload.sub || '',
    preferred_username: payload.preferred_username,
    name: payload.name,
    email: payload.email,
  };
  const permissions = extractPermissionsFromUserInfo(payload, cfg);
  return { user, permissions };
}

function clearEphemeralPkceState(): void {
  pendingNativePkce = null;
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.oauthState);
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.pkceVerifier);
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.offlineRequested);
}

export function clearAuthSession(): void {
  memorySession = null;
  clearEphemeralPkceState();
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.offlineFallbackDone);
}

export function getCurrentAccessToken(): string | null {
  if (!memorySession) return null;
  if (Date.now() >= memorySession.expiresAt - 5_000) return null;
  return memorySession.accessToken;
}

export function getTransientSessionSnapshot(): {
  user: AuthUser | null;
  permissions: TransientPermissions | null;
  hasRefreshToken: boolean;
  offlineScopeGranted: boolean;
} {
  return {
    user: memorySession?.user ?? null,
    permissions: memorySession?.permissions ?? null,
    hasRefreshToken: Boolean(memorySession?.refreshToken),
    offlineScopeGranted: Boolean(memorySession?.offlineScopeGranted),
  };
}

export async function loginWithKeycloak(options?: {
  skipOfflineScope?: boolean;
}): Promise<void> {
  const { cfg, authorizeUrl } = getEndpoints();
  if (!isKeycloakConfigured(cfg)) {
    throw new Error('Keycloak runtime configuration is missing.');
  }

  const state = generateRandomString(16);
  const verifier = generateRandomString(32);
  const challenge = await generateCodeChallenge(verifier);
  const requestOffline =
    !options?.skipOfflineScope && isNativeWrapperApp() && cfg.KEYCLOAK_OFFLINE_ACCESS;

  if (options?.skipOfflineScope) {
    sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.offlineFallbackDone, '1');
  }

  pendingNativePkce = {
    state,
    verifier,
    offlineRequested: requestOffline,
  };
  sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.oauthState, state);
  sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.pkceVerifier, verifier);
  sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.offlineRequested, requestOffline ? '1' : '0');

  const redirectUri = getRedirectUri(cfg);
  const scope = requestOffline
    ? 'openid profile email offline_access'
    : 'openid profile email';

  const params = new URLSearchParams({
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    redirect_uri: redirectUri,
    response_type: 'code',
    scope,
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
  });

  const authRequestUrl = `${authorizeUrl}?${params.toString()}`;
  if (isNativeWrapperApp()) {
    await Browser.open({ url: authRequestUrl, presentationStyle: 'popover' });
  } else {
    window.location.assign(authRequestUrl);
  }
}

async function completeOAuthCodeCallback(url: URL, cfg: RuntimeEnv): Promise<AuthInitResult> {
  const code = url.searchParams.get('code');
  const returnedState = url.searchParams.get('state');
  const authError = url.searchParams.get('error');
  const authErrorDesc = url.searchParams.get('error_description');

  const biometricStatus = await getBiometricVaultStatus();

  if (authError) {
    const wasOfflineRequested =
      pendingNativePkce?.offlineRequested ||
      sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.offlineRequested) === '1';
    const fallbackDone =
      sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.offlineFallbackDone) === '1';
    clearEphemeralPkceState();

    // If Keycloak client lacks optional `offline_access` scope, fall back once to standard scope
    if (authError === 'invalid_scope' && wasOfflineRequested && !fallbackDone) {
      await loginWithKeycloak({ skipOfflineScope: true });
      return {
        configured: true,
        authenticated: false,
        biometricLocked: false,
        biometricStatus,
        user: null,
        permissions: null,
        error: null,
      };
    }

    clearAuthSession();
    return {
      configured: true,
      authenticated: false,
      biometricLocked: biometricStatus.supported && biometricStatus.enrolled,
      biometricStatus,
      user: null,
      permissions: null,
      error: authErrorDesc || authError,
    };
  }

  if (!code) {
    return {
      configured: true,
      authenticated: false,
      biometricLocked: biometricStatus.supported && biometricStatus.enrolled,
      biometricStatus,
      user: null,
      permissions: null,
      error: 'Authorization callback did not return an authorization code.',
    };
  }

  const expectedState =
    pendingNativePkce?.state || sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.oauthState);
  const verifier =
    pendingNativePkce?.verifier || sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.pkceVerifier);
  const wasOfflineRequested =
    pendingNativePkce?.offlineRequested ||
    sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.offlineRequested) === '1';
  clearEphemeralPkceState();

  if (!expectedState || !verifier || returnedState !== expectedState) {
    clearAuthSession();
    return {
      configured: true,
      authenticated: false,
      biometricLocked: biometricStatus.supported && biometricStatus.enrolled,
      biometricStatus,
      user: null,
      permissions: null,
      error: 'OIDC PKCE state verification failed.',
    };
  }

  const { tokenUrl } = getEndpoints(cfg);
  const body = new URLSearchParams({
    grant_type: 'authorization_code',
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    code,
    redirect_uri: getRedirectUri(cfg),
    code_verifier: verifier,
  });

  let tokenResp: Response;
  try {
    tokenResp = await fetch(tokenUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString(),
    });
  } catch (err) {
    reportBackendDisconnected(err instanceof Error ? err.message : 'Network error');
    clearAuthSession();
    throw err;
  }

  if (!tokenResp.ok) {
    clearAuthSession();
    return {
      configured: true,
      authenticated: false,
      biometricLocked: biometricStatus.supported && biometricStatus.enrolled,
      biometricStatus,
      user: null,
      permissions: null,
      error: `Keycloak token exchange failed (${tokenResp.status}).`,
    };
  }

  const tokenData = (await tokenResp.json()) as {
    access_token: string;
    refresh_token?: string;
    id_token?: string;
    expires_in?: number;
    scope?: string;
  };

  // Query user attributes and permissions strictly from Keycloak UserInfo endpoint (never ID token)
  const { user, permissions } = await fetchTransientUserInfo(tokenData.access_token, cfg);
  const grantedScopes = (tokenData.scope || '').split(/\s+/).filter(Boolean);
  const offlineScopeGranted =
    wasOfflineRequested &&
    (grantedScopes.length === 0 || grantedScopes.includes('offline_access'));

  memorySession = {
    accessToken: tokenData.access_token,
    refreshToken: tokenData.refresh_token ?? null,
    idToken: tokenData.id_token ?? null,
    expiresAt: Date.now() + (tokenData.expires_in ?? 300) * 1000,
    offlineScopeGranted,
    user,
    permissions,
  };

  resetAutoRedirectGuard();
  return {
    configured: true,
    authenticated: true,
    biometricLocked: false,
    biometricStatus,
    user,
    permissions,
    error: null,
  };
}

export async function refreshKeycloakToken(): Promise<string | null> {
  if (!memorySession?.refreshToken) return null;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    const currentRefreshToken = memorySession?.refreshToken;
    const prevOfflineGranted = memorySession?.offlineScopeGranted ?? false;
    if (!currentRefreshToken) return null;

    const { cfg, tokenUrl } = getEndpoints();
    if (!isKeycloakConfigured(cfg)) return null;

    try {
      const body = new URLSearchParams({
        grant_type: 'refresh_token',
        client_id: cfg.KEYCLOAK_CLIENT_ID,
        refresh_token: currentRefreshToken,
      });

      const response = await fetch(tokenUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: body.toString(),
      });

      if (!response.ok) {
        clearAuthSession();
        return null;
      }

      const data = (await response.json()) as {
        access_token: string;
        refresh_token?: string;
        id_token?: string;
        expires_in?: number;
      };

      const { user, permissions } = await fetchTransientUserInfo(data.access_token, cfg);
      const nextRefreshToken = data.refresh_token ?? currentRefreshToken;
      if (data.refresh_token && data.refresh_token !== currentRefreshToken) {
        await rotateVaultedOfflineToken({
          refreshToken: data.refresh_token,
          hintUsername: user.preferred_username || user.name || user.email,
        });
      }

      memorySession = {
        accessToken: data.access_token,
        refreshToken: nextRefreshToken,
        idToken: data.id_token ?? memorySession?.idToken ?? null,
        expiresAt: Date.now() + (data.expires_in ?? 300) * 1000,
        offlineScopeGranted: prevOfflineGranted,
        user,
        permissions,
      };
      return data.access_token;
    } catch (err) {
      if (err instanceof TypeError) {
        reportBackendDisconnected(err.message);
      }
      clearAuthSession();
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

export async function ensureValidAccessToken(): Promise<string | null> {
  if (!memorySession) return null;
  if (Date.now() < memorySession.expiresAt - 45_000) {
    return memorySession.accessToken;
  }
  return refreshKeycloakToken();
}

export async function enableBiometricUnlockForCurrentSession(promptStrings: {
  title: string;
  subtitle: string;
  negativeButtonText: string;
}): Promise<BiometricAvailability> {
  if (!memorySession?.refreshToken) {
    throw new Error('No active Keycloak refresh/offline token is available in memory.');
  }
  const hintUsername =
    memorySession.user.preferred_username ||
    memorySession.user.name ||
    memorySession.user.email ||
    memorySession.user.sub;

  await enrollOfflineTokenWithBiometrics({
    refreshToken: memorySession.refreshToken,
    hintUsername,
    ...promptStrings,
  });

  return getBiometricVaultStatus();
}

export async function disableBiometricUnlock(): Promise<BiometricAvailability> {
  await clearBiometricVault();
  return getBiometricVaultStatus();
}

export async function unlockSessionWithBiometrics(promptStrings: {
  title: string;
  subtitle: string;
  negativeButtonText: string;
}): Promise<{
  user: AuthUser;
  permissions: TransientPermissions;
  biometricStatus: BiometricAvailability;
}> {
  const { cfg, tokenUrl } = getEndpoints();
  if (!isKeycloakConfigured(cfg)) {
    throw new Error('Keycloak runtime configuration is missing.');
  }

  const unlocked = await unlockOfflineTokenWithBiometrics(promptStrings);
  const body = new URLSearchParams({
    grant_type: 'refresh_token',
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    refresh_token: unlocked.refreshToken,
  });

  let response: Response;
  try {
    response = await fetch(tokenUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString(),
    });
  } catch (err) {
    reportBackendDisconnected(err instanceof Error ? err.message : 'Network error');
    throw err;
  }

  if (response.status === 400 || response.status === 401) {
    await clearBiometricVault();
    clearAuthSession();
    throw new OfflineSessionExpiredError();
  }

  if (!response.ok) {
    throw new Error(`Keycloak token exchange failed (${response.status}).`);
  }

  const data = (await response.json()) as {
    access_token: string;
    refresh_token?: string;
    id_token?: string;
    expires_in?: number;
    scope?: string;
  };

  const { user, permissions } = await fetchTransientUserInfo(data.access_token, cfg);
  const nextRefreshToken = data.refresh_token ?? unlocked.refreshToken;
  if (data.refresh_token && data.refresh_token !== unlocked.refreshToken) {
    await rotateVaultedOfflineToken({
      refreshToken: data.refresh_token,
      hintUsername: user.preferred_username || user.name || user.email,
    });
  }

  const grantedScopes = (data.scope || '').split(/\s+/).filter(Boolean);
  memorySession = {
    accessToken: data.access_token,
    refreshToken: nextRefreshToken,
    idToken: data.id_token ?? null,
    expiresAt: Date.now() + (data.expires_in ?? 300) * 1000,
    offlineScopeGranted: grantedScopes.includes('offline_access') || cfg.KEYCLOAK_OFFLINE_ACCESS,
    user,
    permissions,
  };

  return {
    user,
    permissions,
    biometricStatus: await getBiometricVaultStatus(),
  };
}

export async function lockSessionWithBiometrics(): Promise<void> {
  // Wipe strictly transient tokens/user info in memory while preserving the hardware-encrypted offline token
  memorySession = null;
  clearEphemeralPkceState();
}

function ensureNativeCallbackListener(cfg: RuntimeEnv): void {
  if (!isNativeWrapperApp() || nativeCallbackListenerRegistered) return;
  nativeCallbackListenerRegistered = true;

  void CapacitorApp.addListener('appUrlOpen', async (event: URLOpenListenerEvent) => {
    const expectedRedirect = getRedirectUri(cfg);
    if (!event.url || !isMatchingNativeRedirectUrl(event.url, expectedRedirect)) {
      return;
    }

    try {
      await Browser.close();
    } catch {
      // Custom tab may already be closed
    }

    try {
      const callbackUrl = new URL(event.url);
      const result = await completeOAuthCodeCallback(callbackUrl, cfg);
      nativeCallbackHandler?.(result);
    } catch (err) {
      nativeCallbackHandler?.({
        configured: true,
        authenticated: false,
        biometricLocked: false,
        biometricStatus: await getBiometricVaultStatus(),
        user: null,
        permissions: null,
        error: err instanceof Error ? err.message : 'Native OAuth2 callback failed.',
      });
    }
  });
}

export async function initKeycloakAuth(options?: {
  onNativeAuthCallback?: (result: AuthInitResult) => void;
}): Promise<AuthInitResult> {
  const cfg = getRuntimeConfig();
  const biometricStatus = await getBiometricVaultStatus();

  if (options?.onNativeAuthCallback) {
    nativeCallbackHandler = options.onNativeAuthCallback;
  }

  if (!isKeycloakConfigured(cfg)) {
    return {
      configured: false,
      authenticated: false,
      biometricLocked: false,
      biometricStatus,
      user: null,
      permissions: null,
      error: null,
    };
  }

  if (isNativeWrapperApp()) {
    ensureNativeCallbackListener(cfg);
  }

  const url = new URL(window.location.href);
  const hasWebCallbackParams =
    url.searchParams.has('code') || url.searchParams.has('error');

  if (!isNativeWrapperApp() && hasWebCallbackParams) {
    window.history.replaceState({}, document.title, window.location.pathname);
    return completeOAuthCodeCallback(url, cfg);
  }

  if (memorySession) {
    const valid = await ensureValidAccessToken();
    if (valid && memorySession) {
      return {
        configured: true,
        authenticated: true,
        biometricLocked: false,
        biometricStatus,
        user: memorySession.user,
        permissions: memorySession.permissions,
        error: null,
      };
    }
  }

  if (isNativeWrapperApp()) {
    // In the Play Store wrapper, show the Biometric Unlock screen if enrolled,
    // or the Sign-In welcome hero cleanly instead of immediately hijacking to Chrome Custom Tabs.
    return {
      configured: true,
      authenticated: false,
      biometricLocked: biometricStatus.supported && biometricStatus.enrolled,
      biometricStatus,
      user: null,
      permissions: null,
      error: null,
    };
  }

  // Browser PWA: Initiate OIDC Authorization Code + PKCE redirect when no session exists,
  // guarded against infinite redirect loops if the IdP or backend rejects the session repeatedly.
  if (!canAutoRedirect()) {
    return {
      configured: true,
      authenticated: false,
      biometricLocked: false,
      biometricStatus,
      user: null,
      permissions: null,
      error: 'Automatic sign-in paused to prevent a redirect loop. Please sign in manually.',
    };
  }
  await loginWithKeycloak();
  return {
    configured: true,
    authenticated: false,
    biometricLocked: false,
    biometricStatus,
    user: null,
    permissions: null,
    error: null,
  };
}

async function revokeTokenAtKeycloak(
  token: string,
  tokenTypeHint: 'refresh_token' | 'access_token'
): Promise<void> {
  const { cfg, revokeUrl } = getEndpoints();
  if (!isKeycloakConfigured(cfg)) return;

  try {
    const body = new URLSearchParams({
      client_id: cfg.KEYCLOAK_CLIENT_ID,
      token,
      token_type_hint: tokenTypeHint,
    });
    await fetch(revokeUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString(),
      keepalive: true,
    });
  } catch {
    // Best-effort revocation; proceed with session termination
  }
}

export async function terminateSessionOnInactivity(): Promise<void> {
  const snapshot = memorySession;
  const { cfg, logoutUrl } = getEndpoints();
  clearAuthSession();

  if (!snapshot || !isKeycloakConfigured(cfg)) return;

  if (snapshot.refreshToken) {
    await revokeTokenAtKeycloak(snapshot.refreshToken, 'refresh_token');
    try {
      const logoutBody = new URLSearchParams({
        client_id: cfg.KEYCLOAK_CLIENT_ID,
        refresh_token: snapshot.refreshToken,
      });
      await fetch(logoutUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: logoutBody.toString(),
        keepalive: true,
      });
    } catch {
      // Ignore network errors during background session termination
    }
  } else if (snapshot.accessToken) {
    await revokeTokenAtKeycloak(snapshot.accessToken, 'access_token');
  }
}

export async function logoutFromKeycloak(): Promise<void> {
  const snapshot = memorySession;
  const { cfg, logoutUrl } = getEndpoints();
  clearAuthSession();
  await clearBiometricVault();

  if (!isKeycloakConfigured(cfg)) return;

  if (snapshot?.refreshToken) {
    await revokeTokenAtKeycloak(snapshot.refreshToken, 'refresh_token');
    try {
      const body = new URLSearchParams({
        client_id: cfg.KEYCLOAK_CLIENT_ID,
        refresh_token: snapshot.refreshToken,
      });
      await fetch(logoutUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: body.toString(),
        keepalive: true,
      });
    } catch {
      // Proceed cleanly
    }
  }

  if (isNativeWrapperApp()) {
    return;
  }

  const params = new URLSearchParams({
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    post_logout_redirect_uri: getRedirectUri(cfg),
  });
  if (snapshot?.idToken) {
    params.set('id_token_hint', snapshot.idToken);
  }
  window.location.assign(`${logoutUrl}?${params.toString()}`);
}

export function startSessionLifecycleMonitor(handlers: {
  onSessionRefreshed: (user: AuthUser, permissions: TransientPermissions) => void;
  onSessionTerminated: (reason: 'inactivity' | 'expired' | 'biometric_locked') => void;
}): () => void {
  const cfg = getRuntimeConfig();
  const idleTimeoutMs = cfg.SESSION_IDLE_TIMEOUT_SECONDS * 1000;
  let lastActivityAt = Date.now();
  let lastRecordedThrottle = 0;
  let stopped = false;

  const markActivity = () => {
    const now = Date.now();
    if (now - lastRecordedThrottle < 5000) return;
    lastRecordedThrottle = now;
    lastActivityAt = now;
  };

  const activityEvents: Array<keyof WindowEventMap> = [
    'pointerdown',
    'keydown',
    'scroll',
    'touchstart',
  ];
  activityEvents.forEach((evt) => window.addEventListener(evt, markActivity, { passive: true }));

  const evaluateLifecycle = async () => {
    if (stopped || !memorySession) return;

    const now = Date.now();
    if (now - lastActivityAt >= idleTimeoutMs) {
      stopped = true;
      const biometricStatus = await getBiometricVaultStatus();
      if (isNativeWrapperApp() && biometricStatus.enrolled) {
        // Lock locally behind biometrics while keeping the Keycloak offline token vaulted up to Keycloak Offline Idle
        await lockSessionWithBiometrics();
        handlers.onSessionTerminated('biometric_locked');
      } else {
        await terminateSessionOnInactivity();
        handlers.onSessionTerminated('inactivity');
      }
      return;
    }

    // Active user: proactively refresh token 45s before expiration
    if (now >= memorySession.expiresAt - 45_000) {
      const newToken = await refreshKeycloakToken();
      if (!newToken || !memorySession) {
        stopped = true;
        const biometricStatus = await getBiometricVaultStatus();
        if (isNativeWrapperApp() && biometricStatus.enrolled) {
          await lockSessionWithBiometrics();
          handlers.onSessionTerminated('biometric_locked');
        } else {
          clearAuthSession();
          handlers.onSessionTerminated('expired');
        }
        return;
      }
      handlers.onSessionRefreshed(memorySession.user, memorySession.permissions);
    }
  };

  const timer = window.setInterval(() => {
    void evaluateLifecycle();
  }, 10_000);

  let appStateHandle: { remove: () => Promise<void> } | null = null;
  if (isNativeWrapperApp()) {
    void CapacitorApp.addListener('appStateChange', ({ isActive }) => {
      if (isActive && !stopped) {
        void evaluateLifecycle();
      }
    }).then((handle) => {
      appStateHandle = handle;
    });
  }

  return () => {
    stopped = true;
    window.clearInterval(timer);
    activityEvents.forEach((evt) => window.removeEventListener(evt, markActivity));
    if (appStateHandle) {
      void appStateHandle.remove();
    }
  };
}
