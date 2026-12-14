import React from 'react';
import { usePreferences } from '../contexts/PreferencesContext';
import type { TranslationKey } from '../i18n/translations';
import type { SimulationRun } from '../types/api';

interface RunHistoryViewProps {
  runs: SimulationRun[];
  onInspectRun: (run: SimulationRun) => void;
  onRefresh: () => void;
  loading: boolean;
}

export const RunHistoryView: React.FC<RunHistoryViewProps> = ({
  runs,
  onInspectRun,
  onRefresh,
  loading,
}) => {
  const { t, formatDateTime, formatNumber } = usePreferences();

  const formatStatus = (status: string): string => {
    const key = `status.${status}` as TranslationKey;
    const translated = t(key);
    return translated === key ? status : translated;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 dark:border-[#1a2b3c] pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-cyan-700 dark:text-cyan-300">
            {t('hist.kicker')}
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#070c12] dark:text-white">
            {t('hist.title')}
          </h1>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0"
        >
          {loading ? t('cat.refreshing') : t('hist.refreshRuns')}
        </button>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
        {runs.length === 0 ? (
          <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
            {t('hist.empty')}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-sm">
              <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                <tr>
                  <th className="px-4 py-3 font-medium">{t('hist.col.started')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.region')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.business')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.mode')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.status')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.confirmed')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.aborted')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.timeslotAdj')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.action')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                {runs.map((run) => (
                  <tr key={run.id} className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {formatDateTime(run.started_at)}
                    </td>
                    <td className="px-4 py-3 text-[#070c12] dark:text-white whitespace-nowrap">
                      {run.area_profile_name ?? t('hist.profileFallback', { id: run.area_profile_id })}
                    </td>
                    <td className="px-4 py-3 text-slate-700 dark:text-slate-300 whitespace-nowrap">
                      {run.business_profile_name ?? '—'}
                      <span className="ms-1.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                        ({run.average_order_lines}L +{run.outlier_exceed_percentage}%)
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {run.mode} · c={run.concurrency}
                    </td>
                    <td
                      className={`px-4 py-3 text-xs font-semibold uppercase whitespace-nowrap ${
                        run.status === 'completed'
                          ? 'text-emerald-700 dark:text-emerald-400'
                          : run.status === 'failed' || run.status === 'cancelled'
                            ? 'text-red-700 dark:text-red-400'
                            : 'text-amber-700 dark:text-amber-400'
                      }`}
                    >
                      {formatStatus(run.status)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-end tabular-nums text-[#070c12] dark:text-white">
                      {formatNumber(run.completed_orders)} / {formatNumber(run.target_orders)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-end tabular-nums text-slate-600 dark:text-slate-300">
                      {formatNumber(run.aborted_orders)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-end tabular-nums text-cyan-700 dark:text-cyan-300">
                      {formatNumber(run.timeslot_adjustments)}
                    </td>
                    <td className="px-4 py-3 text-end whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => onInspectRun(run)}
                        className="text-xs font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200 hover:underline"
                      >
                        {t('hist.inspectLog')}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
