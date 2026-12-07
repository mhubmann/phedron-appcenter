import React, { useCallback, useEffect, useState } from 'react';
import { LogIn, LogOut, ShieldAlert } from 'lucide-react';
import { apiClient } from './api/client';
import {
  initKeycloakAuth,
  loginWithKeycloak,
  logoutFromKeycloak,
  startSessionLifecycleMonitor,
} from './auth/keycloak';
import { AppHub } from './components/AppHub';
import { CatalogCustomersView } from './components/CatalogCustomersView';
import { ManualView } from './components/ManualView';
import { OfflineIndicator } from './components/OfflineIndicator';
import { OrderManagerPanel } from './components/OrderManagerPanel';
import { PWAInstallButton } from './components/PWAInstallButton';
import { RunHistoryView } from './components/RunHistoryView';
import { getRuntimeConfig } from './config/runtime';
import type {
  AreaProfile,
  Article,
  AuthUser,
  BusinessProfile,
  Customer,
  SimulationRun,
  TransientPermissions,
} from './types/api';

type ActiveView = 'hub' | 'order-manager' | 'catalog' | 'history' | 'manual';

export default function App() {
  const [view, setView] = useState<ActiveView>('hub');
  const [authReady, setAuthReady] = useState(false);
  const [keycloakConfigured, setKeycloakConfigured] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [permissions, setPermissions] = useState<TransientPermissions | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [terminatedReason, setTerminatedReason] = useState<'inactivity' | 'expired' | null>(null);

  const [areaProfiles, setAreaProfiles] = useState<AreaProfile[]>([]);
  const [businessProfiles, setBusinessProfiles] = useState<BusinessProfile[]>([]);
  const [articles, setArticles] = useState<Article[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [activeRun, setActiveRun] = useState<SimulationRun | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState<string | null>(null);

  const runtimeCfg = getRuntimeConfig();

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
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    if (!runtimeCfg.API_BASE_URL) return;
    setLoadingData(true);
    setDataError(null);
    try {
      const [profilesRes, businessRes, articlesRes, customersRes, runsRes] = await Promise.all([
        apiClient.getAreaProfiles(),
        apiClient.getBusinessProfiles(),
        apiClient.getArticles(),
        apiClient.getCustomers(),
        apiClient.getSimulations(),
      ]);
      setAreaProfiles(profilesRes);
      setBusinessProfiles(businessRes);
      setArticles(articlesRes);
      setCustomers(customersRes);
      setRuns(runsRes);
      if (runsRes.length > 0) {
        setActiveRun((prev) => prev ?? runsRes[0]);
      }
    } catch (err) {
      setDataError(err instanceof Error ? err.message : 'Unable to load workspace data.');
    } finally {
      setLoadingData(false);
    }
  }, [runtimeCfg.API_BASE_URL]);

  useEffect(() => {
    let mounted = true;
    void (async () => {
      try {
        const result = await initKeycloakAuth();
        if (!mounted) return;
        setKeycloakConfigured(result.configured);
        setAuthenticated(result.authenticated);
        setUser(result.user);
        setPermissions(result.permissions);
        setAuthError(result.error);
        setAuthReady(true);

        if (
          result.authenticated &&
          result.permissions?.orderManagerOperator &&
          runtimeCfg.API_BASE_URL
        ) {
          void loadWorkspaceData();
        }
      } catch (err) {
        if (!mounted) return;
        setAuthError(err instanceof Error ? err.message : 'Authentication initialization failed.');
        setAuthReady(true);
      }
    })();

    return () => {
      mounted = false;
    };
  }, [loadWorkspaceData, runtimeCfg.API_BASE_URL]);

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
      },
    });
  }, [authenticated, keycloakConfigured, clearTransientWorkspace]);

  const handleRunStarted = (newRun: SimulationRun) => {
    setActiveRun(newRun);
    setRuns((prev) => [newRun, ...prev]);
  };

  const handleRunUpdated = useCallback((updatedRun: SimulationRun) => {
    setActiveRun(updatedRun);
    setRuns((prev) => prev.map((r) => (r.id === updatedRun.id ? updatedRun : r)));
  }, []);

  const hasOperatorPermission = !keycloakConfigured || Boolean(permissions?.orderManagerOperator);
  const canCallApi = Boolean(
    runtimeCfg.API_BASE_URL && (!keycloakConfigured || (authenticated && hasOperatorPermission))
  );

  if (!authReady) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="text-sm text-slate-600">Initializing Keycloak OIDC session...</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Three-Zone Top Bar Contract */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-8 px-6 py-3.5">
          <button
            type="button"
            onClick={() => setView('hub')}
            className="text-left text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            Phedron Order Hub
          </button>

          <nav aria-label="Primary" className="hidden md:flex items-center gap-6 text-sm font-medium">
            <button
              type="button"
              onClick={() => setView('hub')}
              className={`whitespace-nowrap shrink-0 transition-colors ${
                view === 'hub' ? 'text-slate-900 underline underline-offset-4' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              App Hub
            </button>
            <button
              type="button"
              onClick={() => setView('order-manager')}
              disabled={!hasOperatorPermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'order-manager'
                  ? 'text-slate-900 underline underline-offset-4'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Order Manager
            </button>
            <button
              type="button"
              onClick={() => setView('catalog')}
              disabled={!hasOperatorPermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'catalog'
                  ? 'text-slate-900 underline underline-offset-4'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Catalog &amp; Customers
            </button>
            <button
              type="button"
              onClick={() => setView('history')}
              disabled={!hasOperatorPermission}
              className={`whitespace-nowrap shrink-0 transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                view === 'history'
                  ? 'text-slate-900 underline underline-offset-4'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Run History
            </button>
            <button
              type="button"
              onClick={() => setView('manual')}
              className={`whitespace-nowrap shrink-0 transition-colors ${
                view === 'manual'
                  ? 'text-slate-900 underline underline-offset-4'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Manual
            </button>
          </nav>

          <div className="flex items-center gap-3 shrink-0">
            <PWAInstallButton />
            {authenticated ? (
              <div className="flex items-center gap-3 shrink-0">
                <span className="hidden sm:inline max-w-44 truncate text-xs font-medium text-slate-600">
                  {user?.preferred_username || user?.email || 'Operator'}
                  {permissions?.orderManagerOperator ? ` · ${runtimeCfg.ORDER_MANAGER_ROLE}` : ''}
                </span>
                <button
                  type="button"
                  onClick={() => void logoutFromKeycloak()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                  Log Out
                </button>
              </div>
            ) : keycloakConfigured ? (
              <button
                type="button"
                onClick={() => void loginWithKeycloak()}
                className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-blue-700 transition-colors whitespace-nowrap shrink-0"
              >
                <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                Sign In
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setView('order-manager')}
                className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
              >
                Open Control Panel
              </button>
            )}
          </div>
        </div>

        {/* Mobile navigation strip */}
        <nav aria-label="Mobile" className="flex md:hidden items-center gap-4 overflow-x-auto border-t border-slate-100 px-6 py-2 text-xs font-medium">
          <button
            type="button"
            onClick={() => setView('hub')}
            className={`whitespace-nowrap shrink-0 ${view === 'hub' ? 'text-blue-600 font-semibold' : 'text-slate-600'}`}
          >
            App Hub
          </button>
          <button
            type="button"
            onClick={() => setView('order-manager')}
            disabled={!hasOperatorPermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${view === 'order-manager' ? 'text-blue-600 font-semibold' : 'text-slate-600'}`}
          >
            Order Manager
          </button>
          <button
            type="button"
            onClick={() => setView('catalog')}
            disabled={!hasOperatorPermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${view === 'catalog' ? 'text-blue-600 font-semibold' : 'text-slate-600'}`}
          >
            Catalog &amp; Customers
          </button>
          <button
            type="button"
            onClick={() => setView('history')}
            disabled={!hasOperatorPermission}
            className={`whitespace-nowrap shrink-0 disabled:opacity-40 ${view === 'history' ? 'text-blue-600 font-semibold' : 'text-slate-600'}`}
          >
            Run History
          </button>
          <button
            type="button"
            onClick={() => setView('manual')}
            className={`whitespace-nowrap shrink-0 ${view === 'manual' ? 'text-blue-600 font-semibold' : 'text-slate-600'}`}
          >
            Manual
          </button>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-8 space-y-6">
        {authError && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900">
            Authentication error: {authError}
          </div>
        )}

        {terminatedReason && !authenticated && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <h2 className="text-base font-semibold text-amber-950">
                {terminatedReason === 'inactivity'
                  ? 'Session terminated due to inactivity'
                  : 'Session expired'}
              </h2>
              <p className="text-sm text-amber-900">
                All transient user data has been cleared and your Keycloak OAuth2 tokens were revoked.
              </p>
            </div>
            <button
              type="button"
              onClick={() => void loginWithKeycloak()}
              className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
            >
              <LogIn className="h-4 w-4" aria-hidden="true" />
              Sign In Again
            </button>
          </div>
        )}

        {authenticated && !hasOperatorPermission && (
          <div className="rounded-xl border border-red-200 bg-white p-6 space-y-4">
            <div className="flex items-start gap-3">
              <ShieldAlert className="h-5 w-5 text-red-600 mt-0.5 shrink-0" aria-hidden="true" />
              <div className="space-y-1">
                <h2 className="text-base font-semibold text-slate-900">
                  Order Manager Operator Permission Required
                </h2>
                <p className="text-sm text-slate-600 leading-relaxed">
                  Your Keycloak UserInfo profile does not include the <code className="font-mono text-xs bg-slate-100 px-1 py-0.5 rounded">{runtimeCfg.ORDER_MANAGER_ROLE}</code> permission role for <code className="font-mono text-xs bg-slate-100 px-1 py-0.5 rounded">{runtimeCfg.ORDER_MANAGER_RESOURCE_ID}</code>. Ask your Keycloak administrator to map this role to your user group.
                </p>
              </div>
            </div>
            <div>
              <button
                type="button"
                onClick={() => void logoutFromKeycloak()}
                className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 transition-colors"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                Log Out
              </button>
            </div>
          </div>
        )}

        {!keycloakConfigured && (
          <div className="rounded-xl border border-slate-200 bg-white px-5 py-3.5 text-xs text-slate-600 flex flex-wrap items-center justify-between gap-2">
            <span>
              Runtime environment variables (<code className="font-mono">KEYCLOAK_URL</code>, <code className="font-mono">KEYCLOAK_REALM</code>, <code className="font-mono">KEYCLOAK_CLIENT_ID</code>, <code className="font-mono">ORDER_MANAGER_ROLE</code>, <code className="font-mono">API_BASE_URL</code>) are injected at container startup via <code className="font-mono">/env-config.js</code>.
            </span>
            <span className="font-mono text-slate-500">OIDC PKCE · Transient UserInfo</span>
          </div>
        )}

        {dataError && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            Backend connection notice: {dataError}
          </div>
        )}

        {view === 'manual' && <ManualView />}

        {view !== 'manual' && (!authenticated || hasOperatorPermission) && !terminatedReason && (
          <>
            {view === 'hub' && (
              <AppHub
                onOpenOrderManager={() => setView('order-manager')}
                onOpenCatalog={() => setView('catalog')}
                onOpenHistory={() => setView('history')}
                areaProfileCount={areaProfiles.length}
                businessProfileCount={businessProfiles.length}
                articleCount={articles.length}
                recentRunCount={runs.length}
                permissionRole={runtimeCfg.ORDER_MANAGER_ROLE}
                hasOperatorPermission={authenticated && hasOperatorPermission}
              />
            )}

            {view === 'order-manager' && (
              <OrderManagerPanel
                areaProfiles={areaProfiles}
                businessProfiles={businessProfiles}
                activeRun={activeRun}
                onRunStarted={handleRunStarted}
                onRunUpdated={handleRunUpdated}
                canCallApi={canCallApi}
              />
            )}

            {view === 'catalog' && (
              <CatalogCustomersView
                articles={articles}
                customers={customers}
                areaProfiles={areaProfiles}
                businessProfiles={businessProfiles}
                onRefresh={() => void loadWorkspaceData()}
                loading={loadingData}
              />
            )}

            {view === 'history' && (
              <RunHistoryView
                runs={runs}
                onInspectRun={(run) => {
                  setActiveRun(run);
                  setView('order-manager');
                }}
                onRefresh={() => void loadWorkspaceData()}
                loading={loadingData}
              />
            )}
          </>
        )}
      </main>

      <OfflineIndicator />
    </div>
  );
}
