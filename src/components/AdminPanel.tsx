import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Database,
  HardDrive,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import { usePreferences } from '../contexts/PreferencesContext';
import type { AdminDbInitResult, AdminDbReorgResult, AdminDbStatus } from '../types/api';

interface AdminPanelProps {
  canCallApi: boolean;
  adminRole: string;
  onDatabaseMutated?: () => void;
}

function extractApiErrorDetail(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('{')) {
    try {
      const parsed = JSON.parse(trimmed) as { detail?: unknown; message?: unknown };
      if (typeof parsed.detail === 'string' && parsed.detail.trim()) {
        return parsed.detail.trim();
      }
      if (typeof parsed.message === 'string' && parsed.message.trim()) {
        return parsed.message.trim();
      }
    } catch {
      return trimmed;
    }
  }
  return trimmed;
}

export const AdminPanel: React.FC<AdminPanelProps> = ({
  canCallApi,
  adminRole,
  onDatabaseMutated,
}) => {
  const { t, formatNumber, formatDateTime } = usePreferences();

  const [retentionDaysInput, setRetentionDaysInput] = useState<string>('30');
  const [status, setStatus] = useState<AdminDbStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(false);
  const [initBusy, setInitBusy] = useState(false);
  const [reorgBusy, setReorgBusy] = useState(false);

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [initResult, setInitResult] = useState<AdminDbInitResult | null>(null);
  const [reorgResult, setReorgResult] = useState<AdminDbReorgResult | null>(null);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [keywordInput, setKeywordInput] = useState('');

  const parsedRetentionDays = useMemo(() => {
    const trimmed = retentionDaysInput.trim();
    if (!/^\d+$/.test(trimmed)) return null;
    const val = Number.parseInt(trimmed, 10);
    if (!Number.isInteger(val) || val < 0 || val > 3650) return null;
    return val;
  }, [retentionDaysInput]);

  const formatBytes = useCallback(
    (bytes: number): string => {
      if (bytes < 1024) {
        return `${formatNumber(bytes)} B`;
      }
      const kb = bytes / 1024;
      if (kb < 1024) {
        return `${formatNumber(Math.round(kb * 10) / 10)} KB`;
      }
      const mb = kb / 1024;
      if (mb < 1024) {
        return `${formatNumber(Math.round(mb * 100) / 100)} MB`;
      }
      const gb = mb / 1024;
      return `${formatNumber(Math.round(gb * 100) / 100)} GB`;
    },
    [formatNumber]
  );

  const resolveErrorMessage = useCallback(
    (err: unknown): string => {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          return t('admin.err.sessionExpired', { role: adminRole });
        }
        if (err.status === 403) {
          return t('admin.err.forbidden', { role: adminRole });
        }
        const detail = extractApiErrorDetail(err.message);
        return detail || t('admin.err.actionFailed');
      }
      if (err instanceof Error && err.message.trim()) {
        return err.message.trim();
      }
      return t('admin.err.actionFailed');
    },
    [adminRole, t]
  );

  const loadStatus = useCallback(
    async (days: number) => {
      if (!canCallApi) return;
      setLoadingStatus(true);
      setErrorMessage(null);
      try {
        const res = await apiClient.getAdminDbStatus(days);
        setStatus(res);
      } catch (err) {
        setErrorMessage(resolveErrorMessage(err));
      } finally {
        setLoadingStatus(false);
      }
    },
    [canCallApi, resolveErrorMessage]
  );

  useEffect(() => {
    if (!canCallApi || parsedRetentionDays === null) return;
    const timer = window.setTimeout(() => {
      void loadStatus(parsedRetentionDays);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [canCallApi, parsedRetentionDays, loadStatus]);

  useEffect(() => {
    if (!confirmOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !initBusy) {
        setConfirmOpen(false);
        setKeywordInput('');
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [confirmOpen, initBusy]);

  const confirmationKeyword = status?.confirmation_keyword || 'REINIT-DATABASE';
  const keywordMatches = keywordInput.trim() === confirmationKeyword;

  const eligibleCounts = useMemo(() => {
    const map = new Map((status?.tables ?? []).map((tbl) => [tbl.table_name, tbl]));
    return {
      runs: map.get('simulation_runs')?.reorg_eligible_count ?? 0,
      customers: map.get('customers')?.reorg_eligible_count ?? 0,
      addresses: map.get('customer_addresses')?.reorg_eligible_count ?? 0,
    };
  }, [status]);

  const handleInitClick = async () => {
    if (!canCallApi || initBusy) return;
    setErrorMessage(null);
    setReorgResult(null);

    if (status?.is_virgin) {
      setInitBusy(true);
      try {
        const result = await apiClient.initializeAdminDb({
          force_reinit: false,
          confirmation_keyword: '',
        });
        setInitResult(result);
        await loadStatus(parsedRetentionDays ?? 30);
        onDatabaseMutated?.();
      } catch (err) {
        setErrorMessage(resolveErrorMessage(err));
      } finally {
        setInitBusy(false);
      }
      return;
    }

    setKeywordInput('');
    setConfirmOpen(true);
  };

  const handleConfirmReinit = async (event?: React.FormEvent) => {
    if (event) event.preventDefault();
    if (!canCallApi || initBusy || !keywordMatches) return;

    setInitBusy(true);
    setErrorMessage(null);
    setReorgResult(null);
    try {
      const result = await apiClient.initializeAdminDb({
        force_reinit: true,
        confirmation_keyword: keywordInput.trim(),
      });
      setInitResult(result);
      setConfirmOpen(false);
      setKeywordInput('');
      await loadStatus(parsedRetentionDays ?? 30);
      onDatabaseMutated?.();
    } catch (err) {
      setErrorMessage(resolveErrorMessage(err));
    } finally {
      setInitBusy(false);
    }
  };

  const handleRunReorg = async () => {
    if (!canCallApi || reorgBusy || parsedRetentionDays === null) return;
    setReorgBusy(true);
    setErrorMessage(null);
    setInitResult(null);
    try {
      const result = await apiClient.reorganizeAdminDb(parsedRetentionDays);
      setReorgResult(result);
      await loadStatus(parsedRetentionDays);
      onDatabaseMutated?.();
    } catch (err) {
      setErrorMessage(resolveErrorMessage(err));
    } finally {
      setReorgBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <div className="font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-700 dark:text-cyan-400">
            {t('admin.kicker')}
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-[#070c12] dark:text-white">
            {t('admin.title')}
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-300 max-w-3xl">
            {t('admin.subtitle', { role: adminRole })}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadStatus(parsedRetentionDays ?? 30)}
          disabled={!canCallApi || loadingStatus || parsedRetentionDays === null}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-4 py-2 text-xs font-semibold text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] disabled:opacity-45 disabled:cursor-not-allowed transition-colors whitespace-nowrap shrink-0"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loadingStatus ? 'animate-spin' : ''}`}
            aria-hidden="true"
          />
          {loadingStatus ? t('admin.refreshing') : t('admin.refresh')}
        </button>
      </div>

      {!canCallApi && (
        <div className="rounded-xl border border-amber-300 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/35 px-4 py-3 text-sm text-amber-900 dark:text-amber-200 flex items-center gap-2.5">
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t('admin.configureApiNotice', { role: adminRole })}</span>
        </div>
      )}

      {errorMessage && (
        <div className="rounded-xl border border-red-300 dark:border-red-900/70 bg-red-50 dark:bg-red-950/40 px-4 py-3 text-sm text-red-900 dark:text-red-200 flex items-start gap-2.5">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{errorMessage}</span>
        </div>
      )}

      {initResult && (
        <div className="rounded-xl border border-emerald-300 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/35 px-4 py-3 text-sm text-emerald-900 dark:text-emerald-200 flex items-start gap-2.5">
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>
            {t('admin.init.successBanner', {
              articles: formatNumber(initResult.articles_loaded),
              regions: formatNumber(initResult.area_profiles_synced),
              businesses: formatNumber(initResult.business_profiles_synced),
              clearedRuns: formatNumber(initResult.cleared_simulation_runs),
              clearedCustomers: formatNumber(initResult.cleared_customers),
              clearedArticles: formatNumber(initResult.cleared_articles),
            })}
          </span>
        </div>
      )}

      {reorgResult && (
        <div className="rounded-xl border border-emerald-300 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/35 px-4 py-3 text-sm text-emerald-900 dark:text-emerald-200 flex items-start gap-2.5">
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>
            {t('admin.reorg.successBanner', {
              cutoff: formatDateTime(reorgResult.cutoff_at),
              runs: formatNumber(reorgResult.deleted_simulation_runs),
              customers: formatNumber(reorgResult.deleted_customers),
              addresses: formatNumber(reorgResult.deleted_customer_addresses),
            })}
          </span>
        </div>
      )}

      {/* Action Cards Grid: DB Init + DB Reorg */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* DB Initialization Card */}
        <section className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 flex flex-col justify-between gap-6">
          <div className="space-y-4">
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-1">
                <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.16em] text-cyan-700 dark:text-cyan-400">
                  {t('admin.init.kicker')}
                </div>
                <h2 className="text-lg font-semibold text-[#070c12] dark:text-white flex items-center gap-2">
                  <Database className="h-4 w-4 text-cyan-700 dark:text-cyan-400 shrink-0" aria-hidden="true" />
                  {t('admin.init.title')}
                </h2>
              </div>
              {status && (
                <span
                  className={`font-mono text-xs font-semibold whitespace-nowrap ${
                    status.is_virgin
                      ? 'text-emerald-700 dark:text-emerald-400'
                      : 'text-amber-700 dark:text-amber-300'
                  }`}
                >
                  {status.is_virgin ? t('admin.stateVirgin') : t('admin.statePopulated')}
                </span>
              )}
            </div>

            <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              {t('admin.init.desc')}
            </p>

            <dl className="divide-y divide-slate-100 dark:divide-[#1a2b3c] border-y border-slate-100 dark:border-[#1a2b3c] text-xs">
              <div className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                <dt className="text-slate-500 dark:text-slate-400 font-medium">
                  {t('admin.init.ingestSource')}
                </dt>
                <dd className="font-mono text-[#070c12] dark:text-white">
                  {status
                    ? t('admin.init.ingestValue', {
                        file: status.articles_ingest_source,
                        count: formatNumber(status.articles_ingest_count),
                      })
                    : 'articles.json'}
                </dd>
              </div>
              <div className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                <dt className="text-slate-500 dark:text-slate-400 font-medium">
                  {t('admin.init.customerPolicy')}
                </dt>
                <dd className="text-[#070c12] dark:text-white">
                  {t('admin.init.customerPolicyVal')}
                </dd>
              </div>
            </dl>

            {status && (
              <div
                className={`text-xs leading-relaxed flex items-start gap-2 ${
                  status.is_virgin
                    ? 'text-emerald-800 dark:text-emerald-300'
                    : 'text-amber-800 dark:text-amber-300'
                }`}
              >
                {status.is_virgin ? (
                  <ShieldCheck className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                ) : (
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                )}
                <span>
                  {status.is_virgin ? t('admin.init.virginReady') : t('admin.init.populatedGuard')}
                </span>
              </div>
            )}
          </div>

          <div className="pt-2 border-t border-slate-100 dark:border-[#1a2b3c] flex items-center justify-end">
            <button
              type="button"
              onClick={() => void handleInitClick()}
              disabled={!canCallApi || !status || initBusy || reorgBusy}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2.5 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 disabled:opacity-45 disabled:cursor-not-allowed ${
                status?.is_virgin
                  ? 'bg-[#070c12] dark:bg-cyan-400 text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300'
                  : 'border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/50 text-red-800 dark:text-red-200 hover:bg-red-100 dark:hover:bg-red-900/50'
              }`}
            >
              <Database className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {initBusy
                ? t('admin.init.running')
                : status?.is_virgin
                  ? t('admin.init.runVirgin')
                  : t('admin.init.requestReinit')}
            </button>
          </div>
        </section>

        {/* DB Reorganization Card */}
        <section className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 flex flex-col justify-between gap-6">
          <div className="space-y-4">
            <div className="space-y-1">
              <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.16em] text-cyan-700 dark:text-cyan-400">
                {t('admin.reorg.kicker')}
              </div>
              <h2 className="text-lg font-semibold text-[#070c12] dark:text-white flex items-center gap-2">
                <HardDrive className="h-4 w-4 text-cyan-700 dark:text-cyan-400 shrink-0" aria-hidden="true" />
                {t('admin.reorg.title')}
              </h2>
            </div>

            <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              {t('admin.reorg.desc')}
            </p>

            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor="admin-retention-days"
                  className="text-xs font-semibold text-[#070c12] dark:text-white"
                >
                  {t('admin.reorg.retentionLabel')}
                </label>
                <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                  {t('admin.reorg.retentionDefault')}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  id="admin-retention-days"
                  type="number"
                  min={0}
                  max={3650}
                  step={1}
                  value={retentionDaysInput}
                  onChange={(e) => setRetentionDaysInput(e.target.value)}
                  className="w-28 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#070d14] px-3 py-2 font-mono text-sm tabular-nums text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
                />
                <div className="flex items-center gap-1.5">
                  {[7, 30, 90].map((preset) => {
                    const active = parsedRetentionDays === preset;
                    return (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => setRetentionDaysInput(String(preset))}
                        className={`rounded-lg border px-2.5 py-2 font-mono text-xs tabular-nums transition-colors whitespace-nowrap shrink-0 ${
                          active
                            ? 'border-cyan-600 dark:border-cyan-400 bg-cyan-50 dark:bg-cyan-950/40 text-cyan-800 dark:text-cyan-300 font-semibold'
                            : 'border-slate-200 dark:border-[#1f3448] bg-white dark:bg-[#070d14] text-slate-600 dark:text-slate-300 hover:border-slate-300 dark:hover:border-slate-600'
                        }`}
                      >
                        {preset}d
                      </button>
                    );
                  })}
                </div>
              </div>

              {parsedRetentionDays === null && (
                <p className="text-xs text-red-700 dark:text-red-300">
                  {t('admin.reorg.invalidDays')}
                </p>
              )}
            </div>

            {status && parsedRetentionDays !== null && (
              <dl className="divide-y divide-slate-100 dark:divide-[#1a2b3c] border-y border-slate-100 dark:border-[#1a2b3c] text-xs">
                <div className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400 font-medium">
                    {t('admin.reorg.cutoffLabel')}
                  </dt>
                  <dd className="font-mono text-[#070c12] dark:text-white">
                    {t('admin.reorg.cutoffSummary', {
                      date: formatDateTime(status.cutoff_at),
                      days: formatNumber(status.retention_days),
                    })}
                  </dd>
                </div>
                <div className="py-2.5 text-slate-700 dark:text-slate-300 font-mono tabular-nums">
                  {t('admin.reorg.eligibleSummary', {
                    runs: formatNumber(eligibleCounts.runs),
                    customers: formatNumber(eligibleCounts.customers),
                    addresses: formatNumber(eligibleCounts.addresses),
                  })}
                </div>
              </dl>
            )}
          </div>

          <div className="pt-2 border-t border-slate-100 dark:border-[#1a2b3c] flex items-center justify-end">
            <button
              type="button"
              onClick={() => void handleRunReorg()}
              disabled={
                !canCallApi || !status || parsedRetentionDays === null || reorgBusy || initBusy
              }
              className="inline-flex items-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-4 py-2.5 text-xs font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 disabled:opacity-45 disabled:cursor-not-allowed transition-colors whitespace-nowrap shrink-0"
            >
              <Trash2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {reorgBusy ? t('admin.reorg.running') : t('admin.reorg.execute')}
            </button>
          </div>
        </section>
      </div>

      {/* PostgreSQL Table Inventory */}
      <section className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 dark:border-[#1a2b3c] flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <h2 className="text-base font-semibold text-[#070c12] dark:text-white">
              {t('admin.inventoryTitle')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t('admin.inventorySubtitle')}
            </p>
          </div>
          {status && (
            <span
              className={`font-mono text-xs font-semibold whitespace-nowrap ${
                status.is_virgin
                  ? 'text-emerald-700 dark:text-emerald-400'
                  : 'text-cyan-700 dark:text-cyan-300'
              }`}
            >
              {status.is_virgin ? t('admin.stateVirgin') : t('admin.statePopulated')}
            </span>
          )}
        </div>

        {!status ? (
          <div className="px-6 py-10 text-center text-sm text-slate-500 dark:text-slate-400">
            {t('admin.noStats')}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead className="bg-slate-50 dark:bg-[#070d14] text-slate-600 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                <tr>
                  <th className="px-6 py-3 text-start font-semibold">{t('admin.col.table')}</th>
                  <th className="px-6 py-3 text-start font-semibold">
                    {t('admin.col.classification')}
                  </th>
                  <th className="px-6 py-3 text-end font-semibold">{t('admin.col.rows')}</th>
                  <th className="px-6 py-3 text-end font-semibold">
                    {t('admin.col.reorgEligible')}
                  </th>
                  <th className="px-6 py-3 text-end font-semibold">{t('admin.col.size')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                {status.tables.map((row) => (
                  <tr
                    key={row.table_name}
                    className="hover:bg-slate-50/70 dark:hover:bg-[#101b27]/60 transition-colors"
                  >
                    <td className="px-6 py-3 font-mono font-medium text-[#070c12] dark:text-white whitespace-nowrap">
                      {row.table_name}
                    </td>
                    <td className="px-6 py-3 whitespace-nowrap">
                      <span
                        className={
                          row.table_kind === 'master'
                            ? 'text-cyan-700 dark:text-cyan-300 font-medium'
                            : 'text-slate-600 dark:text-slate-300'
                        }
                      >
                        {row.table_kind === 'master'
                          ? t('admin.kind.master')
                          : t('admin.kind.operational')}
                      </span>
                    </td>
                    <td className="px-6 py-3 text-end font-mono tabular-nums text-[#070c12] dark:text-white whitespace-nowrap">
                      {formatNumber(row.row_count)}
                    </td>
                    <td className="px-6 py-3 text-end font-mono tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {row.table_kind === 'operational'
                        ? formatNumber(row.reorg_eligible_count)
                        : '—'}
                    </td>
                    <td className="px-6 py-3 text-end font-mono tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {formatBytes(row.size_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Git-Style Keyword Confirmation Dialog for Non-Virgin DB Re-Initialization */}
      {confirmOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="admin-reinit-dialog-title"
        >
          <form
            onSubmit={(e) => void handleConfirmReinit(e)}
            className="w-full max-w-lg rounded-xl border border-red-300 dark:border-red-900/70 bg-white dark:bg-[#0b121b] p-6 shadow-2xl space-y-5"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <AlertTriangle
                  className="h-5 w-5 text-red-600 dark:text-red-400 shrink-0 mt-0.5"
                  aria-hidden="true"
                />
                <div className="space-y-1">
                  <h3
                    id="admin-reinit-dialog-title"
                    className="text-base font-semibold text-[#070c12] dark:text-white"
                  >
                    {t('admin.init.confirmTitle')}
                  </h3>
                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    {t('admin.init.confirmDesc', {
                      count: formatNumber(status?.articles_ingest_count ?? 0),
                      file: status?.articles_ingest_source ?? 'articles.json',
                    })}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (!initBusy) {
                    setConfirmOpen(false);
                    setKeywordInput('');
                  }
                }}
                aria-label={t('admin.init.cancelConfirm')}
                className="rounded-md p-1 text-slate-400 hover:text-[#070c12] dark:hover:text-white transition-colors"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2 text-xs">
                <label
                  htmlFor="admin-reinit-keyword"
                  className="font-semibold text-[#070c12] dark:text-white"
                >
                  {t('admin.init.keywordLabel')}
                </label>
                <code className="rounded bg-slate-100 dark:bg-[#132232] px-2 py-0.5 font-mono text-xs font-semibold text-red-700 dark:text-red-300 select-all">
                  {confirmationKeyword}
                </code>
              </div>
              <input
                id="admin-reinit-keyword"
                type="text"
                autoFocus
                autoComplete="off"
                spellCheck={false}
                value={keywordInput}
                onChange={(e) => setKeywordInput(e.target.value)}
                placeholder={t('admin.init.keywordPlaceholder', { keyword: confirmationKeyword })}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#070d14] px-3 py-2 font-mono text-sm text-[#070c12] dark:text-white focus:border-red-600 dark:focus:border-red-400 focus:outline-none"
              />
            </div>

            <div className="flex items-center justify-end gap-3 pt-2 border-t border-slate-100 dark:border-[#1a2b3c]">
              <button
                type="button"
                disabled={initBusy}
                onClick={() => {
                  setConfirmOpen(false);
                  setKeywordInput('');
                }}
                className="rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#101b27] px-4 py-2 text-xs font-semibold text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#162636] disabled:opacity-45 transition-colors whitespace-nowrap shrink-0"
              >
                {t('admin.init.cancelConfirm')}
              </button>
              <button
                type="submit"
                disabled={!keywordMatches || initBusy}
                className="inline-flex items-center gap-2 rounded-lg bg-red-600 dark:bg-red-500 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 dark:hover:bg-red-400 disabled:opacity-40 disabled:cursor-not-allowed transition-colors whitespace-nowrap shrink-0"
              >
                <Database className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                {initBusy ? t('admin.init.running') : t('admin.init.confirmExecute')}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
