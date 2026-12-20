import React, { useEffect } from 'react';
import { RefreshCw } from 'lucide-react';
import { getRuntimeConfig } from '../config/runtime';
import { usePreferences } from '../contexts/PreferencesContext';
import { useConnectionStatus } from '../hooks/useConnectionStatus';
import { checkBackendHealth } from '../utils/connectionStatus';
import { ServerDisconnectIcon } from './icons/ServerDisconnectIcon';

interface OfflineIndicatorProps {
  onReconnect?: () => void;
}

const RETRY_INTERVAL_MS = 15_000;

export const OfflineIndicator: React.FC<OfflineIndicatorProps> = ({ onReconnect }) => {
  const { browserOnline, backendState, lastError, checking } = useConnectionStatus();
  const { t } = usePreferences();
  const hasApiBaseUrl = Boolean(getRuntimeConfig().API_BASE_URL);

  const isBackendDisconnected = hasApiBaseUrl && backendState === 'disconnected';
  const showBanner = !browserOnline || isBackendDisconnected;

  // Automatically re-probe backend health while disconnected (and browser is online)
  useEffect(() => {
    if (!isBackendDisconnected || !browserOnline) return;
    const timer = window.setInterval(() => {
      void checkBackendHealth().then((ok) => {
        if (ok) {
          onReconnect?.();
        }
      });
    }, RETRY_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [isBackendDisconnected, browserOnline, onReconnect]);

  if (!showBanner) {
    return null;
  }

  const isOfflineOnly = !browserOnline;
  const accentBorder = isOfflineOnly
    ? 'border-amber-300 dark:border-amber-700/70'
    : 'border-red-300 dark:border-red-800/80';
  const iconFrame = isOfflineOnly
    ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
    : 'bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300';
  const titleColor = isOfflineOnly
    ? 'text-amber-950 dark:text-amber-100'
    : 'text-red-950 dark:text-red-100';
  const bodyColor = isOfflineOnly
    ? 'text-amber-900/85 dark:text-amber-200/85'
    : 'text-red-900/85 dark:text-red-200/85';

  const handleRetry = () => {
    if (checking) return;
    void checkBackendHealth().then((ok) => {
      if (ok) {
        onReconnect?.();
      }
    });
  };

  return (
    <div
      role="status"
      aria-live="polite"
      className={`fixed bottom-4 start-4 z-50 w-[calc(100vw-2rem)] max-w-sm rounded-xl border ${accentBorder} bg-white/95 dark:bg-[#0b121b]/95 backdrop-blur-md p-3.5 shadow-xl`}
    >
      <div className="flex items-start gap-3">
        <div
          className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-lg ${iconFrame}`}
        >
          <ServerDisconnectIcon className="h-7 w-7" />
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <div className={`text-sm font-semibold leading-tight ${titleColor}`}>
            {t('offline.title')}
          </div>
          <p className={`text-xs leading-relaxed ${bodyColor}`}>
            {isOfflineOnly ? t('offline.banner') : t('offline.backendDisconnected')}
          </p>
          {!isOfflineOnly && lastError && (
            <p className="font-mono text-[11px] text-slate-500 dark:text-slate-400 truncate">
              {lastError}
            </p>
          )}
          {hasApiBaseUrl && (
            <div className="pt-1">
              <button
                type="button"
                onClick={handleRetry}
                disabled={checking}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 dark:border-[#243b52] bg-white dark:bg-[#101c28] px-2.5 py-1 text-xs font-medium text-[#070c12] dark:text-slate-100 hover:bg-slate-50 dark:hover:bg-[#172838] disabled:opacity-60 transition-colors"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 shrink-0 ${checking ? 'animate-spin' : ''}`}
                  aria-hidden="true"
                />
                <span>{checking ? t('offline.checking') : t('offline.retry')}</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
