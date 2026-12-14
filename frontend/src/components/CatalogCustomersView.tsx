import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, Search } from 'lucide-react';
import { usePreferences } from '../contexts/PreferencesContext';
import { matchesSearchQuery } from '../i18n/search';
import type { AreaProfile, Article, BusinessProfile, Customer, TemperatureClass } from '../types/api';
import {
  formatProfileTypeHeadline,
  formatTemperatureMixText,
  getCityCount,
  getCountryDisplayName,
  getPostalPatternCount,
  getTemperatureClassLabel,
  getTemperatureClassOptions,
  getTemperatureSegmentClass,
  groupBusinessProfilesByDivision,
  groupProfilesByCountry,
} from '../utils/regions';

interface CatalogCustomersViewProps {
  articles: Article[];
  customers: Customer[];
  areaProfiles: AreaProfile[];
  businessProfiles: BusinessProfile[];
  onRefresh: () => void;
  loading: boolean;
}

const INSPECTOR_CITY_PREVIEW_LIMIT = 45;

export const CatalogCustomersView: React.FC<CatalogCustomersViewProps> = ({
  articles,
  customers,
  areaProfiles,
  businessProfiles,
  onRefresh,
  loading,
}) => {
  const { locale, t, formatNumber } = usePreferences();

  const [tab, setTab] = useState<'articles' | 'customers' | 'profiles'>('articles');
  const [search, setSearch] = useState('');
  const [profileFilter, setProfileFilter] = useState<number | 'all'>('all');
  const [temperatureFilter, setTemperatureFilter] = useState<TemperatureClass | 'ALL'>('ALL');
  const [countryFilter, setCountryFilter] = useState<string>('ALL');
  const [divisionFilter, setDivisionFilter] = useState<string>('ALL');
  const [inspectedProfileId, setInspectedProfileId] = useState<number | null>(null);
  const [cityInspectorQuery, setCityInspectorQuery] = useState('');
  const [showAllInspectedCities, setShowAllInspectedCities] = useState(false);

  const profileMap = useMemo(
    () => new Map(areaProfiles.map((p) => [p.id, p.name])),
    [areaProfiles]
  );

  const countryGroups = useMemo(
    () => groupProfilesByCountry(areaProfiles, locale),
    [areaProfiles, locale]
  );
  const divisionGroups = useMemo(
    () => groupBusinessProfilesByDivision(businessProfiles, locale),
    [businessProfiles, locale]
  );
  const temperatureOptions = useMemo(() => getTemperatureClassOptions(locale), [locale]);

  const filteredArticles = useMemo(() => {
    return articles.filter((a) => {
      if (temperatureFilter !== 'ALL' && a.temperature_class !== temperatureFilter) {
        return false;
      }
      if (!search.trim()) return true;
      return (
        matchesSearchQuery(a.sku, search, locale) ||
        matchesSearchQuery(a.name, search, locale) ||
        matchesSearchQuery(a.category, search, locale) ||
        matchesSearchQuery(getTemperatureClassLabel(a.temperature_class, locale), search, locale) ||
        matchesSearchQuery(a.temperature_class, search, locale)
      );
    });
  }, [articles, search, temperatureFilter, locale]);

  const filteredCustomers = useMemo(() => {
    return customers.filter((c) => {
      if (profileFilter !== 'all' && c.areaProfileId !== profileFilter) return false;
      if (!search.trim()) return true;
      const primary = c.customerAddresses[0];
      const fullName = primary ? `${primary.firstName} ${primary.lastName ?? ''}`.trim() : '';
      return (
        matchesSearchQuery(c.customerNo, search, locale) ||
        matchesSearchQuery(c.customerType, search, locale) ||
        matchesSearchQuery(c.customerClassification, search, locale) ||
        matchesSearchQuery(fullName, search, locale) ||
        matchesSearchQuery(primary?.placeName, search, locale) ||
        matchesSearchQuery(primary?.postalCode, search, locale) ||
        matchesSearchQuery(primary?.country, search, locale) ||
        matchesSearchQuery(c.email, search, locale)
      );
    });
  }, [customers, profileFilter, search, locale]);

  const filteredProfiles = useMemo(() => {
    return areaProfiles
      .filter((rp) => {
        if (countryFilter !== 'ALL' && rp.country_code.toUpperCase() !== countryFilter) {
          return false;
        }
        if (!search.trim()) return true;
        return (
          matchesSearchQuery(rp.name, search, locale) ||
          matchesSearchQuery(rp.code, search, locale) ||
          matchesSearchQuery(rp.country_code, search, locale) ||
          matchesSearchQuery(getCountryDisplayName(rp.country_code, locale), search, locale) ||
          matchesSearchQuery(rp.locale, search, locale) ||
          rp.allowed_cities.some(
            (city) =>
              matchesSearchQuery(city.name, search, locale) ||
              city.postal_code_patterns.some((pat) => matchesSearchQuery(pat, search, locale))
          )
        );
      })
      .sort((a, b) => {
        const cmpCountry = getCountryDisplayName(a.country_code, locale).localeCompare(
          getCountryDisplayName(b.country_code, locale),
          locale
        );
        return cmpCountry !== 0 ? cmpCountry : a.name.localeCompare(b.name, locale);
      });
  }, [areaProfiles, countryFilter, search, locale]);

  const filteredBusinessProfiles = useMemo(() => {
    return businessProfiles.filter((bp) => {
      const divName =
        bp.profile_type?.isic_division_name &&
        bp.profile_type.isic_division_name !== 'ISIC_DIVISION_NAME_UNSPECIFIED'
          ? bp.profile_type.isic_division_name
          : 'ISIC_DIVISION_NAME_UNSPECIFIED';
      if (divisionFilter !== 'ALL' && divName !== divisionFilter) {
        return false;
      }
      if (!search.trim()) return true;
      return (
        matchesSearchQuery(bp.name, search, locale) ||
        matchesSearchQuery(bp.code, search, locale) ||
        matchesSearchQuery(bp.description, search, locale) ||
        bp.article_categories.some((cat) => matchesSearchQuery(cat, search, locale)) ||
        matchesSearchQuery(bp.profile_type?.isic_division_name, search, locale) ||
        matchesSearchQuery(String(bp.profile_type?.isic_division_code ?? ''), search, locale) ||
        matchesSearchQuery(String(bp.profile_type?.isic_subdivision_code ?? ''), search, locale) ||
        matchesSearchQuery(bp.profile_type?.isic_subdivision_name, search, locale) ||
        matchesSearchQuery(bp.profile_type?.channel_type, search, locale)
      );
    });
  }, [businessProfiles, divisionFilter, search, locale]);

  const inspectedProfile = useMemo(
    () => areaProfiles.find((rp) => rp.id === inspectedProfileId) ?? null,
    [areaProfiles, inspectedProfileId]
  );

  const inspectedMatchingCities = useMemo(() => {
    if (!inspectedProfile) return [];
    const cities =
      inspectedProfile.allowed_cities.length > 0
        ? inspectedProfile.allowed_cities
        : [
            {
              name: inspectedProfile.default_city,
              postal_code_patterns: inspectedProfile.postal_code_patterns,
            },
          ];
    const effectiveQuery = (cityInspectorQuery || search).trim();
    if (!effectiveQuery) return cities;
    const regionMatchesDirectly =
      matchesSearchQuery(inspectedProfile.name, effectiveQuery, locale) ||
      matchesSearchQuery(inspectedProfile.code, effectiveQuery, locale) ||
      matchesSearchQuery(
        getCountryDisplayName(inspectedProfile.country_code, locale),
        effectiveQuery,
        locale
      );
    if (regionMatchesDirectly && !cityInspectorQuery.trim()) {
      return cities;
    }
    return cities.filter(
      (c) =>
        matchesSearchQuery(c.name, effectiveQuery, locale) ||
        c.postal_code_patterns.some((pat) => matchesSearchQuery(pat, effectiveQuery, locale))
    );
  }, [inspectedProfile, cityInspectorQuery, search, locale]);

  const displayedInspectedCities = useMemo(() => {
    const hasFilter = Boolean((cityInspectorQuery || search).trim());
    if (hasFilter || showAllInspectedCities) return inspectedMatchingCities;
    return inspectedMatchingCities.slice(0, INSPECTOR_CITY_PREVIEW_LIMIT);
  }, [inspectedMatchingCities, cityInspectorQuery, search, showAllInspectedCities]);

  const toggleInspectProfile = (id: number) => {
    setCityInspectorQuery('');
    setShowAllInspectedCities(false);
    setInspectedProfileId((prev) => (prev === id ? null : id));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 dark:border-[#1a2b3c] pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-cyan-700 dark:text-cyan-300">
            {t('cat.kicker')}
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#070c12] dark:text-white">
            {t('cat.title')}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
            <button
              type="button"
              onClick={() => {
                setTab('articles');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'articles'
                  ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                  : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('cat.tab.articles', { count: formatNumber(articles.length) })}
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('customers');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'customers'
                  ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                  : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('cat.tab.customers', { count: formatNumber(customers.length) })}
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('profiles');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'profiles'
                  ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                  : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('cat.tab.profiles', {
                count: formatNumber(areaProfiles.length + businessProfiles.length),
              })}
            </button>
          </div>

          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0"
          >
            {loading ? t('cat.refreshing') : t('cat.refresh')}
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="relative w-full lg:max-w-md">
          <Search
            className="pointer-events-none absolute start-3 top-2.5 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={
              tab === 'articles'
                ? t('cat.searchArticlesPlaceholder')
                : tab === 'customers'
                  ? t('cat.searchCustomersPlaceholder')
                  : t('cat.searchProfilesPlaceholder')
            }
            className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] py-2 ps-9 pe-3 text-sm text-[#070c12] dark:text-white placeholder:text-slate-400 focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
          />
        </div>

        {tab === 'articles' && (
          <select
            aria-label={t('cat.allTemperatureZones')}
            value={temperatureFilter}
            onChange={(e) => setTemperatureFilter(e.target.value as TemperatureClass | 'ALL')}
            className="rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-sm text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
          >
            <option value="ALL">{t('cat.allTemperatureZones')}</option>
            {temperatureOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        )}

        {tab === 'customers' && (
          <select
            aria-label={t('cat.allRegionProfiles')}
            value={profileFilter}
            onChange={(e) =>
              setProfileFilter(e.target.value === 'all' ? 'all' : Number(e.target.value))
            }
            className="rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-sm text-[#070c12] dark:text-white focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
          >
            <option value="all">{t('cat.allRegionProfiles')}</option>
            {countryGroups.map((group) => (
              <optgroup key={group.countryCode} label={`${group.countryName} (${group.countryCode})`}>
                {group.profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.country_code})
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        )}

        {tab === 'profiles' && countryGroups.length > 1 && (
          <div className="flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
            <button
              type="button"
              onClick={() => setCountryFilter('ALL')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                countryFilter === 'ALL'
                  ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                  : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('cat.allCountries', { count: formatNumber(areaProfiles.length) })}
            </button>
            {countryGroups.map((group) => (
              <button
                key={group.countryCode}
                type="button"
                onClick={() => setCountryFilter(group.countryCode)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                  countryFilter === group.countryCode
                    ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                    : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                }`}
              >
                {group.countryCode} · {group.countryName} ({formatNumber(group.profiles.length)})
              </button>
            ))}
          </div>
        )}
      </div>

      {tab === 'profiles' ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
            <div className="border-b border-slate-200 dark:border-[#1a2b3c] px-5 py-3.5 flex items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-[#070c12] dark:text-white">
                  {t('cat.regionProfilesTitle')}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {t('cat.regionProfilesSubtitle')}
                </p>
              </div>
              <span className="font-mono text-xs tabular-nums text-slate-500 dark:text-slate-400 whitespace-nowrap">
                {t('cat.activeOf', {
                  shown: formatNumber(filteredProfiles.length),
                  total: formatNumber(areaProfiles.length),
                })}
              </span>
            </div>

            {filteredProfiles.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-slate-500 dark:text-slate-400">
                {t('cat.noRegionsMatched')}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start text-sm">
                  <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                    <tr>
                      <th className="px-4 py-3 font-medium">{t('cat.col.region')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.countryLocale')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.coreCity')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.municipalitiesPostcodes')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.mode')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.shoppers')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.reused')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.maxOrders')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.coverage')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                    {filteredProfiles.map((rp) => {
                      const cityCount = getCityCount(rp);
                      const patternCount = getPostalPatternCount(rp);
                      const isExpanded = inspectedProfileId === rp.id;
                      return (
                        <React.Fragment key={rp.id}>
                          <tr className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                            <td className="px-4 py-2.5 font-medium text-[#070c12] dark:text-white whitespace-nowrap">
                              {rp.name}{' '}
                              <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                                ({rp.code})
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {getCountryDisplayName(rp.country_code, locale)}{' '}
                              <span className="font-mono text-slate-500 dark:text-slate-400">
                                ({rp.country_code} · {rp.locale})
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {rp.default_city}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                              {formatNumber(cityCount)}{' '}
                              {cityCount === 1 ? t('om.citySingular') : t('om.cityPlural')} ·{' '}
                              {t('om.postalPatternsCount', { count: formatNumber(patternCount) })}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs uppercase text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {rp.default_mode}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {formatNumber(rp.min_concurrency)}–{formatNumber(rp.max_concurrency)} (
                              {formatNumber(rp.default_concurrency)})
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {formatNumber(Math.round(rp.existing_customer_ratio * 100))}%
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums text-[#070c12] dark:text-white whitespace-nowrap">
                              {rp.max_orders === null
                                ? t('cat.unlimited')
                                : rp.max_orders === 0
                                  ? t('cat.disabledZero')
                                  : formatNumber(rp.max_orders)}
                            </td>
                            <td className="px-4 py-2.5 text-end whitespace-nowrap">
                              <button
                                type="button"
                                onClick={() => toggleInspectProfile(rp.id)}
                                className="inline-flex items-center gap-1 text-xs font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200 whitespace-nowrap"
                              >
                                {isExpanded
                                  ? t('cat.hide')
                                  : t('cat.inspectCount', { count: formatNumber(cityCount) })}
                                {isExpanded ? (
                                  <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                                )}
                              </button>
                            </td>
                          </tr>

                          {isExpanded && (
                            <tr className="bg-slate-50/70 dark:bg-[#060a0f]/80">
                              <td colSpan={9} className="px-5 py-4 space-y-3">
                                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                                  <div className="text-xs text-slate-700 dark:text-slate-300">
                                    {t('cat.inspectorTitle', { name: rp.name })}{' '}
                                    (<code className="font-mono text-cyan-700 dark:text-cyan-300">regions/{rp.country_code.toLowerCase()}.json</code>)
                                  </div>
                                  <div className="relative w-full sm:w-72">
                                    <Search
                                      className="pointer-events-none absolute start-2.5 top-2 h-3.5 w-3.5 text-slate-400"
                                      aria-hidden="true"
                                    />
                                    <input
                                      type="search"
                                      value={cityInspectorQuery}
                                      onChange={(e) => setCityInspectorQuery(e.target.value)}
                                      placeholder={t('cat.filterCityPrefix')}
                                      className="w-full rounded-md border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] py-1.5 ps-8 pe-3 text-xs text-[#070c12] dark:text-white placeholder:text-slate-400 focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
                                    />
                                  </div>
                                </div>

                                {displayedInspectedCities.length === 0 ? (
                                  <p className="text-xs text-slate-500 dark:text-slate-400">
                                    {t('cat.noCitiesMatched')}
                                  </p>
                                ) : (
                                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                                    {displayedInspectedCities.map((city) => (
                                      <div
                                        key={city.name}
                                        className="rounded-lg border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs space-y-1"
                                      >
                                        <div className="font-medium text-[#070c12] dark:text-white">
                                          {city.name}
                                        </div>
                                        <div className="font-mono text-[11px] text-slate-600 dark:text-slate-400 break-words">
                                          {city.postal_code_patterns.join(', ')}
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                )}

                                {!(cityInspectorQuery || search).trim() &&
                                  inspectedMatchingCities.length > INSPECTOR_CITY_PREVIEW_LIMIT && (
                                    <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 tabular-nums pt-1">
                                      <span>
                                        {t('cat.showingAllowedMunicipalities', {
                                          shown: formatNumber(displayedInspectedCities.length),
                                          total: formatNumber(inspectedMatchingCities.length),
                                        })}
                                      </span>
                                      <button
                                        type="button"
                                        onClick={() => setShowAllInspectedCities((prev) => !prev)}
                                        className="font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200"
                                      >
                                        {showAllInspectedCities
                                          ? t('cat.collapseList')
                                          : t('cat.showAllMunicipalities', {
                                              count: formatNumber(inspectedMatchingCities.length),
                                            })}
                                      </button>
                                    </div>
                                  )}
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

          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
            <div className="border-b border-slate-200 dark:border-[#1a2b3c] px-5 py-3.5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-sm font-semibold text-[#070c12] dark:text-white">
                  {t('cat.businessProfilesTitle')}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {t('cat.businessProfilesSubtitle')}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {divisionGroups.length > 1 && (
                  <div className="flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
                    <button
                      type="button"
                      onClick={() => setDivisionFilter('ALL')}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                        divisionFilter === 'ALL'
                          ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                          : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                      }`}
                    >
                      {t('cat.allDivisions', { count: formatNumber(businessProfiles.length) })}
                    </button>
                    {divisionGroups.map((group) => (
                      <button
                        key={group.divisionKey}
                        type="button"
                        onClick={() => setDivisionFilter(group.divisionKey)}
                        className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                          divisionFilter === group.divisionKey
                            ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/25'
                            : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                        }`}
                      >
                        {group.shortLabel} ({formatNumber(group.profiles.length)})
                      </button>
                    ))}
                  </div>
                )}
                <span className="font-mono text-xs tabular-nums text-slate-500 dark:text-slate-400 whitespace-nowrap">
                  {t('cat.activeOf', {
                    shown: formatNumber(filteredBusinessProfiles.length),
                    total: formatNumber(businessProfiles.length),
                  })}
                </span>
              </div>
            </div>
            {filteredBusinessProfiles.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-slate-500 dark:text-slate-400">
                {t('cat.noBusinessMatched')}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start text-sm">
                  <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                    <tr>
                      <th className="px-4 py-3 font-medium">{t('cat.col.businessProfile')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.isicChannel')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.categories')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.temperatureMix')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.avgLines')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.outlierPct')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.maxOutlier')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                    {filteredBusinessProfiles.map((bp) => (
                      <tr key={bp.id} className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                        <td className="px-4 py-2.5 text-[#070c12] dark:text-white">
                          <div className="font-medium">
                            {bp.name}{' '}
                            <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                              ({bp.code})
                            </span>
                          </div>
                          {bp.description && (
                            <div className="text-xs text-slate-500 dark:text-slate-400">
                              {bp.description}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300 min-w-52">
                          <div className="font-mono text-[11px] font-medium tabular-nums text-[#070c12] dark:text-white">
                            {formatProfileTypeHeadline(bp.profile_type, locale)}
                          </div>
                          {bp.profile_type?.isic_subdivision_name && (
                            <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                              {bp.profile_type.isic_subdivision_name}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300">
                          {bp.article_categories.join(', ')}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300 min-w-52">
                          {bp.temperature_contribution && bp.temperature_contribution.length > 0 && (
                            <div className="mb-1 flex h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-[#101b27]">
                              {bp.temperature_contribution.map((item) => (
                                <div
                                  key={item.temperature_class}
                                  title={`${getTemperatureClassLabel(item.temperature_class, locale)}: ${item.contribution_factor}%`}
                                  className={getTemperatureSegmentClass(item.temperature_class)}
                                  style={{ width: `${item.contribution_factor}%` }}
                                />
                              ))}
                            </div>
                          )}
                          <div className="font-mono text-[11px] tabular-nums text-slate-600 dark:text-slate-400">
                            {formatTemperatureMixText(bp.temperature_contribution, locale)}
                          </div>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums text-[#070c12] dark:text-white">
                          {formatNumber(bp.average_order_lines)}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums text-slate-700 dark:text-slate-300">
                          +{formatNumber(bp.outlier_exceed_percentage)}%
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums font-semibold text-cyan-700 dark:text-cyan-300">
                          {formatNumber(bp.max_outlier_order_lines)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] overflow-hidden">
          {tab === 'articles' ? (
            filteredArticles.length === 0 ? (
              <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
                {t('cat.noArticles')}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start text-sm">
                  <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                    <tr>
                      <th className="px-4 py-3 font-medium">{t('cat.col.sku')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.articleDesc')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.category')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.tempZone')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.packUnit')}</th>
                      <th className="px-4 py-3 font-medium">{t('cat.col.uom')}</th>
                      <th className="px-4 py-3 font-medium text-end">{t('cat.col.price')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                    {filteredArticles.map((art) => (
                      <tr key={art.id} className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                        <td className="px-4 py-2.5 font-mono text-xs text-[#070c12] dark:text-white whitespace-nowrap">
                          {art.sku}
                        </td>
                        <td className="px-4 py-2.5 text-slate-800 dark:text-slate-200">{art.name}</td>
                        <td className="px-4 py-2.5 text-slate-600 dark:text-slate-400">
                          {art.category}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-slate-700 dark:text-slate-300 whitespace-nowrap">
                          {getTemperatureClassLabel(art.temperature_class, locale)}{' '}
                          <span className="font-mono text-[11px] text-slate-400 dark:text-slate-500">
                            ({art.temperature_class})
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600 dark:text-slate-400">
                          {art.pack_unit_no}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600 dark:text-slate-400">
                          {art.uom}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-end tabular-nums text-[#070c12] dark:text-white">
                          {formatNumber(art.price, {
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                          })}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          ) : filteredCustomers.length === 0 ? (
            <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
              {t('cat.noCustomers')}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-start text-sm">
                <thead className="bg-slate-50 dark:bg-[#101b27] text-xs text-slate-500 dark:text-slate-300 border-b border-slate-200 dark:border-[#1a2b3c]">
                  <tr>
                    <th className="px-4 py-3 font-medium">{t('cat.col.customerNo')}</th>
                    <th className="px-4 py-3 font-medium">{t('cat.col.typeClass')}</th>
                    <th className="px-4 py-3 font-medium">{t('cat.col.primaryContact')}</th>
                    <th className="px-4 py-3 font-medium">{t('cat.col.primaryAddress')}</th>
                    <th className="px-4 py-3 font-medium">{t('cat.col.region')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c]">
                  {filteredCustomers.map((cust) => {
                    const primary = cust.customerAddresses[0];
                    const regionLabel =
                      cust.regionProfile?.join(', ') ||
                      profileMap.get(cust.areaProfileId) ||
                      primary?.country ||
                      '—';
                    return (
                      <tr key={cust.id} className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70">
                        <td className="px-4 py-2.5 font-mono text-xs text-[#070c12] dark:text-white whitespace-nowrap">
                          {cust.customerNo}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-700 dark:text-slate-300 whitespace-nowrap">
                          {cust.customerType} · {cust.customerClassification}
                        </td>
                        <td className="px-4 py-2.5 text-slate-800 dark:text-slate-200">
                          <div>
                            {primary
                              ? `${primary.firstName}${primary.lastName ? ` ${primary.lastName}` : ''}`
                              : t('cat.noAddress')}
                          </div>
                          {cust.email && (
                            <div className="font-mono text-xs text-slate-500 dark:text-slate-400">
                              {cust.email}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600 dark:text-slate-300">
                          {primary ? (
                            <div>
                              <div>
                                {primary.street} {primary.houseNo}, {primary.postalCode}{' '}
                                {primary.placeName} ({primary.country})
                              </div>
                              {(primary.addressDetail || primary.geoLocation) && (
                                <div className="text-xs text-slate-500 dark:text-slate-400">
                                  {primary.addressDetail ? primary.addressDetail : ''}
                                  {primary.addressDetail && primary.geoLocation ? ' · ' : ''}
                                  {primary.geoLocation
                                    ? `${primary.geoLocation.latitude.toFixed(4)}, ${primary.geoLocation.longitude.toFixed(4)}`
                                    : ''}
                                </div>
                              )}
                            </div>
                          ) : (
                            <span className="text-xs text-slate-400 dark:text-slate-500">
                              {t('cat.noAddressesStored')}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600 dark:text-slate-400 whitespace-nowrap">
                          {regionLabel}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
