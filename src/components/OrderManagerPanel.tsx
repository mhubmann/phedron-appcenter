import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, ChevronDown, ChevronUp, Play, Search, Square } from 'lucide-react';
import { apiClient, ApiError } from '../api/client';
import type { AreaProfile, BusinessProfile, SimulationMode, SimulationRun } from '../types/api';
import {
  getCityCount,
  getCountryDisplayName,
  getPostalPatternCount,
  groupProfilesByCountry,
} from '../utils/regions';

interface OrderManagerPanelProps {
  areaProfiles: AreaProfile[];
  businessProfiles: BusinessProfile[];
  activeRun: SimulationRun | null;
  onRunStarted: (run: SimulationRun) => void;
  onRunUpdated: (run: SimulationRun) => void;
  canCallApi: boolean;
}

const CITY_PREVIEW_LIMIT = 40;

export const OrderManagerPanel: React.FC<OrderManagerPanelProps> = ({
  areaProfiles,
  businessProfiles,
  activeRun,
  onRunStarted,
  onRunUpdated,
  canCallApi,
}) => {
  const [countryFilter, setCountryFilter] = useState<string>('ALL');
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

  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [showContractSpec, setShowContractSpec] = useState(false);
  const [showCoverageBrowser, setShowCoverageBrowser] = useState(false);
  const [coverageQuery, setCoverageQuery] = useState('');
  const [showAllCities, setShowAllCities] = useState(false);

  const countryGroups = useMemo(() => groupProfilesByCountry(areaProfiles), [areaProfiles]);

  const visibleCountryGroups = useMemo(() => {
    if (countryFilter === 'ALL') return countryGroups;
    return countryGroups.filter((group) => group.countryCode === countryFilter);
  }, [countryGroups, countryFilter]);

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

  // Sync defaults when region profiles load
  useEffect(() => {
    if (areaProfiles.length > 0 && !areaProfiles.some((p) => p.id === selectedProfileId)) {
      const first = areaProfiles[0];
      setSelectedProfileId(first.id);
      applyProfileDefaults(first);
    }
  }, [areaProfiles, selectedProfileId]);

  // Sync default business profile when loaded
  useEffect(() => {
    if (businessProfiles.length > 0 && !businessProfiles.some((b) => b.id === selectedBusinessId)) {
      setSelectedBusinessId(businessProfiles[0].id);
    }
  }, [businessProfiles, selectedBusinessId]);

  // Poll active simulation status every 1.5s while queued/running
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
          setErrorMessage('Session expired. Please sign in again.');
        }
      }
    }, 1500);

    return () => window.clearInterval(timer);
  }, [activeRun, onRunUpdated]);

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

  const selectedProfile = areaProfiles.find((p) => p.id === selectedProfileId);
  const selectedBusiness = businessProfiles.find((b) => b.id === selectedBusinessId);

  const minConcurrency = selectedProfile?.min_concurrency ?? 1;
  const maxConcurrency = selectedProfile?.max_concurrency ?? 10;
  const defaultConcurrency = selectedProfile?.default_concurrency ?? 5;
  const maxOrders = selectedProfile?.max_orders ?? null;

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
    const q = coverageQuery.trim().toLowerCase();
    if (!q) return cities;
    return cities.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.postal_code_patterns.some((pat) => pat.toLowerCase().includes(q))
    );
  }, [selectedProfile, coverageQuery]);

  const displayedAllowedCities = useMemo(() => {
    if (coverageQuery.trim() || showAllCities) return filteredAllowedCities;
    return filteredAllowedCities.slice(0, CITY_PREVIEW_LIMIT);
  }, [filteredAllowedCities, coverageQuery, showAllCities]);

  const handleStartSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    if (maxOrders === 0) {
      setErrorMessage(
        `${selectedProfile?.name ?? 'Selected region'} sets max_orders=0 (orders disabled).`
      );
      return;
    }
    if (!Number.isFinite(targetOrders) || targetOrders < 1) {
      setErrorMessage('Number of Orders must be at least 1.');
      return;
    }
    if (maxOrders !== null && targetOrders > maxOrders) {
      setErrorMessage(
        `Number of Orders (${targetOrders}) exceeds the ${selectedProfile?.name ?? 'region'} limit of ${maxOrders}.`
      );
      return;
    }

    setSubmitting(true);

    try {
      const run = await apiClient.startSimulation({
        area_profile_id: selectedProfileId,
        business_profile_id: selectedBusiness?.id,
        target_orders: Math.floor(targetOrders),
        existing_customer_ratio: Math.min(1, Math.max(0, existingCustomerPct / 100)),
        concurrency: Math.min(maxConcurrency, Math.max(minConcurrency, concurrency)),
        mode,
      });
      onRunStarted(run);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to start simulation.');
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
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to cancel simulation.');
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

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-3 border-b border-slate-200 pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">
            Order Manager · Virtual Shopper State Machine
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            Shopper Simulation Control Panel
          </h1>
        </div>
        <button
          type="button"
          onClick={() => setShowContractSpec((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
        >
          {showContractSpec ? 'Hide OMS Sequence' : 'Inspect OMS Sequence'}
          {showContractSpec ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>
      </div>

      {showContractSpec && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-700 space-y-2">
          <div className="font-semibold text-slate-900">
            HOST REST Client API v9 Execution Contract
          </div>
          <ol className="list-decimal pl-5 space-y-1 leading-relaxed">
            <li>
              <strong>Initial Discovery:</strong> <code className="font-mono bg-slate-100 px-1 rounded">POST /customer-order-planning/CustomerOrderPlanning</code> with 1st line, no <code className="font-mono bg-slate-100 px-1 rounded">selectedTimeSlot</code>, no <code className="font-mono bg-slate-100 px-1 rounded">reservationNo</code>, and <code className="font-mono bg-slate-100 px-1 rounded">customerOrderNo</code> omitted.
            </li>
            <li>
              <strong>Earliest Eligible Slot:</strong> Inspect <code className="font-mono bg-slate-100 px-1 rounded">ALTERNATIVE_TIMESLOTS</code> where <code className="font-mono bg-slate-100 px-1 rounded">available === true</code>; pick earliest <code className="font-mono bg-slate-100 px-1 rounded">timeSlotFrom</code> or abandon if none.
            </li>
            <li>
              <strong>Reservation Lock &amp; Ongoing Basket:</strong> Second call passes <code className="font-mono bg-slate-100 px-1 rounded">selectedTimeSlot</code>; upon <code className="font-mono bg-slate-100 px-1 rounded">OK</code>, include returned <code className="font-mono bg-slate-100 px-1 rounded">reservationNo</code> on every subsequent planning call.
            </li>
            <li>
              <strong>Conflict Reaction:</strong> If <code className="font-mono bg-slate-100 px-1 rounded">ALTERNATIVE_TIMESLOTS</code> occurs mid-basket, randomly undo last line (only if <code className="font-mono bg-slate-100 px-1 rounded">lines &gt; 1</code>), switch to an eligible alternative timeslot, or execute <code className="font-mono bg-slate-100 px-1 rounded">ReservationAbort</code>.
            </li>
            <li>
              <strong>Checkout:</strong> Finalize basket via <code className="font-mono bg-slate-100 px-1 rounded">POST /customer-order-planning/CustomerOrderPlanningConfirm</code>.
            </li>
          </ol>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <AlertCircle className="h-4 w-4 text-red-600 mt-0.5 shrink-0" aria-hidden="true" />
          <div>{errorMessage}</div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12 items-start">
        {/* Left: Simulation Parameter Form */}
        <form
          onSubmit={(e) => void handleStartSimulation(e)}
          className="lg:col-span-5 rounded-xl border border-slate-200 bg-white p-6 space-y-5"
        >
          <div>
            <h2 className="text-base font-semibold text-slate-900">Run Parameters</h2>
            <p className="mt-1 text-xs text-slate-500">
              Combine per-country JSON Region Profiles and Business Profiles to bound customer municipalities, shopper concurrency, order caps, and basket size.
            </p>
          </div>

          <div className="space-y-2.5">
            {countryGroups.length > 1 && (
              <div className="space-y-1.5">
                <span className="block text-xs font-medium text-slate-700">Country</span>
                <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
                  <button
                    type="button"
                    onClick={() => handleCountryFilterChange('ALL')}
                    disabled={isRunning}
                    className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                      countryFilter === 'ALL'
                        ? 'bg-white text-slate-900 shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    All ({areaProfiles.length})
                  </button>
                  {countryGroups.map((group) => (
                    <button
                      key={group.countryCode}
                      type="button"
                      onClick={() => handleCountryFilterChange(group.countryCode)}
                      disabled={isRunning}
                      className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                        countryFilter === group.countryCode
                          ? 'bg-white text-slate-900 shadow-xs'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      {group.countryCode} · {group.countryName}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              <label htmlFor="region-profile-select" className="block text-xs font-medium text-slate-700">
                Region Profile
              </label>
              <select
                id="region-profile-select"
                value={selectedProfileId}
                onChange={(e) => handleProfileChange(Number(e.target.value))}
                disabled={areaProfiles.length === 0 || isRunning}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none disabled:bg-slate-100"
              >
                {areaProfiles.length === 0 ? (
                  <option value={1}>Connect backend to load region profiles</option>
                ) : (
                  visibleCountryGroups.map((group) => (
                    <optgroup
                      key={group.countryCode}
                      label={`${group.countryName} (${group.countryCode})`}
                    >
                      {group.profiles.map((profile) => (
                        <option key={profile.id} value={profile.id}>
                          {profile.name} ({profile.locale} · {getCityCount(profile)}{' '}
                          {getCityCount(profile) === 1 ? 'city' : 'cities'})
                        </option>
                      ))}
                    </optgroup>
                  ))
                )}
              </select>

              {selectedProfile && (
                <div className="space-y-2 pt-0.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                    <span className="tabular-nums">
                      {getCountryDisplayName(selectedProfile.country_code)} · Core:{' '}
                      <strong className="font-medium text-slate-800">{selectedProfile.default_city}</strong> ·{' '}
                      {getCityCount(selectedProfile)}{' '}
                      {getCityCount(selectedProfile) === 1 ? 'city' : 'cities'} ·{' '}
                      {getPostalPatternCount(selectedProfile)} postal patterns
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowCoverageBrowser((prev) => !prev)}
                      className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-800 whitespace-nowrap shrink-0"
                    >
                      {showCoverageBrowser ? 'Hide coverage' : 'Browse cities'}
                      {showCoverageBrowser ? (
                        <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                    </button>
                  </div>

                  {showCoverageBrowser && (
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2.5">
                      <div className="relative">
                        <Search
                          className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400"
                          aria-hidden="true"
                        />
                        <input
                          type="search"
                          value={coverageQuery}
                          onChange={(e) => setCoverageQuery(e.target.value)}
                          placeholder={`Filter ${getCityCount(selectedProfile)} cities or postal patterns...`}
                          className="w-full rounded-md border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
                        />
                      </div>

                      {displayedAllowedCities.length === 0 ? (
                        <p className="py-2 text-center text-xs text-slate-500">
                          No municipality or postal pattern matched &ldquo;{coverageQuery}&rdquo;.
                        </p>
                      ) : (
                        <div className="max-h-52 overflow-y-auto divide-y divide-slate-200/70 rounded-md border border-slate-200 bg-white">
                          {displayedAllowedCities.map((city) => (
                            <div
                              key={city.name}
                              className="px-3 py-1.5 text-xs flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3"
                            >
                              <span className="font-medium text-slate-900 shrink-0">{city.name}</span>
                              <span className="font-mono text-[11px] text-slate-500 sm:text-right break-words">
                                {city.postal_code_patterns.join(', ')}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {!coverageQuery.trim() && filteredAllowedCities.length > CITY_PREVIEW_LIMIT && (
                        <div className="flex items-center justify-between text-[11px] text-slate-500 tabular-nums">
                          <span>
                            Showing {displayedAllowedCities.length} of {filteredAllowedCities.length} municipalities
                          </span>
                          <button
                            type="button"
                            onClick={() => setShowAllCities((prev) => !prev)}
                            className="font-medium text-blue-600 hover:text-blue-800"
                          >
                            {showAllCities ? 'Show fewer' : `Show all ${filteredAllowedCities.length}`}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="business-profile-select" className="block text-xs font-medium text-slate-700">
              Business Profile
            </label>
            <select
              id="business-profile-select"
              value={selectedBusinessId}
              onChange={(e) => setSelectedBusinessId(Number(e.target.value))}
              disabled={businessProfiles.length === 0 || isRunning}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none disabled:bg-slate-100"
            >
              {businessProfiles.length === 0 ? (
                <option value={1}>Connect backend to load business profiles</option>
              ) : (
                businessProfiles.map((bp) => (
                  <option key={bp.id} value={bp.id}>
                    {bp.name} (avg {bp.average_order_lines} lines · +{bp.outlier_exceed_percentage}% outlier)
                  </option>
                ))
              )}
            </select>
            {selectedBusiness && (
              <div className="border-t border-slate-100 pt-2 text-xs text-slate-600 space-y-1">
                <div>
                  <span className="font-medium text-slate-700">Categories:</span>{' '}
                  {selectedBusiness.article_categories.join(', ')}
                </div>
                <div className="font-mono text-[11px] tabular-nums text-slate-500">
                  Avg lines: {selectedBusiness.average_order_lines} · Outlier exceed: +{selectedBusiness.outlier_exceed_percentage}% (up to {selectedBusiness.max_outlier_order_lines} natural lines)
                </div>
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="target-orders-input" className="font-medium text-slate-700">
                Number of Orders
              </label>
              <span className="font-mono text-[11px] tabular-nums text-slate-500">
                {maxOrders === null
                  ? 'Min 1 · No cap'
                  : maxOrders === 0
                    ? 'Max 0 (orders disabled)'
                    : `Min 1 · Max ${maxOrders}`}
              </span>
            </div>
            <input
              id="target-orders-input"
              type="number"
              min={maxOrders === 0 ? 0 : 1}
              max={maxOrders ?? undefined}
              value={targetOrders}
              onChange={(e) => setTargetOrders(Number(e.target.value))}
              disabled={isRunning || maxOrders === 0}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-mono tabular-nums text-slate-900 focus:border-blue-600 focus:outline-none disabled:bg-slate-100"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="concurrency-range" className="font-medium text-slate-700">
                Concurrent Shoppers
              </label>
              <span className="font-mono font-semibold tabular-nums text-slate-900">
                {concurrency} {concurrency === 1 ? 'shopper' : 'shoppers'}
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
              disabled={isRunning}
              className="w-full accent-blue-600"
            />
            <div className="flex items-center justify-between text-[11px] font-mono tabular-nums text-slate-400">
              <span>{minConcurrency}</span>
              <span>Default: {defaultConcurrency}</span>
              <span>{maxConcurrency}</span>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="existing-customer-range" className="font-medium text-slate-700">
                Existing Customer Usage Rate
              </label>
              <span className="font-mono font-semibold tabular-nums text-slate-900">
                {existingCustomerPct}% reused / {100 - existingCustomerPct}% Faker new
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
              disabled={isRunning}
              className="w-full accent-blue-600"
            />
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-slate-700">Delivery Mode</span>
            <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1">
              <button
                type="button"
                onClick={() => setMode('fast')}
                disabled={isRunning}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'fast'
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                Fast (0s)
              </button>
              <button
                type="button"
                onClick={() => setMode('normal')}
                disabled={isRunning}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'normal'
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                Normal (2–12s)
              </button>
              <button
                type="button"
                onClick={() => setMode('slow')}
                disabled={isRunning}
                className={`rounded-md px-2.5 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                  mode === 'slow'
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                Slow (12–30s)
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3 pt-2">
            <button
              type="submit"
              disabled={!canCallApi || submitting || isRunning || areaProfiles.length === 0 || maxOrders === 0}
              className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-700 transition-colors disabled:cursor-not-allowed disabled:bg-slate-300 whitespace-nowrap"
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              {submitting ? 'Starting...' : isRunning ? 'Simulation Running' : 'Start Simulation'}
            </button>

            {isRunning && (
              <button
                type="button"
                onClick={() => void handleCancelSimulation()}
                disabled={cancelling}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-red-300 bg-white px-4 py-2.5 text-sm font-medium text-red-700 hover:bg-red-50 transition-colors whitespace-nowrap shrink-0"
              >
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                {cancelling ? 'Stopping...' : 'Stop'}
              </button>
            )}
          </div>

          {!canCallApi && (
            <p className="text-xs text-amber-700">
              Configure <code className="font-mono">API_BASE_URL</code> and sign in with Keycloak to trigger live simulations.
            </p>
          )}
        </form>

        {/* Right: Live Progress & Shopper Event Stream */}
        <div className="lg:col-span-7 space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-slate-900">Live Simulation Execution</h2>
                <p className="text-xs text-slate-500 font-mono tabular-nums">
                  {activeRun
                    ? `${activeRun.id} · ${activeRun.area_profile_name ?? 'Region'} · ${activeRun.business_profile_name ?? 'Food'} · ${activeRun.mode} · ${activeRun.average_order_lines} avg lines (+${activeRun.outlier_exceed_percentage}%)`
                    : 'No active simulation run selected'}
                </p>
              </div>
              {activeRun && (
                <span
                  className={`text-xs font-semibold uppercase tracking-wide ${
                    activeRun.status === 'completed'
                      ? 'text-emerald-700'
                      : activeRun.status === 'failed' || activeRun.status === 'cancelled'
                        ? 'text-red-700'
                        : 'text-amber-700'
                  }`}
                >
                  {activeRun.status}
                </span>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between text-xs text-slate-600 tabular-nums mb-1.5">
                <span>
                  Processed {processedCount} of {activeRun?.target_orders ?? 0} virtual shoppers
                </span>
                <span className="font-mono font-semibold text-slate-900">{progressPct}%</span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full bg-blue-600 transition-all duration-300"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4 border-t border-slate-100 pt-4 sm:grid-cols-3">
              <div>
                <div className="text-xs text-slate-500">Orders Confirmed</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-emerald-700">
                  {activeRun?.completed_orders ?? 0}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Aborted / Abandoned</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-amber-700">
                  {activeRun?.aborted_orders ?? 0}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Failed</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-red-700">
                  {activeRun?.failed_orders ?? 0}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">New Customers (Faker)</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-slate-900">
                  {activeRun?.new_customers_created ?? 0}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Reused Customers</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-slate-900">
                  {activeRun?.existing_customers_reused ?? 0}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Timeslot Adjustments</div>
                <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-blue-700">
                  {activeRun?.timeslot_adjustments ?? 0}
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <h3 className="text-sm font-semibold text-slate-900">Shopper Transaction Log</h3>
              <span className="text-xs text-slate-500 tabular-nums">
                {activeRun?.event_log.length ?? 0} events
              </span>
            </div>

            {!activeRun || activeRun.event_log.length === 0 ? (
              <div className="px-5 py-10 text-center text-sm text-slate-500">
                Start a simulation run to observe real-time <code className="font-mono text-xs">CustomerOrderPlanning</code>, timeslot negotiation, and confirmation events.
              </div>
            ) : (
              <div className="max-h-96 overflow-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Shopper</th>
                      <th className="px-4 py-2.5 font-medium">Action</th>
                      <th className="px-4 py-2.5 font-medium">Reason</th>
                      <th className="px-4 py-2.5 font-medium">Reservation</th>
                      <th className="px-4 py-2.5 font-medium">Detail</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {[...activeRun.event_log].reverse().map((entry, idx) => (
                      <tr key={`${entry.timestamp}-${idx}`} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono tabular-nums text-slate-700 whitespace-nowrap">
                          #{entry.shopper_id} · {entry.customer_no}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-slate-900 whitespace-nowrap">
                          {entry.action}
                        </td>
                        <td
                          className={`px-4 py-2.5 font-mono whitespace-nowrap ${
                            entry.reason === 'OK'
                              ? 'text-emerald-700'
                              : entry.reason === 'ALTERNATIVE_TIMESLOTS'
                                ? 'text-amber-700'
                                : 'text-red-700'
                          }`}
                        >
                          {entry.reason}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-slate-600 whitespace-nowrap">
                          {entry.reservation_no ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">{entry.detail}</td>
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
