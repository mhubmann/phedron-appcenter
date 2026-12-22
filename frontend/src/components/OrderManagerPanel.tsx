import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Eye,
  EyeOff,
  Play,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Square,
} from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import { usePreferences } from '../contexts/PreferencesContext';
import { matchesSearchQuery } from '../i18n/search';
import type { TranslationKey } from '../i18n/translations';
import type {
  AreaProfile,
  BusinessProfile,
  CollisionPolicy,
  SimulationMode,
  SimulationRun,
  TemperatureClass,
  TemperatureContribution,
} from '../types/api';
import {
  formatProfileTypeHeadline,
  formatTemperatureMixText,
  getCityCount,
  getCountryDisplayName,
  getPostalPatternCount,
  getTemperatureClassLabel,
  getTemperatureSegmentClass,
  groupBusinessProfilesByDivision,
  groupProfilesByCountry,
} from '../utils/regions';

interface CategoryOverrideItem {
  name: string;
  enabled: boolean;
}

interface TempContributionOverrideItem {
  temperature_class: TemperatureClass;
  contribution_factor: string;
  enabled: boolean;
}

interface OrderManagerPanelProps {
  areaProfiles: AreaProfile[];
  businessProfiles: BusinessProfile[];
  runs: SimulationRun[];
  activeRun: SimulationRun | null;
  onRunStarted: (run: SimulationRun) => void;
  onRunUpdated: (run: SimulationRun) => void;
  onRefreshRuns?: () => void;
  canCallApi: boolean;
}

const CITY_PREVIEW_LIMIT = 40;

