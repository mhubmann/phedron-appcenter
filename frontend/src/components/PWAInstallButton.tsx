import React, { useState } from 'react';
import { Download } from 'lucide-react';
import { usePreferences } from '../contexts/PreferencesContext';
import { usePWAInstall } from '../hooks/usePWAInstall';

export const PWAInstallButton: React.FC = () => {
  const { isInstallable, isInstalled, isIOS, install } = usePWAInstall();
  const [showIOSGuide, setShowIOSGuide] = useState(false);
  const { t } = usePreferences();

  if (isInstalled) {
    return null;
  }

  if (isInstallable) {
    return (
      <button
        type="button"
        onClick={() => void install()}
        className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-600 dark:focus-visible:outline-cyan-400"
      >
        <Download className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
        {t('pwa.install')}
      </button>
    );
  }

  if (isIOS) {
    return (
      <>
        <button
          type="button"
          onClick={() => setShowIOSGuide(true)}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] transition-colors whitespace-nowrap shrink-0"
        >
          <Download className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
          {t('pwa.install')}
        </button>

        {showIOSGuide && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#060a0f]/75 p-4">
            <div className="w-full max-w-sm rounded-xl border border-slate-200 dark:border-cyan-400/25 bg-white dark:bg-[#0b121b] p-6">
              <h3 className="text-base font-semibold text-[#070c12] dark:text-white">
                {t('pwa.iosTitle')}
              </h3>
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
                {t('pwa.iosStep1')}
                <br />
                {t('pwa.iosStep2')}
              </p>
              <button
                type="button"
                onClick={() => setShowIOSGuide(false)}
                className="mt-5 w-full rounded-lg bg-[#070c12] dark:bg-cyan-400 px-4 py-2 text-sm font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors"
              >
                {t('pwa.close')}
              </button>
            </div>
          </div>
        )}
      </>
    );
  }

  return null;
};
