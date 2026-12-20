import React, { useCallback, useEffect, useState } from 'react';
import { Fingerprint, Lock, LogIn, LogOut, ShieldAlert, X } from 'lucide-react';
import { apiClient } from './api/client';
import {
  clearBiometricVault,
  getBiometricVaultStatus,
  isNativeWrapperApp,
  type BiometricAvailability,
} from './auth/biometricVault';
import {
  clearAuthSession,
  disableBiometricUnlock,
  enableBiometricUnlockForCurrentSession,
  getTransientSessionSnapshot,
  initKeycloakAuth,
  lockSessionWithBiometrics,
  loginWithKeycloak,
  logoutFromKeycloak,
  OfflineSessionExpiredError,
  startSessionLifecycleMonitor,
  unlockSessionWithBiometrics,
  type AuthInitResult,
} from './auth/keycloak';
import { AdminPanel } from './components/AdminPanel';
import { AppHub } from './components/AppHub';
import { CatalogCustomersView } from './components/CatalogCustomersView';
import { ManualView } from './components/ManualView';
import { OfflineIndicator } from './components/OfflineIndicator';
import { OrderManagerPanel } from './components/OrderManagerPanel';
import { PhedronHeroLogo, PhedronMark, PhedronWireframeBackdrop } from './components/PhedronBrand';
import { PWAInstallButton } from './components/PWAInstallButton';
import { RunHistoryView } from './components/RunHistoryView';
import { UserMenu } from './components/UserMenu';
import { ServerDisconnectIcon } from './components/icons/ServerDisconnectIcon';
import { getRuntimeConfig } from './config/runtime';
import { usePreferences } from './contexts/PreferencesContext';
import { useConnectionStatus } from './hooks/useConnectionStatus';
import { flushTelemetryQueue } from './telemetry/otel';
import { subscribeAuthAccessEvents, type AuthBlockReason } from './utils/authAccess';
import { checkBackendHealth } from './utils/connectionStatus';
import type {
  AreaProfile,
  Article,
  AuthUser,
  BusinessProfile,
  Customer,
  SimulationRun,
  TransientPermissions,
} from './types/api';

type ActiveView = 'hub' | 'order-manager' | 'catalog' | 'history' | 'admin' | 'manual';

