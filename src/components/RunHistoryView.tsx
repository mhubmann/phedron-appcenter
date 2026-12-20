import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Ban } from 'lucide-react';
import { usePreferences } from '../contexts/PreferencesContext';
import type { TranslationKey } from '../i18n/translations';
import type { SimulationRun } from '../types/api';
import { getTemperatureClassLabel } from '../utils/regions';

type HistoryFilter = 'all' | 'active' | 'queued' | 'finished';

interface RunHistoryViewProps {
  runs: SimulationRun[];
  currentUserSub: string | null;
  isAdmin: boolean;
  keycloakConfigured: boolean;
  onInspectRun: (run: SimulationRun) => void;
  onCancelQueued: (runId: string) => Promise<void>;
  onRefresh: () => void;
  loading: boolean;
}

const isFinishedStatus = (status: string) =>
  status === 'completed' || status === 'failed' || status === 'cancelled';

export const RunHistoryView: React.FC<RunHistoryViewProps> = ({
  runs,
  currentUserSub,
  isAdmin,
  keycloakConfigured,
  onInspectRun,
  onCancelQueued,
  onRefresh,
  loading,
}) => {
  const { locale, t, formatDateTime, formatNumber } = usePreferences();
  const [filter, setFilter] = useState<HistoryFilter>('all');
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const counts = useMemo(() => {
    let active = 0;
    let queued = 0;
    let finished = 0;
    for (const run of runs) {
      if (run.status === 'running') active += 1;
      else if (run.status === 'queued') queued += 1;
      else if (isFinishedStatus(run.status)) finished += 1;
    }
    return { all: runs.length, active, queued, finished };
  }, [runs]);

  const filteredRuns = useMemo(() => {
    if (filter === 'active') return runs.filter((r) => r.status === 'running');
    if (filter === 'queued') return runs.filter((r) => r.status === 'queued');
    if (filter === 'finished') return runs.filter((r) => isFinishedStatus(r.status));
    return runs;
  }, [runs, filter]);

  const toggleExpanded = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const canAbortQueued = (run: SimulationRun): boolean => {
    if (run.status !== 'queued') return false;
    if (!keycloakConfigured || isAdmin) return true;
    const owner = (run.created_by || '').trim();
    const actor = (currentUserSub || '').trim();
    return Boolean(actor && actor !== 'n/a' && owner === actor);
  };

  const handleAbort = async (runId: string) => {
    setActionError(null);
    setCancellingId(runId);
    try {
      await onCancelQueued(runId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('hist.cancelFailed'));
    } finally {
      setCancellingId(null);
    }
  };

  const formatStatus = (status: string): string => {
    const key = `status.${status}` as TranslationKey;
    const translated = t(key);
    return translated === key ? status : translated;
  };

  const filterTabs: Array<{ id: HistoryFilter; label: string; count: number }> = [
    { id: 'all', label: t('hist.filter.all'), count: counts.all },
    { id: 'active', label: t('hist.filter.active'), count: counts.active },
    { id: 'queued', label: t('hist.filter.queued'), count: counts.queued },
    { id: 'finished', label: t('hist.filter.finished'), count: counts.finished },
  ];

  const stateStyle = (status: string) => {
    if (status === 'completed') {
      return {
        text: 'text-emerald-700 dark:text-emerald-400',
        dot: 'bg-emerald-500',
      };
    }
    if (status === 'running') {
      return {
        text: 'text-cyan-700 dark:text-cyan-300',
        dot: 'bg-cyan-500 animate-pulse',
      };
    }
    if (status === 'queued') {
      return {
        text: 'text-amber-700 dark:text-amber-400',
        dot: 'bg-amber-500',
      };
    }
    return {
      text: 'text-red-700 dark:text-red-400',
      dot: 'bg-red-500',
    };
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

      {/* State filter bar clearly distinguishing Active, Queued, and Finished */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 dark:border-[#1a2b3c] pb-3">
        {filterTabs.map((tab) => {
          const isSelected = filter === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setFilter(tab.id)}
              className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                isSelected
                  ? 'bg-[#070c12] dark:bg-cyan-400 text-white dark:text-[#050a0f]'
                  : 'border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#101b27]'
              }`}
            >
              <span>{tab.label}</span>
              <span
                className={`font-mono text-[11px] tabular-nums ${
                  isSelected
                    ? 'text-slate-200 dark:text-[#050a0f]/80'
                    : 'text-slate-500 dark:text-slate-400'
                }`}
              >
                {formatNumber(tab.count)}
              </span>
            </button>
          );
        })}
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-red-300 dark:border-red-900/70 bg-red-50 dark:bg-red-950/40 px-4 py-3 text-xs text-red-900 dark:text-red-200"
        >
          {actionError}
        </div>
      )}

      <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
        {runs.length === 0 ? (
          <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
            {t('hist.empty')}
          </div>
        ) : filteredRuns.length === 0 ? (
          <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
            {t('hist.emptyFiltered')}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-sm">
              <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                <tr>
                  <th className="w-10 px-3 py-3 font-medium" aria-label={t('hist.details')} />
                  <th className="px-4 py-3 font-medium">{t('hist.col.status')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.created')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.createdBy')}</th>
                  <th className="px-4 py-3 font-medium">{t('hist.col.region')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.confirmed')}</th>
                  <th className="px-4 py-3 font-medium text-end">{t('hist.col.action')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                {filteredRuns.map((run) => {
                  const isExpanded = expandedIds.has(run.id);
                  const style = stateStyle(run.status);
                  const abortAllowed = canAbortQueued(run);
                  const displayCreatedBy = (run.created_by || '').trim() || 'n/a';
                  const createdTimestamp = run.created_at || run.started_at;
                  const stateLabel =
                    run.status === 'queued' && run.queue_position
                      ? t('hist.queuePosition', { pos: run.queue_position })
                      : formatStatus(run.status);

                  return (
                    <React.Fragment key={run.id}>
                      <tr className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                        <td className="px-3 py-3">
                          <button
                            type="button"
                            onClick={() => toggleExpanded(run.id)}
                            aria-expanded={isExpanded}
                            aria-label={isExpanded ? t('hist.hideDetails') : t('hist.details')}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-slate-500 hover:bg-slate-200/70 dark:hover:bg-[#1a2b3c] hover:text-[#070c12] dark:hover:text-white transition-colors"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-4 w-4" aria-hidden="true" />
                            ) : (
                              <ChevronRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                            )}
                          </button>
                        </td>
                        <td className={`px-4 py-3 text-xs font-semibold uppercase whitespace-nowrap ${style.text}`}>
                          <span className="inline-flex items-center gap-2">
                            <span className={`h-2 w-2 rounded-full shrink-0 ${style.dot}`} aria-hidden="true" />
                            <span>{stateLabel}</span>
                          </span>
                        </td>
                        <td className="px-4 py-3 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                          {formatDateTime(createdTimestamp)}
                        </td>
                        <td
                          className="px-4 py-3 font-mono text-xs text-slate-700 dark:text-slate-300 max-w-[180px] truncate"
                          title={displayCreatedBy}
                        >
                          {displayCreatedBy}
                        </td>
                        <td className="px-4 py-3 text-[#070c12] dark:text-white whitespace-nowrap">
                          {run.area_profile_name ?? t('hist.profileFallback', { id: run.area_profile_id })}
                        </td>
                        <td className="px-4 py-3 font-mono text-xs text-end tabular-nums text-[#070c12] dark:text-white whitespace-nowrap">
                          {formatNumber(run.completed_orders)} / {formatNumber(run.target_orders)}
                        </td>
                        <td className="px-4 py-3 text-end whitespace-nowrap">
                          <div className="inline-flex items-center gap-3">
                            {run.status === 'queued' && abortAllowed && (
                              <button
                                type="button"
                                disabled={cancellingId === run.id}
                                onClick={() => void handleAbort(run.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-red-300 dark:border-red-800 px-2.5 py-1 text-xs font-medium text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 disabled:opacity-50 transition-colors"
                              >
                                <Ban className="h-3 w-3 shrink-0" aria-hidden="true" />
                                {cancellingId === run.id
                                  ? t('hist.aborting')
                                  : t('hist.abortQueued')}
                              </button>
                            )}
                            {run.status === 'queued' && !abortAllowed && (
                              <span className="text-[11px] text-slate-400 dark:text-slate-500">
                                {t('hist.ownerOnly')}
                              </span>
                            )}
                            <button
                              type="button"
                              onClick={() => onInspectRun(run)}
                              className="text-xs font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200 hover:underline"
                            >
                              {t('hist.inspectLog')}
                            </button>
                          </div>
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr className="bg-slate-50/75 dark:bg-[#081018]">
                          <td colSpan={7} className="px-6 py-4">
                            <div className="space-y-4">
                              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-[#1a2b3c] pb-2">
                                <span className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-200">
                                  {t('hist.paramsTitle')}
                                </span>
                                <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                                  {run.id}
                                </span>
                              </div>

                              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-4 text-xs">
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.col.business')}</dt>
                                  <dd className="mt-0.5 font-medium text-[#070c12] dark:text-white">
                                    {run.business_profile_name ?? '—'}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.col.mode')}</dt>
                                  <dd className="mt-0.5 font-mono text-[#070c12] dark:text-white">
                                    {run.mode} · c={run.concurrency}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.targetOrders')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-[#070c12] dark:text-white">
                                    {formatNumber(run.target_orders)}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.existingRatio')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-[#070c12] dark:text-white">
                                    {Math.round(run.existing_customer_ratio * 100)}%
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.avgLines')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-[#070c12] dark:text-white">
                                    {formatNumber(run.average_order_lines)}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.outlierExceed')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-[#070c12] dark:text-white">
                                    {run.outlier_exceed_percentage}%
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.triggeredBy')}</dt>
                                  <dd className="mt-0.5 font-mono text-[#070c12] dark:text-white">
                                    {run.triggered_by}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.col.aborted')} / {t('hist.col.timeslotAdj')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-[#070c12] dark:text-white">
                                    {formatNumber(run.aborted_orders)} / {formatNumber(run.timeslot_adjustments)}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.startedAt')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-slate-700 dark:text-slate-300">
                                    {run.status === 'queued' ? '—' : formatDateTime(run.started_at)}
                                  </dd>
                                </div>
                                <div>
                                  <dt className="text-slate-500 dark:text-slate-400">{t('hist.finishedAt')}</dt>
                                  <dd className="mt-0.5 font-mono tabular-nums text-slate-700 dark:text-slate-300">
                                    {run.finished_at ? formatDateTime(run.finished_at) : '—'}
                                  </dd>
                                </div>
                              </dl>

                              <div className="grid grid-cols-1 gap-4 pt-1 sm:grid-cols-2 text-xs">
                                <div>
                                  <div className="text-slate-500 dark:text-slate-400 mb-1">
                                    {t('hist.categories')}
                                  </div>
                                  <div className="font-mono text-slate-800 dark:text-slate-200 leading-relaxed">
                                    {run.article_categories && run.article_categories.length > 0
                                      ? run.article_categories.join(', ')
                                      : t('hist.noneSelected')}
                                  </div>
                                </div>
                                <div>
                                  <div className="text-slate-500 dark:text-slate-400 mb-1">
                                    {t('hist.tempMix')}
                                  </div>
                                  <div className="font-mono text-slate-800 dark:text-slate-200 leading-relaxed">
                                    {run.temperature_contribution && run.temperature_contribution.length > 0
                                      ? run.temperature_contribution
                                          .map(
                                            (tc) =>
                                              `${getTemperatureClassLabel(tc.temperature_class, locale)} ${tc.contribution_factor}%`
                                          )
                                          .join(' · ')
                                      : t('hist.noneSelected')}
                                  </div>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
