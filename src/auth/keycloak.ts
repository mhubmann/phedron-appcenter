import { getRuntimeConfig, isKeycloakConfigured, type RuntimeEnv } from '../config/runtime';
import type { AuthUser, TransientPermissions } from '../types/api';

// Only ephemeral PKCE handshake state crosses the OAuth2 redirect via sessionStorage
// and is deleted immediately on callback. User data, tokens, and permissions remain strictly transient in memory.
const EPHEMERAL_PKCE_KEYS = {
  pkceVerifier: 'kc_pkce_verifier',
  oauthState: 'kc_oauth_state',
};

interface MemoryAuthSession {
  accessToken: string;
  refreshToken: string | null;
  idToken: string | null;
  expiresAt: number;
  user: AuthUser;
  permissions: TransientPermissions;
}

let memorySession: MemoryAuthSession | null = null;
let refreshInFlight: Promise<string | null> | null = null;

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
  const response = await fetch(userinfoUrl, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${accessToken}`,
      Accept: 'application/json',
    },
  });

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

export function clearAuthSession(): void {
  memorySession = null;
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.oauthState);
  sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.pkceVerifier);
}

export function getTransientSessionSnapshot(): {
  user: AuthUser | null;
  permissions: TransientPermissions | null;
} {
  return {
    user: memorySession?.user ?? null,
    permissions: memorySession?.permissions ?? null,
  };
}

export async function loginWithKeycloak(): Promise<void> {
  const { cfg, authorizeUrl } = getEndpoints();
  if (!isKeycloakConfigured(cfg)) {
    throw new Error('Keycloak runtime configuration is missing.');
  }

  const state = generateRandomString(16);
  const verifier = generateRandomString(32);
  const challenge = await generateCodeChallenge(verifier);

  sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.oauthState, state);
  sessionStorage.setItem(EPHEMERAL_PKCE_KEYS.pkceVerifier, verifier);

  const redirectUri = `${window.location.origin}/`;
  const params = new URLSearchParams({
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    redirect_uri: redirectUri,
    response_type: 'code',
    scope: 'openid profile email',
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
  });

  window.location.assign(`${authorizeUrl}?${params.toString()}`);
}

export async function refreshKeycloakToken(): Promise<string | null> {
  if (!memorySession?.refreshToken) return null;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    const currentRefreshToken = memorySession?.refreshToken;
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
      memorySession = {
        accessToken: data.access_token,
        refreshToken: data.refresh_token ?? currentRefreshToken,
        idToken: data.id_token ?? memorySession?.idToken ?? null,
        expiresAt: Date.now() + (data.expires_in ?? 300) * 1000,
        user,
        permissions,
      };
      return data.access_token;
    } catch {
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

export async function initKeycloakAuth(): Promise<{
  configured: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  permissions: TransientPermissions | null;
  error: string | null;
}> {
  const cfg = getRuntimeConfig();
  if (!isKeycloakConfigured(cfg)) {
    return {
      configured: false,
      authenticated: false,
      user: null,
      permissions: null,
      error: null,
    };
  }

  const url = new URL(window.location.href);
  const code = url.searchParams.get('code');
  const returnedState = url.searchParams.get('state');
  const authError = url.searchParams.get('error');

  if (authError) {
    window.history.replaceState({}, document.title, window.location.pathname);
    clearAuthSession();
    return {
      configured: true,
      authenticated: false,
      user: null,
      permissions: null,
      error: url.searchParams.get('error_description') || authError,
    };
  }

  if (code) {
    const expectedState = sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.oauthState);
    const verifier = sessionStorage.getItem(EPHEMERAL_PKCE_KEYS.pkceVerifier);
    sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.oauthState);
    sessionStorage.removeItem(EPHEMERAL_PKCE_KEYS.pkceVerifier);
    window.history.replaceState({}, document.title, window.location.pathname);

    if (!expectedState || !verifier || returnedState !== expectedState) {
      clearAuthSession();
      return {
        configured: true,
        authenticated: false,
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
      redirect_uri: `${window.location.origin}/`,
      code_verifier: verifier,
    });

    const tokenResp = await fetch(tokenUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString(),
    });

    if (!tokenResp.ok) {
      clearAuthSession();
      return {
        configured: true,
        authenticated: false,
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
    };

    // Query user attributes and permissions strictly from Keycloak UserInfo endpoint (never ID token)
    const { user, permissions } = await fetchTransientUserInfo(tokenData.access_token, cfg);

    memorySession = {
      accessToken: tokenData.access_token,
      refreshToken: tokenData.refresh_token ?? null,
      idToken: tokenData.id_token ?? null,
      expiresAt: Date.now() + (tokenData.expires_in ?? 300) * 1000,
      user,
      permissions,
    };

    return {
      configured: true,
      authenticated: true,
      user,
      permissions,
      error: null,
    };
  }

  if (memorySession) {
    const valid = await ensureValidAccessToken();
    if (valid && memorySession) {
      return {
        configured: true,
        authenticated: true,
        user: memorySession.user,
        permissions: memorySession.permissions,
        error: null,
      };
    }
  }

  // Initiate OIDC Authorization Code + PKCE login when no transient session exists in memory
  await loginWithKeycloak();
  return {
    configured: true,
    authenticated: false,
    user: null,
    permissions: null,
    error: null,
  };
}

async function revokeTokenAtKeycloak(token: string, tokenTypeHint: 'refresh_token' | 'access_token'): Promise<void> {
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
      // Proceed to RP-initiated end-session redirect
    }
  }

  const params = new URLSearchParams({
    client_id: cfg.KEYCLOAK_CLIENT_ID,
    post_logout_redirect_uri: `${window.location.origin}/`,
  });
  if (snapshot?.idToken) {
    params.set('id_token_hint', snapshot.idToken);
  }
  window.location.assign(`${logoutUrl}?${params.toString()}`);
}

export function startSessionLifecycleMonitor(handlers: {
  onSessionRefreshed: (user: AuthUser, permissions: TransientPermissions) => void;
  onSessionTerminated: (reason: 'inactivity' | 'expired') => void;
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

  const timer = window.setInterval(async () => {
    if (stopped || !memorySession) return;

    const now = Date.now();
    if (now - lastActivityAt >= idleTimeoutMs) {
      stopped = true;
      await terminateSessionOnInactivity();
      handlers.onSessionTerminated('inactivity');
      return;
    }

    // Active user: proactively refresh token 45s before expiration
    if (now >= memorySession.expiresAt - 45_000) {
      const newToken = await refreshKeycloakToken();
      if (!newToken || !memorySession) {
        stopped = true;
        clearAuthSession();
        handlers.onSessionTerminated('expired');
        return;
      }
      handlers.onSessionRefreshed(memorySession.user, memorySession.permissions);
    }
  }, 10_000);

  return () => {
    stopped = true;
    window.clearInterval(timer);
    activityEvents.forEach((evt) => window.removeEventListener(evt, markActivity));
  };
}