export default function App() {
  const { t } = usePreferences();

  const [view, setView] = useState<ActiveView>('hub');
  const [authReady, setAuthReady] = useState(false);
  const [keycloakConfigured, setKeycloakConfigured] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [permissions, setPermissions] = useState<TransientPermissions | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [terminatedReason, setTerminatedReason] = useState<
    'inactivity' | 'expired' | 'biometric_locked' | null
  >(null);
  const [blockedReason, setBlockedReason] = useState<AuthBlockReason | null>(null);
  const [biometricStatus, setBiometricStatus] = useState<BiometricAvailability>({
    supported: false,
    enrolled: false,
    biometryLabel: 'Biometrics',
    hintUsername: null,
    reason: null,
  });
  const [biometricLocked, setBiometricLocked] = useState(false);
  const [biometricBusy, setBiometricBusy] = useState(false);
  const [biometricFeedback, setBiometricFeedback] = useState<string | null>(null);
  const [biometricBannerDismissed, setBiometricBannerDismissed] = useState(false);

  const [areaProfiles, setAreaProfiles] = useState<AreaProfile[]>([]);
  const [businessProfiles, setBusinessProfiles] = useState<BusinessProfile[]>([]);
  const [articles, setArticles] = useState<Article[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [activeRun, setActiveRun] = useState<SimulationRun | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState<string | null>(null);

  const runtimeCfg = getRuntimeConfig();
  const { browserOnline, backendState } = useConnectionStatus();
  const isDisconnected = !browserOnline || (Boolean(runtimeCfg.API_BASE_URL) && backendState === 'disconnected');

  const clearTransientWorkspace = useCallback(() => {
    setUser(null);
    setPermissions(null);
    setAuthenticated(false);
    setAreaProfiles([]);
    setBusinessProfiles([]);
    setArticles([]);
    setCustomers([]);
    setRuns([]);
    setActiveRun(null);
    setView((prev) => (prev === 'admin' ? 'hub' : prev));
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    if (!runtimeCfg.API_BASE_URL) return;
    setLoadingData(true);
    setDataError(null);
    try {
      const [profilesRes, businessRes, articlesRes, customersRes, runsRes] = await Promise.all([
        apiClient.getAreaProfiles().catch(() => [] as AreaProfile[]),
        apiClient.getBusinessProfiles().catch(() => [] as BusinessProfile[]),
        apiClient.getArticles().catch(() => [] as Article[]),
        apiClient.getCustomers().catch(() => [] as Customer[]),
        apiClient.getSimulations(),
      ]);
      setAreaProfiles(profilesRes);
      setBusinessProfiles(businessRes);
      setArticles(articlesRes);
      setCustomers(customersRes);
      setRuns(runsRes);
      setActiveRun((prev) => {
        if (runsRes.length === 0) return null;
        if (prev) {
          const refreshed = runsRes.find((r) => r.id === prev.id);
          if (refreshed) return refreshed;
        }
        return runsRes.find((r) => r.status === 'running') ?? runsRes[0];
      });
    } catch (err) {
      setDataError(err instanceof Error ? err.message : 'Unable to load workspace data.');
    } finally {
      setLoadingData(false);
    }
  }, [runtimeCfg.API_BASE_URL]);

  const applyAuthResult = useCallback(
    (result: AuthInitResult) => {
      setKeycloakConfigured(result.configured);
      setAuthenticated(result.authenticated);
      setBiometricLocked(result.biometricLocked);
      setBiometricStatus(result.biometricStatus);
      setUser(result.user);
      setPermissions(result.permissions);
      setAuthError(result.error);
      setAuthReady(true);

      if (result.authenticated) {
        setTerminatedReason(null);
        setBiometricFeedback(null);
        void flushTelemetryQueue();
        if (
          (result.permissions?.orderManagerOperator || result.permissions?.pacAdmin) &&
          runtimeCfg.API_BASE_URL
        ) {
          void loadWorkspaceData();
        }
      }
    },
    [loadWorkspaceData, runtimeCfg.API_BASE_URL]
  );

  useEffect(() => {
    let mounted = true;
    void (async () => {
      try {
        const result = await initKeycloakAuth({
          onNativeAuthCallback: (callbackResult) => {
            if (!mounted) return;
            applyAuthResult(callbackResult);
          },
        });
        if (!mounted) return;
        applyAuthResult(result);
      } catch (err) {
        if (!mounted) return;
        setAuthError(err instanceof Error ? err.message : 'Authentication initialization failed.');
        setAuthReady(true);
      }
    })();

    return () => {
      mounted = false;
    };
  }, [applyAuthResult]);

  useEffect(() => {
    if (!runtimeCfg.API_BASE_URL) return;
    void checkBackendHealth();
  }, [runtimeCfg.API_BASE_URL]);

  useEffect(() => {
    if (!authenticated || !keycloakConfigured) return;

    return startSessionLifecycleMonitor({
      onSessionRefreshed: (refreshedUser, refreshedPermissions) => {
        setUser(refreshedUser);
        setPermissions(refreshedPermissions);
      },
      onSessionTerminated: (reason) => {
        clearTransientWorkspace();
        setTerminatedReason(reason);
        if (reason === 'biometric_locked') {
          setBiometricLocked(true);
          void getBiometricVaultStatus().then(setBiometricStatus);
        }
      },
    });
  }, [authenticated, keycloakConfigured, clearTransientWorkspace]);

  useEffect(() => {
    return subscribeAuthAccessEvents((event) => {
      if (event.type === 'blocked') {
        clearAuthSession();
        clearTransientWorkspace();
        setBiometricLocked(false);
        setTerminatedReason(null);
        setBlockedReason(event.reason);
      } else if (event.type === 'unauthorized') {
        clearAuthSession();
        clearTransientWorkspace();
        setBiometricLocked(false);
        setBlockedReason(null);
        setTerminatedReason('expired');
      }
    });
  }, [clearTransientWorkspace]);

  const handleEnableBiometrics = useCallback(async () => {
    if (biometricBusy) return;
    setBiometricFeedback(null);
    const snapshot = getTransientSessionSnapshot();
    if (!snapshot.hasRefreshToken) {
      setBiometricFeedback(t('bio.errUnavailable'));
      return;
    }

    setBiometricBusy(true);
    try {
      const updated = await enableBiometricUnlockForCurrentSession({
        title: t('bio.promptEnrollTitle'),
        subtitle: t('bio.promptEnrollSubtitle'),
        negativeButtonText: t('bio.promptCancel'),
      });
      setBiometricStatus(updated);
      setBiometricBannerDismissed(true);
    } catch {
      setBiometricFeedback(t('bio.errFailed'));
    } finally {
      setBiometricBusy(false);
    }
  }, [biometricBusy, t]);

  const handleDisableBiometrics = useCallback(async () => {
    setBiometricFeedback(null);
    const updated = await disableBiometricUnlock();
    setBiometricStatus(updated);
  }, []);

  const handleLockWithBiometrics = useCallback(async () => {
    await lockSessionWithBiometrics();
    clearTransientWorkspace();
    setTerminatedReason('biometric_locked');
    setBiometricLocked(true);
    setBiometricStatus(await getBiometricVaultStatus());
  }, [clearTransientWorkspace]);

  const handleUnlockWithBiometrics = useCallback(async () => {
    if (biometricBusy) return;
    setBiometricBusy(true);
    setBiometricFeedback(null);
    setAuthError(null);
    try {
      const unlocked = await unlockSessionWithBiometrics({
        title: t('bio.promptUnlockTitle'),
        subtitle: t('bio.promptUnlockSubtitle'),
        negativeButtonText: t('bio.promptCancel'),
      });
      setUser(unlocked.user);
      setPermissions(unlocked.permissions);
      setBiometricStatus(unlocked.biometricStatus);
      setBiometricLocked(false);
      setTerminatedReason(null);
      setAuthenticated(true);
      if (
        (unlocked.permissions.orderManagerOperator || unlocked.permissions.pacAdmin) &&
        runtimeCfg.API_BASE_URL
      ) {
        void loadWorkspaceData();
      }
    } catch (err) {
      if (err instanceof OfflineSessionExpiredError) {
        setBiometricLocked(false);
        setTerminatedReason('expired');
        setBiometricStatus(await getBiometricVaultStatus());
        setAuthError(t('bio.offlineExpired'));
      } else {
        setBiometricFeedback(t('bio.errFailed'));
      }
    } finally {
      setBiometricBusy(false);
    }
  }, [biometricBusy, loadWorkspaceData, runtimeCfg.API_BASE_URL, t]);

  const handleClearBiometricVault = useCallback(async () => {
    await clearBiometricVault();
    setBiometricLocked(false);
    setTerminatedReason(null);
    setBiometricFeedback(null);
    setBiometricStatus(await getBiometricVaultStatus());
  }, []);

  const hasOperatorPermission = !keycloakConfigured || Boolean(permissions?.orderManagerOperator);
  const hasAdminPermission = !keycloakConfigured || Boolean(permissions?.pacAdmin);
  const hasAnyRolePermission = hasOperatorPermission || hasAdminPermission;
  const canCallApi = Boolean(
    runtimeCfg.API_BASE_URL && (!keycloakConfigured || (authenticated && hasOperatorPermission))
  );
  const canCallAdminApi = Boolean(
    runtimeCfg.API_BASE_URL && (!keycloakConfigured || (authenticated && hasAdminPermission))
  );

  useEffect(() => {
    if (view === 'admin' && !hasAdminPermission) {
      setView('hub');
    }
  }, [view, hasAdminPermission]);

  const canPollRuns = Boolean(
    runtimeCfg.API_BASE_URL &&
      !blockedReason &&
      (!keycloakConfigured || (authenticated && hasAnyRolePermission))
  );

  const refreshRunsOnly = useCallback(async () => {
    if (!canPollRuns) return;
    try {
      const runsRes = await apiClient.getSimulations();
      setRuns(runsRes);
      setActiveRun((prev) => {
        if (runsRes.length === 0) return null;
        if (prev) {
          const updated = runsRes.find((r) => r.id === prev.id);
          if (updated) return updated;
        }
        return runsRes.find((r) => r.status === 'running') ?? runsRes[0];
      });
    } catch {
      // Background polling errors are handled by connection status tracking.
    }
  }, [canPollRuns]);

  const hasActiveOrQueuedRuns = runs.some((r) => r.status === 'running' || r.status === 'queued');

  useEffect(() => {
    if (!canPollRuns || !hasActiveOrQueuedRuns) return;
    const timer = window.setInterval(() => {
      void refreshRunsOnly();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [canPollRuns, hasActiveOrQueuedRuns, refreshRunsOnly]);

  const handleRunStarted = (newRun: SimulationRun) => {
    setRuns((prev) => [newRun, ...prev.filter((r) => r.id !== newRun.id)]);
    if (newRun.status !== 'queued') {
      setActiveRun(newRun);
    }
    void refreshRunsOnly();
  };

  const handleRunUpdated = useCallback((updatedRun: SimulationRun) => {
    setActiveRun((prev) => (prev && prev.id === updatedRun.id ? updatedRun : prev));
    setRuns((prev) => prev.map((r) => (r.id === updatedRun.id ? updatedRun : r)));
  }, []);

  const handleCancelQueued = useCallback(
    async (runId: string) => {
      await apiClient.cancelSimulation(runId);
      await refreshRunsOnly();
    },
    [refreshRunsOnly]
  );

  if (!authReady) {
    return (
      <div className="min-h-screen bg-[#060a0f] text-white flex items-center justify-center p-6 relative overflow-hidden">
        <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-55" />
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-b from-[#060a0f]/70 via-[#060a0f]/80 to-[#060a0f]"
        />
        <div className="relative z-10 w-full max-w-md rounded-xl border border-cyan-400/25 bg-[#080f14]/95 p-8 text-center space-y-4">
          <div className="flex flex-col items-center justify-center gap-3">
            <PhedronHeroLogo className="h-24 w-24" />
            <span className="text-base font-bold tracking-[0.22em] text-white uppercase">
              PHEDRON
            </span>
          </div>
          <div className="text-sm text-slate-200">{t('auth.initializing')}</div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#f6f8fa] dark:bg-[#060a0f] text-[#070c12] dark:text-white flex flex-col transition-colors">
      {/* Three-Zone Top Bar Contract */}
      <header className="sticky top-0 z-30 border-b border-slate-200 dark:border-[#1a2b3c] bg-white/95 dark:bg-[#080e16]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-8 px-6 py-3.5">
          <button
            type="button"
            onClick={() => setView('hub')}
            className="inline-flex items-center gap-2.5 text-start text-base font-bold tracking-tight text-[#070c12] dark:text-white whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-600 dark:focus-visible:outline-cyan-400 rounded-md"
          >
            <PhedronMark className="h-7 w-7 shrink-0" />
            <span>{t('brand.title')}</span>
          </button>

          <nav aria-label="Primary" className="hidden md:flex items-center gap-6 text-sm font-medium">
            <button
              type="button"
              onClick={() => setView('hub')}
              className={`whitespace-nowrap shrink-0 transition-colors ${
                view === 'hub'
                  ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                  : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('nav.hub')}
            </button>
            <button
              type="button"
              onClick={() => setView('order-manager')}
              disabled={!hasOperatorPermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'order-manager'
                  ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                  : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('nav.orderManager')}
            </button>
            <button
              type="button"
              onClick={() => setView('catalog')}
              disabled={!hasOperatorPermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'catalog'
                  ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                  : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('nav.catalog')}
            </button>
            <button
              type="button"
              onClick={() => setView('history')}
              disabled={!hasAnyRolePermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'history'
                  ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                  : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('nav.history')}
            </button>
            {hasAdminPermission && (
              <button
                type="button"
                onClick={() => setView('admin')}
                className={`whitespace-nowrap shrink-0 transition-colors ${
                  view === 'admin'
                    ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                    : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('nav.admin')}
              </button>
            )}
            <button
              type="button"
              onClick={() => setView('manual')}
              className={`whitespace-nowrap shrink-0 transition-colors ${
                view === 'manual'
                  ? 'text-[#070c12] dark:text-white font-semibold underline decoration-cyan-600 dark:decoration-cyan-400 decoration-2 underline-offset-8'
                  : 'text-slate-600 dark:text-slate-300 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('nav.manual')}
            </button>
          </nav>

          <div className="flex items-center gap-3 shrink-0">
            <PWAInstallButton />
            {keycloakConfigured && !authenticated && (
              <button
                type="button"
                onClick={() => void loginWithKeycloak()}
                className="inline-flex items-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-3.5 py-2 text-xs font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors whitespace-nowrap shrink-0"
              >
                <LogIn className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden="true" />
                {t('nav.signIn')}
              </button>
            )}
            <UserMenu
              authenticated={authenticated}
              keycloakConfigured={keycloakConfigured}
              user={user}
              permissions={permissions}
              orderManagerRole={runtimeCfg.ORDER_MANAGER_ROLE}
              adminRole={runtimeCfg.ADMIN_ROLE}
              biometricSupported={biometricStatus.supported}
              biometricEnrolled={biometricStatus.enrolled}
              onEnableBiometrics={() => void handleEnableBiometrics()}
              onDisableBiometrics={() => void handleDisableBiometrics()}
              onLockWithBiometrics={() => void handleLockWithBiometrics()}
              onLogin={() => void loginWithKeycloak()}
              onLogout={() => {
                void logoutFromKeycloak().then(async () => {
                  clearTransientWorkspace();
                  setBiometricLocked(false);
                  setTerminatedReason(null);
                  setBlockedReason(null);
                  setBiometricStatus(await getBiometricVaultStatus());
                });
              }}
            />
          </div>
        </div>

        {/* Mobile navigation strip */}
        <nav
          aria-label="Mobile"
          className="flex md:hidden items-center gap-4 overflow-x-auto border-t border-slate-100 dark:border-[#1a2b3c] px-6 py-2 text-xs font-medium"
        >
          <button
            type="button"
            onClick={() => setView('hub')}
            className={`whitespace-nowrap shrink-0 ${
              view === 'hub'
                ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            {t('nav.hub')}
          </button>
          <button
            type="button"
            onClick={() => setView('order-manager')}
            disabled={!hasOperatorPermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${
              view === 'order-manager'
                ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            {t('nav.orderManager')}
          </button>
          <button
            type="button"
            onClick={() => setView('catalog')}
            disabled={!hasOperatorPermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${
              view === 'catalog'
                ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            {t('nav.catalog')}
          </button>
          <button
            type="button"
            onClick={() => setView('history')}
            disabled={!hasAnyRolePermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${
              view === 'history'
                ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            {t('nav.history')}
          </button>
          {hasAdminPermission && (
            <button
              type="button"
              onClick={() => setView('admin')}
              className={`whitespace-nowrap shrink-0 ${
                view === 'admin'
                  ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                  : 'text-slate-600 dark:text-slate-400'
              }`}
            >
              {t('nav.admin')}
            </button>
          )}
          <button
            type="button"
            onClick={() => setView('manual')}
            className={`whitespace-nowrap shrink-0 ${
              view === 'manual'
                ? 'text-cyan-700 dark:text-cyan-300 font-semibold'
                : 'text-slate-600 dark:text-slate-400'
            }`}
          >
            {t('nav.manual')}
          </button>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-8 space-y-6">
        {authError && (
          <div className="rounded-xl border border-red-300 dark:border-red-900/70 bg-red-50 dark:bg-red-950/40 px-4 py-3 text-sm text-red-900 dark:text-red-200">
            {t('auth.errorPrefix', { error: authError })}
          </div>
        )}

        {biometricFeedback && (
          <div className="rounded-xl border border-amber-300 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/40 px-4 py-3 text-sm text-amber-900 dark:text-amber-200">
            {biometricFeedback}
          </div>
        )}

        {keycloakConfigured && !authenticated && biometricLocked && (
          <div className="relative overflow-hidden rounded-xl border border-cyan-400/30 bg-[#070d14] p-7 text-white">
            <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-45" />
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-gradient-to-r from-[#060a0f]/95 via-[#060a0f]/85 to-[#060a0f]/55 rtl:bg-gradient-to-l"
            />
            <div className="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex items-start gap-5 max-w-2xl">
                <PhedronHeroLogo className="hidden sm:block h-20 w-20 shrink-0" />
                <div className="space-y-2">
                  <div className="flex items-center gap-2 font-mono text-xs font-semibold tracking-[0.18em] text-cyan-300 uppercase">
                    <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>PHEDRON</span>
                  </div>
                  <h2 className="text-xl font-semibold text-white">
                    {t('bio.lockTitle')}
                  </h2>
                  <p className="text-sm text-slate-300 leading-relaxed">
                    {t('bio.lockDesc')}
                  </p>
                  {biometricStatus.hintUsername && (
                    <p className="font-mono text-xs text-slate-300">
                      {t('bio.welcomeBack', { user: biometricStatus.hintUsername })}
                    </p>
                  )}
                  <p className="text-xs text-slate-400">
                    {t('bio.restrictedAccessNotice')}
                  </p>
                </div>
              </div>
              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 shrink-0">
                <button
                  type="button"
                  disabled={biometricBusy}
                  onClick={() => void handleUnlockWithBiometrics()}
                  className="min-h-[44px] inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-400 px-5 py-2.5 text-sm font-semibold text-[#050a0f] hover:bg-cyan-300 disabled:opacity-60 transition-colors whitespace-nowrap shrink-0"
                >
                  <Fingerprint className="h-4 w-4 shrink-0" aria-hidden="true" />
                  {biometricBusy ? t('bio.unlocking') : t('bio.unlockButton')}
                </button>
                <button
                  type="button"
                  disabled={biometricBusy}
                  onClick={() => void loginWithKeycloak()}
                  className="min-h-[44px] inline-flex items-center justify-center gap-2 rounded-lg border border-slate-600 bg-[#0b1521] px-4 py-2.5 text-sm font-medium text-white hover:border-cyan-400/50 transition-colors whitespace-nowrap shrink-0"
                >
                  <LogIn className="h-4 w-4 rtl:rotate-180 shrink-0" aria-hidden="true" />
                  {t('bio.signInSso')}
                </button>
                <button
                  type="button"
                  disabled={biometricBusy}
                  onClick={() => void handleClearBiometricVault()}
                  className="min-h-[44px] inline-flex items-center justify-center px-3 py-2 text-xs font-medium text-slate-300 hover:text-white underline-offset-4 hover:underline whitespace-nowrap shrink-0"
                >
                  {t('bio.switchAccount')}
                </button>
              </div>
            </div>
          </div>
        )}

        {keycloakConfigured &&
          !authenticated &&
          !biometricLocked &&
          !terminatedReason &&
          isNativeWrapperApp() && (
            <div className="relative overflow-hidden rounded-xl border border-cyan-400/30 bg-[#070d14] p-7 text-white">
              <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-45" />
              <div
                aria-hidden="true"
                className="absolute inset-0 bg-gradient-to-r from-[#060a0f]/95 via-[#060a0f]/85 to-[#060a0f]/55 rtl:bg-gradient-to-l"
              />
              <div className="relative z-10 flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-5 max-w-2xl">
                  <PhedronHeroLogo className="hidden sm:block h-20 w-20 shrink-0" />
                  <div className="space-y-1.5">
                    <div className="font-mono text-xs font-semibold tracking-[0.2em] text-cyan-300 uppercase">
                      PHEDRON
                    </div>
                    <h2 className="text-lg font-semibold text-white">{t('brand.title')}</h2>
                    <p className="text-sm text-slate-300 leading-relaxed">
                      {t('bio.restrictedAccessNotice')}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void loginWithKeycloak()}
                  className="min-h-[44px] inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-400 px-5 py-2.5 text-sm font-semibold text-[#050a0f] hover:bg-cyan-300 transition-colors whitespace-nowrap shrink-0"
                >
                  <LogIn className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                  {t('bio.signInSso')}
                </button>
              </div>
            </div>
          )}

        {blockedReason && (
          <div
            role="alert"
            className="relative overflow-hidden rounded-xl border border-red-400/50 bg-[#12070a] p-7 text-white"
          >
            <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-35" />
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-gradient-to-r from-[#12070a]/95 via-[#12070a]/90 to-[#12070a]/65 rtl:bg-gradient-to-l"
            />
            <div className="relative z-10 flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-4 max-w-2xl">
                <ShieldAlert className="h-7 w-7 text-red-400 mt-0.5 shrink-0" aria-hidden="true" />
                <div className="space-y-1.5">
                  <div className="font-mono text-xs font-semibold tracking-[0.2em] text-red-300 uppercase">
                    HTTP 403
                  </div>
                  <h2 className="text-lg font-semibold text-white">
                    {t('auth.accessBlockedTitle')}
                  </h2>
                  <p className="text-sm text-slate-200 leading-relaxed">
                    {blockedReason === 'bad_origin'
                      ? t('auth.accessBlockedOriginDesc')
                      : blockedReason === 'integrity_failed'
                        ? t('auth.accessBlockedIntegrityDesc')
                        : t('auth.accessBlockedDesc')}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    void logoutFromKeycloak().then(async () => {
                      clearTransientWorkspace();
                      setBlockedReason(null);
                      setTerminatedReason(null);
                      setBiometricLocked(false);
                      setBiometricStatus(await getBiometricVaultStatus());
                    });
                  }}
                  className="min-h-[44px] inline-flex items-center justify-center gap-2 rounded-lg bg-red-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-red-400 transition-colors whitespace-nowrap shrink-0"
                >
                  <LogOut className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                  {t('nav.logOut')}
                </button>
              </div>
            </div>
          </div>
        )}

        {terminatedReason &&
          terminatedReason !== 'biometric_locked' &&
          !blockedReason &&
          !authenticated && (
          <div className="relative overflow-hidden rounded-xl border border-cyan-400/30 bg-[#070d14] p-7 text-white">
            <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-45" />
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-gradient-to-r from-[#060a0f]/95 via-[#060a0f]/85 to-[#060a0f]/55 rtl:bg-gradient-to-l"
            />
            <div className="relative z-10 flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-5 max-w-2xl">
                <PhedronHeroLogo className="hidden sm:block h-20 w-20" />
                <div className="space-y-1.5">
                  <div className="font-mono text-xs font-semibold tracking-[0.2em] text-white uppercase">
                    PHEDRON
                  </div>
                  <h2 className="text-lg font-semibold text-white">
                    {terminatedReason === 'inactivity'
                      ? t('auth.sessionTerminatedInactivity')
                      : t('auth.sessionTerminatedExpired')}
                  </h2>
                  <p className="text-sm text-slate-300 leading-relaxed">
                    {t('auth.sessionTerminatedDesc')}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void loginWithKeycloak()}
                className="min-h-[44px] inline-flex items-center gap-2 rounded-lg bg-cyan-400 px-4 py-2.5 text-sm font-semibold text-[#050a0f] hover:bg-cyan-300 transition-colors whitespace-nowrap shrink-0"
              >
                <LogIn className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                {t('nav.signInAgain')}
              </button>
            </div>
          </div>
        )}

        {authenticated &&
          biometricStatus.supported &&
          !biometricStatus.enrolled &&
          !biometricBannerDismissed && (
            <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] px-5 py-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <Fingerprint className="h-5 w-5 text-cyan-700 dark:text-cyan-400 mt-0.5 shrink-0" aria-hidden="true" />
                <div className="space-y-0.5">
                  <div className="text-sm font-semibold text-[#070c12] dark:text-white">
                    {t('bio.bannerTitle')}
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    {t('bio.bannerDesc')}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  disabled={biometricBusy}
                  onClick={() => void handleEnableBiometrics()}
                  className="min-h-[40px] inline-flex items-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-4 py-2 text-xs font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 disabled:opacity-60 transition-colors whitespace-nowrap"
                >
                  <Fingerprint className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {t('bio.menuEnableAction')}
                </button>
                <button
                  type="button"
                  onClick={() => setBiometricBannerDismissed(true)}
                  aria-label={t('bio.bannerDismiss')}
                  className="min-h-[40px] inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-[#1f3448] px-3 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#101b27] transition-colors whitespace-nowrap"
                >
                  <X className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {t('bio.bannerDismiss')}
                </button>
              </div>
            </div>
          )}

        {authenticated && !hasAnyRolePermission && (
          <div className="relative overflow-hidden rounded-xl border border-cyan-400/30 bg-[#070d14] p-7 text-white space-y-5">
            <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-40" />
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-gradient-to-r from-[#060a0f]/95 via-[#060a0f]/88 to-[#060a0f]/60 rtl:bg-gradient-to-l"
            />
            <div className="relative z-10 flex items-start gap-4">
              <PhedronHeroLogo className="hidden sm:block h-16 w-16" />
              <ShieldAlert className="h-5 w-5 text-red-400 mt-0.5 shrink-0 sm:hidden" aria-hidden="true" />
              <div className="space-y-1.5 max-w-2xl">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold tracking-[0.2em] text-white uppercase">
                  <ShieldAlert className="hidden sm:inline h-4 w-4 text-red-400 shrink-0" aria-hidden="true" />
                  <span>PHEDRON</span>
                </div>
                <h2 className="text-base font-semibold text-white">
                  {t('auth.permissionRequiredTitle')}
                </h2>
                <p className="text-sm text-slate-300 leading-relaxed">
                  {t('auth.permissionRequiredDesc', {
                    role: runtimeCfg.ORDER_MANAGER_ROLE,
                    resource: runtimeCfg.ORDER_MANAGER_RESOURCE_ID,
                  })}
                </p>
              </div>
            </div>
            <div className="relative z-10">
              <button
                type="button"
                onClick={() => void logoutFromKeycloak()}
                className="inline-flex items-center gap-2 rounded-lg bg-cyan-400 px-4 py-2 text-sm font-semibold text-[#050a0f] hover:bg-cyan-300 transition-colors"
              >
                <LogOut className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                {t('nav.logOut')}
              </button>
            </div>
          </div>
        )}

        {!keycloakConfigured && (
          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] px-5 py-3.5 text-xs text-slate-600 dark:text-slate-300 flex flex-wrap items-center justify-between gap-2">
            <span>{t('auth.standaloneNotice')}</span>
            <span className="font-mono text-cyan-700 dark:text-cyan-300">
              {t('auth.standaloneTag')}
            </span>
          </div>
        )}

        {dataError && (
          <div
            role="alert"
            className={`rounded-xl border px-4 py-3 text-sm flex items-center gap-3 ${
              isDisconnected
                ? 'border-red-300 dark:border-red-900/70 bg-red-50 dark:bg-red-950/40 text-red-900 dark:text-red-200'
                : 'border-amber-300 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/40 text-amber-900 dark:text-amber-200'
            }`}
          >
            {isDisconnected && (
              <ServerDisconnectIcon className="h-6 w-6 shrink-0 text-red-700 dark:text-red-300" />
            )}
            <span>{t('auth.backendNotice', { error: dataError })}</span>
          </div>
        )}

        {view === 'manual' && <ManualView />}

        {view !== 'manual' &&
          (!keycloakConfigured || (authenticated && hasAnyRolePermission)) &&
          !blockedReason &&
          !terminatedReason &&
          !biometricLocked && (
          <>
            {view === 'hub' && (
              <AppHub
                onOpenOrderManager={() => {
                  if (hasOperatorPermission) setView('order-manager');
                  else if (hasAdminPermission) setView('admin');
                }}
                onOpenCatalog={() => {
                  if (hasOperatorPermission) setView('catalog');
                }}
                onOpenHistory={() => {
                  if (hasAnyRolePermission) setView('history');
                }}
                areaProfileCount={areaProfiles.length}
                businessProfileCount={businessProfiles.length}
                articleCount={articles.length}
                recentRunCount={runs.length}
                permissionRole={runtimeCfg.ORDER_MANAGER_ROLE}
                hasOperatorPermission={authenticated && hasOperatorPermission}
              />
            )}

            {view === 'order-manager' && hasOperatorPermission && (
              <OrderManagerPanel
                areaProfiles={areaProfiles}
                businessProfiles={businessProfiles}
                runs={runs}
                activeRun={activeRun}
                onRunStarted={handleRunStarted}
                onRunUpdated={handleRunUpdated}
                onRefreshRuns={() => void refreshRunsOnly()}
                canCallApi={canCallApi}
              />
            )}

            {view === 'catalog' && hasOperatorPermission && (
              <CatalogCustomersView
                articles={articles}
                customers={customers}
                areaProfiles={areaProfiles}
                businessProfiles={businessProfiles}
                onRefresh={() => void loadWorkspaceData()}
                loading={loadingData}
              />
            )}

            {view === 'history' && hasAnyRolePermission && (
              <RunHistoryView
                runs={runs}
                currentUserSub={user?.sub ?? null}
                isAdmin={hasAdminPermission}
                keycloakConfigured={keycloakConfigured}
                onInspectRun={(run) => {
                  setActiveRun(run);
                  if (hasOperatorPermission) setView('order-manager');
                }}
                onCancelQueued={handleCancelQueued}
                onRefresh={() => void refreshRunsOnly()}
                loading={loadingData}
              />
            )}

            {view === 'admin' && hasAdminPermission && (
              <AdminPanel
                canCallApi={canCallAdminApi}
                adminRole={runtimeCfg.ADMIN_ROLE}
                onDatabaseMutated={() => {
                  if (canCallApi) {
                    void loadWorkspaceData();
                  }
                }}
              />
            )}
          </>
        )}
      </main>

      <OfflineIndicator
        onReconnect={() => {
          if (authenticated && hasOperatorPermission && runtimeCfg.API_BASE_URL) {
            void loadWorkspaceData();
          } else {
            setDataError(null);
          }
        }}
      />
    </div>
  );
}