export const OrderManagerPanel: React.FC<OrderManagerPanelProps> = ({
  areaProfiles,
  businessProfiles,
  runs,
  activeRun,
  onRunStarted,
  onRunUpdated,
  onRefreshRuns,
  canCallApi,
}) => {
  const { locale, t, formatNumber } = usePreferences();

  const [countryFilter, setCountryFilter] = useState<string>('ALL');
  const [divisionFilter, setDivisionFilter] = useState<string>('ALL');
  const [selectedProfileId, setSelectedProfileId] = useState<number>(areaProfiles[0]?.id ?? 1);
  const [selectedBusinessId, setSelectedBusinessId] = useState<number>(businessProfiles[0]?.id ?? 1);
  const [targetOrders, setTargetOrders] = useState<number>(areaProfiles[0]?.default_order_count ?? 25);
  const [existingCustomerPct, setExistingCustomerPct] = useState<number>(
    Math.round((areaProfiles[0]?.existing_customer_ratio ?? 0.92) * 100)
  );
  const [concurrency, setConcurrency] = useState<number>(
    areaProfiles[0]?.default_concurrency ?? 5
  );
  const [mode, setMode] = useState<SimulationMode>(areaProfiles[0]?.default_mode ?? 'normal');
  const [collisionPolicy, setCollisionPolicy] = useState<CollisionPolicy>('queue');
  const idempotencyKeyRef = useRef<{ fingerprint: string; key: string } | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [queueNotice, setQueueNotice] = useState<string | null>(null);
  const [showContractSpec, setShowContractSpec] = useState(false);
  const [showCoverageBrowser, setShowCoverageBrowser] = useState(false);
  const [coverageQuery, setCoverageQuery] = useState('');
  const [showAllCities, setShowAllCities] = useState(false);

  const [showExtendedOptions, setShowExtendedOptions] = useState(false);
  const [categoryOverrides, setCategoryOverrides] = useState<CategoryOverrideItem[]>(() =>
    (businessProfiles[0]?.article_categories ?? []).map((name) => ({ name, enabled: true }))
  );
  const [avgOrderLinesDraft, setAvgOrderLinesDraft] = useState<string>(() =>
    businessProfiles[0] ? String(businessProfiles[0].average_order_lines) : '1'
  );
  const [outlierExceedDraft, setOutlierExceedDraft] = useState<string>(() =>
    businessProfiles[0] ? String(businessProfiles[0].outlier_exceed_percentage) : '0'
  );
  const [tempOverrides, setTempOverrides] = useState<TempContributionOverrideItem[]>(() =>
    (businessProfiles[0]?.temperature_contribution ?? []).map((tc) => ({
      temperature_class: tc.temperature_class,
      contribution_factor: String(tc.contribution_factor),
      enabled: true,
    }))
  );

  const countryGroups = useMemo(
    () => groupProfilesByCountry(areaProfiles, locale),
    [areaProfiles, locale]
  );

  const visibleCountryGroups = useMemo(() => {
    if (countryFilter === 'ALL') return countryGroups;
    return countryGroups.filter((group) => group.countryCode === countryFilter);
  }, [countryGroups, countryFilter]);

  const divisionGroups = useMemo(
    () => groupBusinessProfilesByDivision(businessProfiles, locale),
    [businessProfiles, locale]
  );

  const visibleDivisionGroups = useMemo(() => {
    if (divisionFilter === 'ALL') return divisionGroups;
    return divisionGroups.filter((group) => group.divisionKey === divisionFilter);
  }, [divisionGroups, divisionFilter]);

  const applyProfileDefaults = (profile: AreaProfile) => {
    const cappedDefault =
      profile.max_orders !== null
        ? Math.min(profile.default_order_count, profile.max_orders)
        : profile.default_order_count;
    setTargetOrders(profile.max_orders === 0 ? 0 : Math.max(1, cappedDefault));
    setExistingCustomerPct(Math.round(profile.existing_customer_ratio * 100));
    setConcurrency(
      Math.min(profile.max_concurrency, Math.max(profile.min_concurrency, profile.default_concurrency))
    );
    setMode(profile.default_mode);
  };

  useEffect(() => {
    if (areaProfiles.length > 0 && !areaProfiles.some((p) => p.id === selectedProfileId)) {
      const first = areaProfiles[0];
      setSelectedProfileId(first.id);
      applyProfileDefaults(first);
    }
  }, [areaProfiles, selectedProfileId]);

  useEffect(() => {
    if (businessProfiles.length > 0 && !businessProfiles.some((b) => b.id === selectedBusinessId)) {
      setSelectedBusinessId(businessProfiles[0].id);
    }
  }, [businessProfiles, selectedBusinessId]);

  useEffect(() => {
    if (!activeRun || (activeRun.status !== 'running' && activeRun.status !== 'queued')) {
      return;
    }

    const timer = window.setInterval(async () => {
      try {
        const updated = await apiClient.getSimulation(activeRun.id);
        onRunUpdated(updated);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setErrorMessage(t('om.err.sessionExpired'));
        }
      }
    }, 1500);

    return () => window.clearInterval(timer);
  }, [activeRun, onRunUpdated, t]);

  const handleCountryFilterChange = (nextCountry: string) => {
    setCountryFilter(nextCountry);
    setCoverageQuery('');
    setShowAllCities(false);
    if (nextCountry === 'ALL') return;
    const current = areaProfiles.find((p) => p.id === selectedProfileId);
    if (!current || current.country_code.toUpperCase() !== nextCountry) {
      const match = areaProfiles.find((p) => p.country_code.toUpperCase() === nextCountry);
      if (match) {
        setSelectedProfileId(match.id);
        applyProfileDefaults(match);
      }
    }
  };

  const handleProfileChange = (profileId: number) => {
    setSelectedProfileId(profileId);
    setCoverageQuery('');
    setShowAllCities(false);
    const profile = areaProfiles.find((p) => p.id === profileId);
    if (profile) {
      applyProfileDefaults(profile);
    }
  };

  const handleDivisionFilterChange = (nextDiv: string) => {
    setDivisionFilter(nextDiv);
    if (nextDiv === 'ALL') return;
    const current = businessProfiles.find((b) => b.id === selectedBusinessId);
    const currentDiv = current?.profile_type?.isic_division_name ?? 'ISIC_DIVISION_NAME_UNSPECIFIED';
    if (!current || currentDiv !== nextDiv) {
      const match = divisionGroups.find((g) => g.divisionKey === nextDiv)?.profiles[0];
      if (match) {
        setSelectedBusinessId(match.id);
      }
    }
  };

  const selectedProfile = areaProfiles.find((p) => p.id === selectedProfileId);
  const selectedBusiness = businessProfiles.find((b) => b.id === selectedBusinessId);

  const resetExtendedOptions = useCallback((bp: BusinessProfile | undefined) => {
    if (!bp) {
      setCategoryOverrides([]);
      setAvgOrderLinesDraft('1');
      setOutlierExceedDraft('0');
      setTempOverrides([]);
      return;
    }
    setCategoryOverrides(
      (bp.article_categories ?? []).map((name) => ({ name, enabled: true }))
    );
    setAvgOrderLinesDraft(String(bp.average_order_lines));
    setOutlierExceedDraft(String(bp.outlier_exceed_percentage));
    setTempOverrides(
      (bp.temperature_contribution ?? []).map((tc) => ({
        temperature_class: tc.temperature_class,
        contribution_factor: String(tc.contribution_factor),
        enabled: true,
      }))
    );
  }, []);

  useEffect(() => {
    resetExtendedOptions(selectedBusiness);
  }, [selectedBusiness, resetExtendedOptions]);

  const minConcurrency = selectedProfile?.min_concurrency ?? 1;
  const maxConcurrency = selectedProfile?.max_concurrency ?? 10;
  const defaultConcurrency = selectedProfile?.default_concurrency ?? 5;
  const maxOrders = selectedProfile?.max_orders ?? null;

  const enabledCategories = useMemo(
    () => categoryOverrides.filter((c) => c.enabled).map((c) => c.name),
    [categoryOverrides]
  );

  const parsedAvgOrderLines = Number(avgOrderLinesDraft);
  const isAvgLinesValid =
    avgOrderLinesDraft.trim() !== '' &&
    Number.isInteger(parsedAvgOrderLines) &&
    parsedAvgOrderLines >= 1;
  const effectiveAvgLines = isAvgLinesValid
    ? parsedAvgOrderLines
    : (selectedBusiness?.average_order_lines ?? 1);

  const parsedOutlierPct = Number(outlierExceedDraft);
  const isOutlierPctValid =
    outlierExceedDraft.trim() !== '' &&
    Number.isFinite(parsedOutlierPct) &&
    parsedOutlierPct >= 0;
  const effectiveOutlierPct = isOutlierPctValid
    ? parsedOutlierPct
    : (selectedBusiness?.outlier_exceed_percentage ?? 0);

  const effectiveMaxOutlierLines = Math.max(
    effectiveAvgLines,
    Math.round(effectiveAvgLines * (1 + effectiveOutlierPct / 100))
  );

  const tempValidation = useMemo(() => {
    let sum = 0;
    let allEnabledFactorsValid = true;
    const enabledItems: TemperatureContribution[] = [];

    for (const row of tempOverrides) {
      if (!row.enabled) continue;
      const val = Number(row.contribution_factor);
      if (row.contribution_factor.trim() === '' || !Number.isInteger(val) || val < 1 || val > 100) {
        allEnabledFactorsValid = false;
      } else {
        sum += val;
        enabledItems.push({
          temperature_class: row.temperature_class,
          contribution_factor: val,
        });
      }
    }

    return {
      sum,
      allEnabledFactorsValid,
      exceedsLimit: sum > 100,
      enabledItems,
    };
  }, [tempOverrides]);

  const hasExtendedModifications = useMemo(() => {
    if (!selectedBusiness) return false;
    const anyCategoryDisabled = categoryOverrides.some((c) => !c.enabled);
    const avgChanged = avgOrderLinesDraft !== String(selectedBusiness.average_order_lines);
    const outlierChanged =
      outlierExceedDraft !== String(selectedBusiness.outlier_exceed_percentage);
    const defaultsTemp = selectedBusiness.temperature_contribution ?? [];
    const tempChanged =
      tempOverrides.length !== defaultsTemp.length ||
      tempOverrides.some(
        (tc, idx) =>
          !tc.enabled ||
          tc.contribution_factor !== String(defaultsTemp[idx]?.contribution_factor ?? '')
      );
    return anyCategoryDisabled || avgChanged || outlierChanged || tempChanged;
  }, [
    selectedBusiness,
    categoryOverrides,
    avgOrderLinesDraft,
    outlierExceedDraft,
    tempOverrides,
  ]);

  const toggleCategoryEnabled = (categoryName: string) => {
    setCategoryOverrides((prev) =>
      prev.map((item) =>
        item.name === categoryName ? { ...item, enabled: !item.enabled } : item
      )
    );
  };

  const toggleTempEnabled = (temperatureClass: TemperatureClass) => {
    setTempOverrides((prev) =>
      prev.map((item) =>
        item.temperature_class === temperatureClass
          ? { ...item, enabled: !item.enabled }
          : item
      )
    );
  };

  const updateTempFactor = (temperatureClass: TemperatureClass, nextValue: string) => {
    setTempOverrides((prev) =>
      prev.map((item) =>
        item.temperature_class === temperatureClass
          ? { ...item, contribution_factor: nextValue }
          : item
      )
    );
  };

  const filteredAllowedCities = useMemo(() => {
    if (!selectedProfile) return [];
    const cities =
      selectedProfile.allowed_cities.length > 0
        ? selectedProfile.allowed_cities
        : [
            {
              name: selectedProfile.default_city,
              postal_code_patterns: selectedProfile.postal_code_patterns,
            },
          ];
    if (!coverageQuery.trim()) return cities;
    return cities.filter(
      (c) =>
        matchesSearchQuery(c.name, coverageQuery, locale) ||
        c.postal_code_patterns.some((pat) => matchesSearchQuery(pat, coverageQuery, locale))
    );
  }, [selectedProfile, coverageQuery, locale]);

  const displayedAllowedCities = useMemo(() => {
    if (coverageQuery.trim() || showAllCities) return filteredAllowedCities;
    return filteredAllowedCities.slice(0, CITY_PREVIEW_LIMIT);
  }, [filteredAllowedCities, coverageQuery, showAllCities]);

  const handleStartSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    if (maxOrders === 0) {
      setErrorMessage(
        t('om.err.ordersDisabled', {
          region: selectedProfile?.name ?? t('om.regionProfile'),
        })
      );
      return;
    }
    if (!Number.isFinite(targetOrders) || targetOrders < 1) {
      setErrorMessage(t('om.err.minOneOrder'));
      return;
    }
    if (maxOrders !== null && targetOrders > maxOrders) {
      setErrorMessage(
        t('om.err.exceedsMaxOrders', {
          orders: formatNumber(targetOrders),
          region: selectedProfile?.name ?? t('om.regionProfile'),
          max: formatNumber(maxOrders),
        })
      );
      return;
    }

    if (selectedBusiness) {
      if (enabledCategories.length === 0) {
        setShowExtendedOptions(true);
        setErrorMessage(t('om.err.extMinOneCategory'));
        return;
      }
      if (!isAvgLinesValid) {
        setShowExtendedOptions(true);
        setErrorMessage(t('om.err.extMinAvgLines'));
        return;
      }
      if (!isOutlierPctValid) {
        setShowExtendedOptions(true);
        setErrorMessage(t('om.err.extMinOutlierPct'));
        return;
      }
      if (!tempValidation.allEnabledFactorsValid) {
        setShowExtendedOptions(true);
        setErrorMessage(t('om.err.extTempFactorRange'));
        return;
      }
      if (tempValidation.exceedsLimit) {
        setShowExtendedOptions(true);
        setErrorMessage(
          t('om.err.extTempSumExceeds', { sum: formatNumber(tempValidation.sum) })
        );
        return;
      }
    }

    setSubmitting(true);
    setQueueNotice(null);

    const requestBody = {
      area_profile_id: selectedProfileId,
      business_profile_id: selectedBusiness?.id,
      target_orders: Math.floor(targetOrders),
      existing_customer_ratio: Math.min(1, Math.max(0, existingCustomerPct / 100)),
      concurrency: Math.min(maxConcurrency, Math.max(minConcurrency, concurrency)),
      mode,
      article_categories: selectedBusiness ? enabledCategories : undefined,
      average_order_lines: selectedBusiness ? parsedAvgOrderLines : undefined,
      outlier_exceed_percentage: selectedBusiness ? parsedOutlierPct : undefined,
      temperature_contribution:
        selectedBusiness && selectedBusiness.temperature_contribution.length > 0
          ? tempValidation.enabledItems
          : undefined,
      collision_policy: collisionPolicy,
    };

    const fingerprint = JSON.stringify(requestBody);
    let idemKey: string;
    if (idempotencyKeyRef.current?.fingerprint === fingerprint) {
      idemKey = idempotencyKeyRef.current.key;
    } else {
      idemKey =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
      idempotencyKeyRef.current = { fingerprint, key: idemKey };
    }

    try {
      const run = await apiClient.startSimulation({
        ...requestBody,
        idempotency_key: idemKey,
      });
      idempotencyKeyRef.current = null;
      resetExtendedOptions(selectedBusiness);
      if (run.deduplicated) {
        setQueueNotice(
          t('om.deduplicatedNotice', {
            region: run.area_profile_name ?? selectedProfile?.name ?? String(selectedProfileId),
          })
        );
      } else if (run.status === 'queued') {
        const pos = run.queue_position ?? selectedRegionQueuedCount + 1;
        setQueueNotice(
          t('om.queuedSuccess', {
            pos: formatNumber(pos),
            region: run.area_profile_name ?? selectedProfile?.name ?? String(selectedProfileId),
          })
        );
      }
      onRunStarted(run);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        idempotencyKeyRef.current = null;
        setErrorMessage(
          t('om.err.collisionConflict', {
            region: selectedProfile?.name ?? String(selectedProfileId),
          })
        );
      } else if (err instanceof ApiError && err.status === 504) {
        setErrorMessage(t('om.err.collisionTimeout'));
      } else {
        setErrorMessage(err instanceof Error ? err.message : t('om.err.startFailed'));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelSimulation = async () => {
    if (!activeRun) return;
    setCancelling(true);
    setErrorMessage(null);
    try {
      await apiClient.cancelSimulation(activeRun.id);
      const refreshed = await apiClient.getSimulation(activeRun.id);
      onRunUpdated(refreshed);
      onRefreshRuns?.();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : t('om.err.cancelFailed'));
    } finally {
      setCancelling(false);
    }
  };

  const processedCount = activeRun
    ? activeRun.completed_orders + activeRun.failed_orders + activeRun.aborted_orders
    : 0;
  const progressPct =
    activeRun && activeRun.target_orders > 0
      ? Math.min(100, Math.round((processedCount / activeRun.target_orders) * 100))
      : 0;
  const isRunning = activeRun?.status === 'running' || activeRun?.status === 'queued';

  const selectedRegionHasActiveRun = runs.some(
    (r) => r.area_profile_id === selectedProfileId && r.status === 'running'
  );
  const selectedRegionQueuedCount = runs.filter(
    (r) => r.area_profile_id === selectedProfileId && r.status === 'queued'
  ).length;

  const formatRunStatus = (status: string) => {
    const key = `status.${status}` as TranslationKey;
    const translated = t(key);
    return translated === key ? status : translated;
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-3 border-b border-slate-200 dark:border-[#1a2b3c] pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-cyan-700 dark:text-cyan-300">
            {t('om.kicker')}
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#070c12] dark:text-white">
            {t('om.title')}
          </h1>
        </div>
        <button
          type="button"
          onClick={() => setShowContractSpec((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0"
        >
          {showContractSpec ? t('om.hideSequence') : t('om.inspectSequence')}
          {showContractSpec ? (
            <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </button>
      </div>

      {showContractSpec && (
        <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-5 text-xs text-slate-700 dark:text-slate-300 space-y-2">
          <div className="font-semibold text-[#070c12] dark:text-white">
            {t('om.contractTitle')}
          </div>
          <ol className="list-decimal ps-5 space-y-1 leading-relaxed">
            <li>{t('om.contractStep1')}</li>
            <li>{t('om.contractStep2')}</li>
            <li>{t('om.contractStep3')}</li>
            <li>{t('om.contractStep4')}</li>
            <li>{t('om.contractStep5')}</li>
          </ol>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/40 p-4 text-sm text-red-900 dark:text-red-200"
        >
          <AlertCircle className="h-4 w-4 text-red-600 dark:text-red-400 mt-0.5 shrink-0" aria-hidden="true" />
          <div>{errorMessage}</div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12 items-start">
        {/* Left: Simulation Parameter Form */}
        <form
          onSubmit={(e) => void handleStartSimulation(e)}
          className="lg:col-span-5 rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 space-y-5"
        >
          <div>
            <h2 className="text-base font-semibold text-[#070c12] dark:text-white">
              {t('om.runParameters')}
            </h2>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t('om.runParametersDesc')}
            </p>
          </div>

          <div className="space-y-2.5">
            {countryGroups.length > 1 && (
              <div className="space-y-1.5">
                <span className="block text-xs font-medium text-slate-700 dark:text-slate-300">
                  {t('om.country')}
                </span>
                <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
                  <button
                    type="button"
                    onClick={() => handleCountryFilterChange('ALL')}
                    className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                      countryFilter === 'ALL'
                        ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                        : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                    }`}
                  >
                    {t('om.allCount', { count: formatNumber(areaProfiles.length) })}
                  </button>
                  {countryGroups.map((group) => (
                    <button
                      key={group.countryCode}
                      type="button"
                      onClick={() => handleCountryFilterChange(group.countryCode)}
                      className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                        countryFilter === group.countryCode
                          ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                          : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                      }`}
                    >
                      {group.countryCode} · {group.countryName}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              <label
                htmlFor="region-profile-select"
                className="block text-xs font-medium text-slate-700 dark:text-slate-200"
              >
                {t('om.regionProfile')}
              </label>
              <select
                id="region-profile-select"
                value={selectedProfileId}
                onChange={(e) => handleProfileChange(Number(e.target.value))}
                disabled={areaProfiles.length === 0}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#060a0f] px-3 py-2 text-sm text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27]"
              >
                {areaProfiles.length === 0 ? (
                  <option value={1}>{t('om.connectBackendRegions')}</option>
                ) : (
                  visibleCountryGroups.map((group) => (
                    <optgroup
                      key={group.countryCode}
                      label={`${group.countryName} (${group.countryCode})`}
                    >
                      {group.profiles.map((profile) => {
                        const count = getCityCount(profile);
                        const cityWord =
                          count === 1 ? t('om.citySingular') : t('om.cityPlural');
                        return (
                          <option key={profile.id} value={profile.id}>
                            {t('om.optionRegion', {
                              name: profile.name,
                              locale: profile.locale,
                              count: formatNumber(count),
                              cityWord,
                            })}
                          </option>
                        );
                      })}
                    </optgroup>
                  ))
                )}
              </select>

              {selectedProfile && (
                <div className="space-y-2 pt-0.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
                    <span className="tabular-nums">
                      {getCountryDisplayName(selectedProfile.country_code, locale)} ·{' '}
                      <strong className="font-medium text-[#070c12] dark:text-white">
                        {t('om.coreCity', { city: selectedProfile.default_city })}
                      </strong>{' '}
                      · {formatNumber(getCityCount(selectedProfile))}{' '}
                      {getCityCount(selectedProfile) === 1
                        ? t('om.citySingular')
                        : t('om.cityPlural')}{' '}
                      · {t('om.postalPatternsCount', { count: formatNumber(getPostalPatternCount(selectedProfile)) })}
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowCoverageBrowser((prev) => !prev)}
                      className="inline-flex items-center gap-1 text-xs font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200 whitespace-nowrap shrink-0"
                    >
                      {showCoverageBrowser ? t('om.hideCoverage') : t('om.browseCities')}
                      {showCoverageBrowser ? (
                        <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                    </button>
                  </div>

                  {showCoverageBrowser && (
                    <div className="rounded-lg border border-slate-200 dark:border-[#1a2b3c] bg-slate-50 dark:bg-[#060a0f] p-3 space-y-2.5">
                      <div className="relative">
                        <Search
                          className="pointer-events-none absolute start-2.5 top-2 h-3.5 w-3.5 text-slate-400"
                          aria-hidden="true"
                        />
                        <input
                          type="search"
                          value={coverageQuery}
                          onChange={(e) => setCoverageQuery(e.target.value)}
                          placeholder={t('om.filterCitiesPlaceholder', {
                            count: formatNumber(getCityCount(selectedProfile)),
                          })}
                          className="w-full rounded-md border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] py-1.5 ps-8 pe-3 text-xs text-[#070c12] dark:text-white placeholder:text-slate-400 focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
                        />
                      </div>

                      {displayedAllowedCities.length === 0 ? (
                        <p className="py-2 text-center text-xs text-slate-500 dark:text-slate-400">
                          {t('om.noCityMatched', { query: coverageQuery })}
                        </p>
                      ) : (
                        <div className="max-h-52 overflow-y-auto divide-y divide-slate-200/70 dark:divide-[#1a2b3c] rounded-md border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b]">
                          {displayedAllowedCities.map((city) => (
                            <div
                              key={city.name}
                              className="px-3 py-1.5 text-xs flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3"
                            >
                              <span className="font-medium text-[#070c12] dark:text-white shrink-0">
                                {city.name}
                              </span>
                              <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400 sm:text-end break-words">
                                {city.postal_code_patterns.join(', ')}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {!coverageQuery.trim() && filteredAllowedCities.length > CITY_PREVIEW_LIMIT && (
                        <div className="flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
                          <span>
                            {t('om.showingMunicipalities', {
                              shown: formatNumber(displayedAllowedCities.length),
                              total: formatNumber(filteredAllowedCities.length),
                            })}
                          </span>
                          <button
                            type="button"
                            onClick={() => setShowAllCities((prev) => !prev)}
                            className="font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200"
                          >
                            {showAllCities
                              ? t('om.showFewer')
                              : t('om.showAllCount', { count: formatNumber(filteredAllowedCities.length) })}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="space-y-2.5">
            {divisionGroups.length > 1 && (
              <div className="space-y-1.5">
                <span className="block text-xs font-medium text-slate-700 dark:text-slate-200">
                  {t('om.isicTradeDivision')}
                </span>
                <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
                  <button
                    type="button"
                    onClick={() => handleDivisionFilterChange('ALL')}
                    className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                      divisionFilter === 'ALL'
                        ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                        : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                    }`}
                  >
                    {t('om.allCount', { count: formatNumber(businessProfiles.length) })}
                  </button>
                  {divisionGroups.map((group) => (
                    <button
                      key={group.divisionKey}
                      type="button"
                      onClick={() => handleDivisionFilterChange(group.divisionKey)}
                      className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                        divisionFilter === group.divisionKey
                          ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                          : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                      }`}
                    >
                      {group.shortLabel} ({formatNumber(group.profiles.length)})
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              <label
                htmlFor="business-profile-select"
                className="block text-xs font-medium text-slate-700 dark:text-slate-200"
              >
                {t('om.businessProfile')}
              </label>
              <select
                id="business-profile-select"
                value={selectedBusinessId}
                onChange={(e) => setSelectedBusinessId(Number(e.target.value))}
                disabled={businessProfiles.length === 0}
                className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#060a0f] px-3 py-2 text-sm text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27]"
              >
                {businessProfiles.length === 0 ? (
                  <option value={1}>{t('om.connectBackendBusiness')}</option>
                ) : (
                  visibleDivisionGroups.map((group) => (
                    <optgroup key={group.divisionKey} label={group.label}>
                      {group.profiles.map((bp) => {
                        const ch =
                          bp.profile_type?.channel_type &&
                          bp.profile_type.channel_type !== 'CHANNEL_TYPE_UNSPECIFIED'
                            ? `${bp.profile_type.channel_type} · `
                            : '';
                        return (
                          <option key={bp.id} value={bp.id}>
                            {t('om.optionBusiness', {
                              name: bp.name,
                              channelPrefix: ch,
                              avg: formatNumber(bp.average_order_lines),
                              pct: formatNumber(bp.outlier_exceed_percentage),
                            })}
                          </option>
                        );
                      })}
                    </optgroup>
                  ))
                )}
              </select>
            </div>
            {selectedBusiness && (
              <div className="border-t border-slate-100 dark:border-[#1a2b3c] pt-2.5 text-xs text-slate-600 dark:text-slate-300 space-y-2">
                {selectedBusiness.profile_type &&
                  (selectedBusiness.profile_type.isic_division_code > 0 ||
                    selectedBusiness.profile_type.channel_type !== 'CHANNEL_TYPE_UNSPECIFIED') && (
                    <div className="space-y-0.5">
                      <div className="font-mono text-[11px] tabular-nums text-slate-700 dark:text-slate-300">
                        <span className="font-sans font-medium text-slate-700 dark:text-white">
                          {t('om.isicAndChannel')}
                        </span>{' '}
                        {formatProfileTypeHeadline(selectedBusiness.profile_type, locale)}
                      </div>
                      {selectedBusiness.profile_type.isic_subdivision_name && (
                        <div className="text-[11px] text-slate-500 dark:text-slate-400">
                          {selectedBusiness.profile_type.isic_subdivision_name}
                        </div>
                      )}
                    </div>
                  )}
                <div>
                  <span className="font-medium text-slate-700 dark:text-white">
                    {t('om.categoriesLabel')}
                  </span>{' '}
                  <span>{enabledCategories.join(', ') || '—'}</span>
                  {categoryOverrides.length - enabledCategories.length > 0 && (
                    <span className="ms-1.5 font-mono text-[11px] text-amber-700 dark:text-amber-300">
                      (
                      {t('om.ext.disabledCategoriesCount', {
                        disabled: formatNumber(categoryOverrides.length - enabledCategories.length),
                      })}
                      )
                    </span>
                  )}
                </div>
                <div className="font-mono text-[11px] tabular-nums text-slate-500 dark:text-slate-400">
                  {t('om.linesSummary', {
                    avg: formatNumber(effectiveAvgLines),
                    pct: formatNumber(effectiveOutlierPct),
                    max: formatNumber(effectiveMaxOutlierLines),
                  })}
                </div>
                <div className="space-y-1">
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="font-medium text-slate-700 dark:text-white">
                      {t('om.temperatureMix')}
                    </span>
                    <span
                      className={`font-mono tabular-nums ${
                        tempValidation.exceedsLimit
                          ? 'text-red-600 dark:text-red-400 font-semibold'
                          : 'text-slate-500 dark:text-slate-400'
                      }`}
                    >
                      {tempValidation.enabledItems.length > 0
                        ? t('om.weightedPct', {
                            pct: formatNumber(tempValidation.sum),
                          })
                        : t('om.arbitrary')}
                    </span>
                  </div>
                  {tempValidation.enabledItems.length > 0 && (
                    <div
                      className="flex h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-[#101b27]"
                      aria-label={formatTemperatureMixText(tempValidation.enabledItems, locale)}
                    >
                      {tempValidation.enabledItems.map((item) => (
                        <div
                          key={item.temperature_class}
                          title={`${getTemperatureClassLabel(item.temperature_class, locale)}: ${item.contribution_factor}%`}
                          className={getTemperatureSegmentClass(item.temperature_class)}
                          style={{
                            width: `${Math.min(100, Math.max(0, item.contribution_factor))}%`,
                          }}
                        />
                      ))}
                    </div>
                  )}
                  <div className="font-mono text-[11px] tabular-nums text-slate-500 dark:text-slate-400">
                    {formatTemperatureMixText(tempValidation.enabledItems, locale)}
                  </div>
                </div>

                {/* Collapsible Extended Options */}
                <div className="pt-2 border-t border-slate-100 dark:border-[#1a2b3c]">
                  <button
                    type="button"
                    aria-expanded={showExtendedOptions}
                    onClick={() => setShowExtendedOptions((prev) => !prev)}
                    className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 dark:border-[#1f3448] bg-slate-50/70 dark:bg-[#070d14] px-3 py-2 text-start transition-colors hover:border-cyan-600/40 dark:hover:border-cyan-400/40"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <SlidersHorizontal
                        className="h-3.5 w-3.5 shrink-0 text-cyan-700 dark:text-cyan-300"
                        aria-hidden="true"
                      />
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-[#070c12] dark:text-white">
                            {t('om.ext.title')}
                          </span>
                          {hasExtendedModifications && (
                            <span className="font-mono text-[10px] font-semibold uppercase tracking-wide text-cyan-700 dark:text-cyan-300">
                              · {t('om.ext.modified')}
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                          {t('om.ext.subtitle')}
                        </p>
                      </div>
                    </div>
                    {showExtendedOptions ? (
                      <ChevronUp className="h-4 w-4 shrink-0 text-slate-500 dark:text-slate-400" aria-hidden="true" />
                    ) : (
                      <ChevronDown className="h-4 w-4 shrink-0 text-slate-500 dark:text-slate-400" aria-hidden="true" />
                    )}
                  </button>

                  {showExtendedOptions && (
                    <div className="mt-2.5 rounded-lg border border-slate-200 dark:border-[#1a2b3c] bg-slate-50 dark:bg-[#060a0f] p-3.5 space-y-4">
                      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200/80 dark:border-[#1a2b3c] pb-2.5">
                        <p className="text-[11px] leading-relaxed text-slate-500 dark:text-slate-400 flex-1">
                          {t('om.ext.nonPersistedNotice')}
                        </p>
                        {hasExtendedModifications && (
                          <button
                            type="button"
                            onClick={() => resetExtendedOptions(selectedBusiness)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200 disabled:opacity-50 whitespace-nowrap shrink-0"
                          >
                            <RotateCcw className="h-3 w-3" aria-hidden="true" />
                            {t('om.ext.resetDefaults')}
                          </button>
                        )}
                      </div>

                      {/* 1. Article Categories */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-semibold text-[#070c12] dark:text-white">
                            {t('om.ext.categories')}
                          </span>
                          <span
                            className={`font-mono text-[11px] tabular-nums ${
                              enabledCategories.length === 0
                                ? 'text-red-600 dark:text-red-400 font-semibold'
                                : 'text-slate-500 dark:text-slate-400'
                            }`}
                          >
                            {t('om.ext.categoriesCount', {
                              enabled: formatNumber(enabledCategories.length),
                              total: formatNumber(categoryOverrides.length),
                            })}
                          </span>
                        </div>
                        <div className="max-h-44 overflow-y-auto divide-y divide-slate-200/70 dark:divide-[#1a2b3c] rounded-md border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b]">
                          {categoryOverrides.map((cat) => (
                            <div
                              key={cat.name}
                              className="flex items-center justify-between gap-2 px-3 py-1.5 text-xs"
                            >
                              <span
                                className={
                                  cat.enabled
                                    ? 'text-[#070c12] dark:text-white font-medium'
                                    : 'text-slate-400 dark:text-slate-500 line-through'
                                }
                              >
                                {cat.name}
                              </span>
                              <button
                                type="button"
                                onClick={() => toggleCategoryEnabled(cat.name)}
                                aria-pressed={cat.enabled}
                                aria-label={
                                  cat.enabled
                                    ? t('om.ext.disableCategory', { name: cat.name })
                                    : t('om.ext.enableCategory', { name: cat.name })
                                }
                                title={
                                  cat.enabled
                                    ? t('om.ext.disableCategory', { name: cat.name })
                                    : t('om.ext.enableCategory', { name: cat.name })
                                }
                                className={`inline-flex items-center justify-center rounded-md p-1 transition-colors disabled:opacity-50 ${
                                  cat.enabled
                                    ? 'text-cyan-700 dark:text-cyan-300 hover:bg-cyan-50 dark:hover:bg-cyan-950/40'
                                    : 'text-slate-400 dark:text-slate-500 hover:bg-slate-100 dark:hover:bg-[#101b27]'
                                }`}
                              >
                                {cat.enabled ? (
                                  <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                                ) : (
                                  <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                                )}
                              </button>
                            </div>
                          ))}
                        </div>
                        {enabledCategories.length === 0 && (
                          <p className="text-[11px] font-medium text-red-600 dark:text-red-400">
                            {t('om.err.extMinOneCategory')}
                          </p>
                        )}
                      </div>

                      {/* 2 & 3. Average Order Lines & Outlier Exceed % */}
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div className="space-y-1">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <label
                              htmlFor="ext-avg-order-lines"
                              className="font-semibold text-[#070c12] dark:text-white"
                            >
                              {t('om.ext.avgOrderLines')}
                            </label>
                            <span className="font-mono text-[10px] tabular-nums text-slate-500 dark:text-slate-400">
                              {t('om.ext.minOne')}
                            </span>
                          </div>
                          <input
                            id="ext-avg-order-lines"
                            type="number"
                            min={1}
                            step={1}
                            value={avgOrderLinesDraft}
                            onChange={(e) => setAvgOrderLinesDraft(e.target.value)}
                            className={`w-full rounded-md border bg-white dark:bg-[#0b121b] px-2.5 py-1.5 text-xs font-mono tabular-nums text-[#070c12] dark:text-white focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27] ${
                              isAvgLinesValid
                                ? 'border-slate-300 dark:border-[#1f3448] focus:border-cyan-600 dark:focus:border-cyan-400'
                                : 'border-red-500 dark:border-red-500'
                            }`}
                          />
                          {isAvgLinesValid ? (
                            <p className="font-mono text-[10px] tabular-nums text-slate-500 dark:text-slate-400">
                              {t('om.defaultVal', {
                                val: formatNumber(selectedBusiness.average_order_lines),
                              })}
                            </p>
                          ) : (
                            <p className="text-[10px] font-medium text-red-600 dark:text-red-400">
                              {t('om.err.extMinAvgLines')}
                            </p>
                          )}
                        </div>

                        <div className="space-y-1">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <label
                              htmlFor="ext-outlier-exceed-pct"
                              className="font-semibold text-[#070c12] dark:text-white"
                            >
                              {t('om.ext.outlierExceedPct')}
                            </label>
                            <span className="font-mono text-[10px] tabular-nums text-slate-500 dark:text-slate-400">
                              {t('om.ext.minZero')}
                            </span>
                          </div>
                          <input
                            id="ext-outlier-exceed-pct"
                            type="number"
                            min={0}
                            step="any"
                            value={outlierExceedDraft}
                            onChange={(e) => setOutlierExceedDraft(e.target.value)}
                            className={`w-full rounded-md border bg-white dark:bg-[#0b121b] px-2.5 py-1.5 text-xs font-mono tabular-nums text-[#070c12] dark:text-white focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27] ${
                              isOutlierPctValid
                                ? 'border-slate-300 dark:border-[#1f3448] focus:border-cyan-600 dark:focus:border-cyan-400'
                                : 'border-red-500 dark:border-red-500'
                            }`}
                          />
                          {isOutlierPctValid ? (
                            <p className="font-mono text-[10px] tabular-nums text-slate-500 dark:text-slate-400">
                              {t('om.defaultVal', {
                                val: `${formatNumber(selectedBusiness.outlier_exceed_percentage)}%`,
                              })}{' '}
                              ·{' '}
                              {t('om.ext.maxNaturalLines', {
                                max: formatNumber(effectiveMaxOutlierLines),
                              })}
                            </p>
                          ) : (
                            <p className="text-[10px] font-medium text-red-600 dark:text-red-400">
                              {t('om.err.extMinOutlierPct')}
                            </p>
                          )}
                        </div>
                      </div>

                      {/* 4. Temperature Contribution */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-[#070c12] dark:text-white">
                            {t('om.ext.temperatureContribution')}
                          </span>
                          {tempOverrides.length > 0 && (
                            <span
                              className={`font-mono text-[11px] tabular-nums ${
                                tempValidation.exceedsLimit || !tempValidation.allEnabledFactorsValid
                                  ? 'text-red-600 dark:text-red-400 font-semibold'
                                  : 'text-slate-500 dark:text-slate-400'
                              }`}
                            >
                              {t('om.ext.tempSum', { sum: formatNumber(tempValidation.sum) })}
                            </span>
                          )}
                        </div>

                        {tempOverrides.length === 0 ? (
                          <p className="rounded-md border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] px-3 py-2 text-[11px] text-slate-500 dark:text-slate-400">
                            {t('om.ext.tempArbitraryNote')}
                          </p>
                        ) : (
                          <div className="divide-y divide-slate-200/70 dark:divide-[#1a2b3c] rounded-md border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b]">
                            {tempOverrides.map((tc) => {
                              const label = getTemperatureClassLabel(tc.temperature_class, locale);
                              const parsedFactor = Number(tc.contribution_factor);
                              const rowValid =
                                !tc.enabled ||
                                (tc.contribution_factor.trim() !== '' &&
                                  Number.isInteger(parsedFactor) &&
                                  parsedFactor >= 1 &&
                                  parsedFactor <= 100);
                              return (
                                <div
                                  key={tc.temperature_class}
                                  className="flex items-center justify-between gap-2 px-3 py-1.5 text-xs"
                                >
                                  <div className="flex items-center gap-2 min-w-0">
                                    <span
                                      className={`h-2 w-2 rounded-xs shrink-0 ${
                                        tc.enabled
                                          ? getTemperatureSegmentClass(tc.temperature_class)
                                          : 'bg-slate-300 dark:bg-slate-700'
                                      }`}
                                      aria-hidden="true"
                                    />
                                    <span
                                      className={
                                        tc.enabled
                                          ? 'font-medium text-[#070c12] dark:text-white truncate'
                                          : 'text-slate-400 dark:text-slate-500 line-through truncate'
                                      }
                                    >
                                      {label}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-2 shrink-0">
                                    <div className="relative flex items-center">
                                      <input
                                        type="number"
                                        min={1}
                                        max={100}
                                        step={1}
                                        aria-label={t('om.ext.tempWeightAria', { zone: label })}
                                        value={tc.contribution_factor}
                                        onChange={(e) =>
                                          updateTempFactor(tc.temperature_class, e.target.value)
                                        }
                                        disabled={!tc.enabled}
                                        className={`w-16 rounded-md border bg-slate-50 dark:bg-[#060a0f] py-1 ps-2 pe-5 text-end font-mono text-xs tabular-nums text-[#070c12] dark:text-white focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27] disabled:text-slate-400 dark:disabled:text-slate-500 ${
                                          rowValid
                                            ? 'border-slate-300 dark:border-[#1f3448] focus:border-cyan-600 dark:focus:border-cyan-400'
                                            : 'border-red-500 dark:border-red-500'
                                        }`}
                                      />
                                      <span className="pointer-events-none absolute end-1.5 font-mono text-[10px] text-slate-400">
                                        %
                                      </span>
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => toggleTempEnabled(tc.temperature_class)}
                                      aria-pressed={tc.enabled}
                                      aria-label={
                                        tc.enabled
                                          ? t('om.ext.disableTemp', { zone: label })
                                          : t('om.ext.enableTemp', { zone: label })
                                      }
                                      title={
                                        tc.enabled
                                          ? t('om.ext.disableTemp', { zone: label })
                                          : t('om.ext.enableTemp', { zone: label })
                                      }
                                      className={`inline-flex items-center justify-center rounded-md p-1 transition-colors disabled:opacity-50 ${
                                        tc.enabled
                                          ? 'text-cyan-700 dark:text-cyan-300 hover:bg-cyan-50 dark:hover:bg-cyan-950/40'
                                          : 'text-slate-400 dark:text-slate-500 hover:bg-slate-100 dark:hover:bg-[#101b27]'
                                      }`}
                                    >
                                      {tc.enabled ? (
                                        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                                      ) : (
                                        <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                                      )}
                                    </button>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {!tempValidation.allEnabledFactorsValid && (
                          <p className="text-[11px] font-medium text-red-600 dark:text-red-400">
                            {t('om.err.extTempFactorRange')}
                          </p>
                        )}
                        {tempValidation.exceedsLimit && (
                          <p className="text-[11px] font-medium text-red-600 dark:text-red-400">
                            {t('om.err.extTempSumExceeds', {
                              sum: formatNumber(tempValidation.sum),
                            })}
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label
                htmlFor="target-orders-input"
                className="font-medium text-slate-700 dark:text-slate-200"
              >
                {t('om.numberOfOrders')}
              </label>
              <span className="font-mono text-[11px] tabular-nums text-slate-500 dark:text-slate-400">
                {maxOrders === null
                  ? t('om.minOneNoCap')
                  : maxOrders === 0
                    ? t('om.maxZeroDisabled')
                    : t('om.minOneMaxCap', { max: formatNumber(maxOrders) })}
              </span>
            </div>
            <input
              id="target-orders-input"
              type="number"
              min={maxOrders === 0 ? 0 : 1}
              max={maxOrders ?? undefined}
              value={targetOrders}
              onChange={(e) => setTargetOrders(Number(e.target.value))}
              disabled={maxOrders === 0}
              className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#060a0f] px-3 py-2 text-sm font-mono tabular-nums text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none disabled:bg-slate-100 dark:disabled:bg-[#101b27]"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label
                htmlFor="concurrency-range"
                className="font-medium text-slate-700 dark:text-slate-200"
              >
                {t('om.concurrentShoppers')}
              </label>
              <span className="font-mono font-semibold tabular-nums text-[#070c12] dark:text-white">
                {formatNumber(concurrency)}{' '}
                {concurrency === 1 ? t('om.shopperSingular') : t('om.shopperPlural')}
              </span>
            </div>
            <input
              id="concurrency-range"
              type="range"
              min={minConcurrency}
              max={maxConcurrency}
              step={1}
              value={concurrency}
              onChange={(e) => setConcurrency(Number(e.target.value))}
              className="w-full accent-cyan-600 dark:accent-cyan-400"
            />
            <div className="flex items-center justify-between text-[11px] font-mono tabular-nums text-slate-400 dark:text-slate-400">
              <span>{formatNumber(minConcurrency)}</span>
              <span>{t('om.defaultVal', { val: formatNumber(defaultConcurrency) })}</span>
              <span>{formatNumber(maxConcurrency)}</span>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label
                htmlFor="existing-customer-range"
                className="font-medium text-slate-700 dark:text-slate-200"
              >
                {t('om.existingCustomerRate')}
              </label>
              <span className="font-mono font-semibold tabular-nums text-[#070c12] dark:text-white">
                {t('om.reusedVsFaker', {
                  reused: formatNumber(existingCustomerPct),
                  faker: formatNumber(100 - existingCustomerPct),
                })}
              </span>
            </div>
            <input
              id="existing-customer-range"
              type="range"
              min={0}
              max={100}
              step={1}
              value={existingCustomerPct}
              onChange={(e) => setExistingCustomerPct(Number(e.target.value))}
              className="w-full accent-cyan-600 dark:accent-cyan-400"
            />
            <p className="text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              {t('om.existingCustomerGuardrail')}
            </p>
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-slate-700 dark:text-slate-200">
              {t('om.deliveryMode')}
            </span>
            <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
              <button
                type="button"
                onClick={() => setMode('fast')}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'fast'
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('om.modeFast')}
              </button>
              <button
                type="button"
                onClick={() => setMode('normal')}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'normal'
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('om.modeNormal')}
              </button>
              <button
                type="button"
                onClick={() => setMode('slow')}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'slow'
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('om.modeSlow')}
              </button>
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-slate-700 dark:text-slate-200">
              {t('om.collisionPolicy')}
            </span>
            <div className="grid grid-cols-2 gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
              <button
                type="button"
                onClick={() => setCollisionPolicy('queue')}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  collisionPolicy === 'queue'
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('om.collisionQueue')}
              </button>
              <button
                type="button"
                onClick={() => setCollisionPolicy('single_winner')}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  collisionPolicy === 'single_winner'
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {t('om.collisionSingleWinner')}
              </button>
            </div>
            <p className="text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              {collisionPolicy === 'single_winner'
                ? t('om.collisionSingleWinnerHint')
                : t('om.collisionQueueHint')}
            </p>
          </div>

          <div className="flex items-center gap-3 pt-2">
            <div className="relative flex-1">
              <button
                type="submit"
                disabled={!canCallApi || submitting || areaProfiles.length === 0 || maxOrders === 0}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-4 py-2.5 text-sm font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors disabled:cursor-not-allowed disabled:bg-slate-300 dark:disabled:bg-slate-800 dark:disabled:text-slate-500 whitespace-nowrap"
              >
                <Play className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
                {submitting
                  ? t('om.starting')
                  : selectedRegionHasActiveRun && collisionPolicy === 'queue'
                    ? t('om.queueSimulation')
                    : t('om.startSimulation')}
              </button>
              {selectedRegionQueuedCount > 0 && (
                <span
                  aria-label={t('om.queuedBadgeTitle', { count: formatNumber(selectedRegionQueuedCount) })}
                  title={t('om.queuedBadgeTitle', { count: formatNumber(selectedRegionQueuedCount) })}
                  className="pointer-events-none absolute -top-2 -end-2 flex h-5 min-w-[20px] items-center justify-center rounded-full bg-amber-500 px-1.5 font-mono text-[11px] font-bold leading-none tabular-nums text-[#050a0f] shadow-sm ring-2 ring-white dark:ring-[#0b121b]"
                >
                  {formatNumber(selectedRegionQueuedCount)}
                </span>
              )}
            </div>

            {isRunning && (
              <button
                type="button"
                onClick={() => void handleCancelSimulation()}
                disabled={cancelling}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-red-300 dark:border-red-800 bg-white dark:bg-[#0b121b] px-4 py-2.5 text-sm font-medium text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 transition-colors whitespace-nowrap shrink-0"
              >
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                {cancelling ? t('om.stopping') : t('om.stop')}
              </button>
            )}
          </div>

          {selectedRegionHasActiveRun && (
            <p className="text-[11px] leading-relaxed text-amber-700 dark:text-amber-300">
              {collisionPolicy === 'single_winner'
                ? t('om.singleWinnerActiveNotice')
                : t('om.queuedNotice')}
            </p>
          )}

          {queueNotice && (
            <p
              role="status"
              className="rounded-lg border border-amber-300 dark:border-amber-800/70 bg-amber-50 dark:bg-amber-950/40 px-3 py-2 text-xs text-amber-900 dark:text-amber-200"
            >
              {queueNotice}
            </p>
          )}

          {!canCallApi && (
            <p className="text-xs text-amber-700 dark:text-amber-400">{t('om.configureApiNotice')}</p>
          )}
        </form>

        {/* Right: Live Progress & Shopper Event Stream */}
        <div className="lg:col-span-7 space-y-6">
          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-[#070c12] dark:text-white">
                  {t('om.liveExecution')}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400 font-mono tabular-nums">
                  {activeRun
                    ? `${activeRun.id} · ${activeRun.area_profile_name ?? t('hist.col.region')} · ${activeRun.business_profile_name ?? t('hist.col.business')} · ${activeRun.mode} · ${activeRun.average_order_lines}L (+${activeRun.outlier_exceed_percentage}%)`
                    : t('om.noActiveRun')}
                </p>
              </div>
              {activeRun && (
                <span
                  className={`text-xs font-semibold uppercase tracking-wide ${
                    activeRun.status === 'completed'
                      ? 'text-emerald-700 dark:text-emerald-400'
                      : activeRun.status === 'failed' || activeRun.status === 'cancelled'
                        ? 'text-red-700 dark:text-red-400'
                        : 'text-amber-700 dark:text-amber-400'
                  }`}
                >
                  {formatRunStatus(activeRun.status)}
                </span>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300 tabular-nums mb-1.5">
                <span>
                  {t('om.processedSummary', {
                    processed: formatNumber(processedCount),
                    total: formatNumber(activeRun?.target_orders ?? 0),
                  })}
                </span>
                <span className="font-mono font-semibold text-[#070c12] dark:text-white">
                  {formatNumber(progressPct)}%
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-[#101b27]">
                <div
                  className="h-full bg-[#070c12] dark:bg-cyan-400 transition-all duration-300"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4 border-t border-slate-100 dark:border-[#1a2b3c] pt-4 sm:grid-cols-3">
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {t('om.ordersConfirmed')}
                </div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
                  {formatNumber(activeRun?.completed_orders ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {t('om.abortedAbandoned')}
                </div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-amber-700 dark:text-amber-400">
                  {formatNumber(activeRun?.aborted_orders ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">{t('om.failed')}</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-red-700 dark:text-red-400">
                  {formatNumber(activeRun?.failed_orders ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {t('om.newCustomersFaker')}
                </div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-[#070c12] dark:text-white">
                  {formatNumber(activeRun?.new_customers_created ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {t('om.reusedCustomers')}
                </div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-[#070c12] dark:text-white">
                  {formatNumber(activeRun?.existing_customers_reused ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {t('om.timeslotAdjustments')}
                </div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-cyan-700 dark:text-cyan-300">
                  {formatNumber(activeRun?.timeslot_adjustments ?? 0)}
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-200 dark:border-[#1a2b3c] px-5 py-3.5">
              <h3 className="text-sm font-semibold text-[#070c12] dark:text-white">
                {t('om.shopperTransactionLog')}
              </h3>
              <span className="text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                {t('om.eventsCount', { count: formatNumber(activeRun?.event_log.length ?? 0) })}
              </span>
            </div>

            {!activeRun || activeRun.event_log.length === 0 ? (
              <div className="px-5 py-10 text-center text-sm text-slate-500 dark:text-slate-400">
                {t('om.emptyLog')}
              </div>
            ) : (
              <div className="max-h-96 overflow-auto">
                <table className="w-full text-start text-xs">
                  <thead className="sticky top-0 bg-slate-50 dark:bg-[#101b27] text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">{t('om.col.shopper')}</th>
                      <th className="px-4 py-2.5 font-medium">{t('om.col.action')}</th>
                      <th className="px-4 py-2.5 font-medium">{t('om.col.reason')}</th>
                      <th className="px-4 py-2.5 font-medium">{t('om.col.reservation')}</th>
                      <th className="px-4 py-2.5 font-medium">{t('om.col.detail')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                    {[...activeRun.event_log].reverse().map((entry, idx) => (
                      <tr
                        key={`${entry.timestamp}-${idx}`}
                        className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70"
                      >
                        <td className="px-4 py-2.5 font-mono tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                          #{entry.shopper_id} · {entry.customer_no}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-[#070c12] dark:text-white whitespace-nowrap">
                          {entry.action}
                        </td>
                        <td
                          className={`px-4 py-2.5 font-mono whitespace-nowrap ${
                            entry.reason === 'OK'
                              ? 'text-emerald-700 dark:text-emerald-400'
                              : entry.reason === 'ALTERNATIVE_TIMESLOTS'
                                ? 'text-amber-700 dark:text-amber-400'
                                : 'text-red-700 dark:text-red-400'
                          }`}
                        >
                          {entry.reason}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-slate-600 dark:text-slate-400 whitespace-nowrap">
                          {entry.reservation_no ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600 dark:text-slate-300">
                          {entry.detail}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
