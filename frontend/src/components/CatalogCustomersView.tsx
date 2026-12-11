import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, Search } from 'lucide-react';
import type { AreaProfile, Article, BusinessProfile, Customer } from '../types/api';
import {
  getCityCount,
  getCountryDisplayName,
  getPostalPatternCount,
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
  const [tab, setTab] = useState<'articles' | 'customers' | 'profiles'>('articles');
  const [search, setSearch] = useState('');
  const [profileFilter, setProfileFilter] = useState<number | 'all'>('all');
  const [countryFilter, setCountryFilter] = useState<string>('ALL');
  const [inspectedProfileId, setInspectedProfileId] = useState<number | null>(null);
  const [cityInspectorQuery, setCityInspectorQuery] = useState('');
  const [showAllInspectedCities, setShowAllInspectedCities] = useState(false);

  const profileMap = useMemo(
    () => new Map(areaProfiles.map((p) => [p.id, p.name])),
    [areaProfiles]
  );

  const countryGroups = useMemo(() => groupProfilesByCountry(areaProfiles), [areaProfiles]);

  const filteredArticles = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return articles;
    return articles.filter(
      (a) =>
        a.sku.toLowerCase().includes(q) ||
        a.name.toLowerCase().includes(q) ||
        a.category.toLowerCase().includes(q)
    );
  }, [articles, search]);

  const filteredCustomers = useMemo(() => {
    const q = search.trim().toLowerCase();
    return customers.filter((c) => {
      if (profileFilter !== 'all' && c.areaProfileId !== profileFilter) return false;
      if (!q) return true;
      const primary = c.customerAddresses[0];
      const fullName = primary ? `${primary.firstName} ${primary.lastName ?? ''}`.trim() : '';
      return (
        c.customerNo.toLowerCase().includes(q) ||
        c.customerType.toLowerCase().includes(q) ||
        c.customerClassification.toLowerCase().includes(q) ||
        fullName.toLowerCase().includes(q) ||
        (primary?.placeName ?? '').toLowerCase().includes(q) ||
        (primary?.postalCode ?? '').toLowerCase().includes(q) ||
        (primary?.country ?? '').toLowerCase().includes(q) ||
        c.email.toLowerCase().includes(q)
      );
    });
  }, [customers, profileFilter, search]);

  const filteredProfiles = useMemo(() => {
    const q = search.trim().toLowerCase();
    return areaProfiles
      .filter((rp) => {
        if (countryFilter !== 'ALL' && rp.country_code.toUpperCase() !== countryFilter) {
          return false;
        }
        if (!q) return true;
        return (
          rp.name.toLowerCase().includes(q) ||
          rp.code.toLowerCase().includes(q) ||
          rp.country_code.toLowerCase().includes(q) ||
          getCountryDisplayName(rp.country_code).toLowerCase().includes(q) ||
          rp.locale.toLowerCase().includes(q) ||
          rp.allowed_cities.some(
            (city) =>
              city.name.toLowerCase().includes(q) ||
              city.postal_code_patterns.some((pat) => pat.toLowerCase().includes(q))
          )
        );
      })
      .sort((a, b) => {
        const cmpCountry = getCountryDisplayName(a.country_code).localeCompare(
          getCountryDisplayName(b.country_code)
        );
        return cmpCountry !== 0 ? cmpCountry : a.name.localeCompare(b.name);
      });
  }, [areaProfiles, countryFilter, search]);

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
    const effectiveQuery = (cityInspectorQuery || search).trim().toLowerCase();
    if (!effectiveQuery) return cities;
    const regionMatchesDirectly =
      inspectedProfile.name.toLowerCase().includes(effectiveQuery) ||
      inspectedProfile.code.toLowerCase().includes(effectiveQuery) ||
      getCountryDisplayName(inspectedProfile.country_code).toLowerCase().includes(effectiveQuery);
    if (regionMatchesDirectly && !cityInspectorQuery.trim()) {
      return cities;
    }
    return cities.filter(
      (c) =>
        c.name.toLowerCase().includes(effectiveQuery) ||
        c.postal_code_patterns.some((pat) => pat.toLowerCase().includes(effectiveQuery))
    );
  }, [inspectedProfile, cityInspectorQuery, search]);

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
      <div className="flex flex-col gap-4 border-b border-slate-200 pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">PostgreSQL 16 &amp; Per-Country JSON Configs</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            Catalog, Customers &amp; Profiles
          </h1>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => {
                setTab('articles');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'articles' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Articles ({articles.length})
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('customers');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'customers' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Customers ({customers.length})
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('profiles');
                setSearch('');
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                tab === 'profiles' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Profiles ({areaProfiles.length + businessProfiles.length})
            </button>
          </div>

          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
          >
            {loading ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="relative w-full lg:max-w-md">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={
              tab === 'articles'
                ? 'Filter by SKU, name, or category...'
                : tab === 'customers'
                  ? 'Filter by customer no, name, city, or postal code...'
                  : 'Search regions, countries, municipalities, or postal patterns...'
            }
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
          />
        </div>

        {tab === 'customers' && (
          <select
            value={profileFilter}
            onChange={(e) =>
              setProfileFilter(e.target.value === 'all' ? 'all' : Number(e.target.value))
            }
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
          >
            <option value="all">All Region Profiles</option>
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
          <div className="flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setCountryFilter('ALL')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                countryFilter === 'ALL'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              All Countries ({areaProfiles.length})
            </button>
            {countryGroups.map((group) => (
              <button
                key={group.countryCode}
                type="button"
                onClick={() => setCountryFilter(group.countryCode)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                  countryFilter === group.countryCode
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {group.countryCode} · {group.countryName} ({group.profiles.length})
              </button>
            ))}
          </div>
        )}
      </div>

      {tab === 'profiles' ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 flex items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Region Profiles</h2>
                <p className="text-xs text-slate-500">
                  Loaded from per-country configs in <code className="font-mono">regions/*.json</code> (e.g.{' '}
                  <code className="font-mono">es.json</code>, <code className="font-mono">gb.json</code>,{' '}
                  <code className="font-mono">at.json</code>, <code className="font-mono">mx.json</code>)
                </p>
              </div>
              <span className="font-mono text-xs tabular-nums text-slate-500 whitespace-nowrap">
                {filteredProfiles.length} of {areaProfiles.length} active
              </span>
            </div>

            {filteredProfiles.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-slate-500">
                No region profiles matched the active country filter or search query.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-4 py-3 font-medium">Region</th>
                      <th className="px-4 py-3 font-medium">Country &amp; Locale</th>
                      <th className="px-4 py-3 font-medium">Core City</th>
                      <th className="px-4 py-3 font-medium">Municipalities &amp; Postcodes</th>
                      <th className="px-4 py-3 font-medium">Mode</th>
                      <th className="px-4 py-3 font-medium">Shoppers</th>
                      <th className="px-4 py-3 font-medium text-right">Reused</th>
                      <th className="px-4 py-3 font-medium text-right">Max Orders</th>
                      <th className="px-4 py-3 font-medium text-right">Coverage</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredProfiles.map((rp) => {
                      const cityCount = getCityCount(rp);
                      const patternCount = getPostalPatternCount(rp);
                      const isExpanded = inspectedProfileId === rp.id;
                      return (
                        <React.Fragment key={rp.id}>
                          <tr className="hover:bg-slate-50">
                            <td className="px-4 py-2.5 font-medium text-slate-900 whitespace-nowrap">
                              {rp.name}{' '}
                              <span className="font-mono text-xs text-slate-500">({rp.code})</span>
                            </td>
                            <td className="px-4 py-2.5 text-xs text-slate-700 whitespace-nowrap">
                              {getCountryDisplayName(rp.country_code)}{' '}
                              <span className="font-mono text-slate-500">
                                ({rp.country_code} · {rp.locale})
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-xs text-slate-700 whitespace-nowrap">
                              {rp.default_city}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-600 whitespace-nowrap">
                              {cityCount} {cityCount === 1 ? 'city' : 'cities'} · {patternCount} patterns
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs uppercase text-slate-700 whitespace-nowrap">
                              {rp.default_mode}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-700 whitespace-nowrap">
                              {rp.min_concurrency}–{rp.max_concurrency} (def {rp.default_concurrency})
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-700 whitespace-nowrap">
                              {Math.round(rp.existing_customer_ratio * 100)}%
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-900 whitespace-nowrap">
                              {rp.max_orders === null
                                ? 'Unlimited'
                                : rp.max_orders === 0
                                  ? '0 (Disabled)'
                                  : rp.max_orders}
                            </td>
                            <td className="px-4 py-2.5 text-right whitespace-nowrap">
                              <button
                                type="button"
                                onClick={() => toggleInspectProfile(rp.id)}
                                className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-800 whitespace-nowrap"
                              >
                                {isExpanded ? 'Hide' : `Inspect (${cityCount})`}
                                {isExpanded ? (
                                  <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                                )}
                              </button>
                            </td>
                          </tr>

                          {isExpanded && (
                            <tr className="bg-slate-50/70">
                              <td colSpan={9} className="px-5 py-4 space-y-3">
                                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                                  <div className="text-xs text-slate-700">
                                    <strong className="font-semibold text-slate-900">{rp.name}</strong>{' '}
                                    municipality &amp; postal code containment (
                                    <code className="font-mono">
                                      regions/{rp.country_code.toLowerCase()}.json
                                    </code>
                                    )
                                  </div>
                                  <div className="relative w-full sm:w-72">
                                    <Search
                                      className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400"
                                      aria-hidden="true"
                                    />
                                    <input
                                      type="search"
                                      value={cityInspectorQuery}
                                      onChange={(e) => setCityInspectorQuery(e.target.value)}
                                      placeholder="Filter city or postal prefix..."
                                      className="w-full rounded-md border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
                                    />
                                  </div>
                                </div>

                                {displayedInspectedCities.length === 0 ? (
                                  <p className="text-xs text-slate-500">
                                    No cities or postal patterns matched your filter.
                                  </p>
                                ) : (
                                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                                    {displayedInspectedCities.map((city) => (
                                      <div
                                        key={city.name}
                                        className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs space-y-1"
                                      >
                                        <div className="font-medium text-slate-900">{city.name}</div>
                                        <div className="font-mono text-[11px] text-slate-600 break-words">
                                          {city.postal_code_patterns.join(', ')}
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                )}

                                {!(cityInspectorQuery || search).trim() &&
                                  inspectedMatchingCities.length > INSPECTOR_CITY_PREVIEW_LIMIT && (
                                    <div className="flex items-center justify-between text-xs text-slate-500 tabular-nums pt-1">
                                      <span>
                                        Showing {displayedInspectedCities.length} of{' '}
                                        {inspectedMatchingCities.length} allowed municipalities
                                      </span>
                                      <button
                                        type="button"
                                        onClick={() => setShowAllInspectedCities((prev) => !prev)}
                                        className="font-medium text-blue-600 hover:text-blue-800"
                                      >
                                        {showAllInspectedCities
                                          ? 'Collapse list'
                                          : `Show all ${inspectedMatchingCities.length} municipalities`}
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

          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Business Profiles</h2>
                <p className="text-xs text-slate-500">Loaded from <code className="font-mono">business-profiles.json</code></p>
              </div>
              <span className="font-mono text-xs text-slate-500">{businessProfiles.length} active</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-3 font-medium">Business Profile</th>
                    <th className="px-4 py-3 font-medium">Considered Article Categories</th>
                    <th className="px-4 py-3 font-medium text-right">Avg Order Lines</th>
                    <th className="px-4 py-3 font-medium text-right">Outlier Exceed %</th>
                    <th className="px-4 py-3 font-medium text-right">Max Outlier Lines</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {businessProfiles.map((bp) => (
                    <tr key={bp.id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 text-slate-900">
                        <div className="font-medium">
                          {bp.name} <span className="font-mono text-xs text-slate-500">({bp.code})</span>
                        </div>
                        {bp.description && (
                          <div className="text-xs text-slate-500">{bp.description}</div>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-slate-700">
                        {bp.article_categories.join(', ')}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-900">
                        {bp.average_order_lines}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-700">
                        +{bp.outlier_exceed_percentage}%
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums font-semibold text-blue-700">
                        {bp.max_outlier_order_lines}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
          {tab === 'articles' ? (
            filteredArticles.length === 0 ? (
              <div className="px-6 py-12 text-center text-sm text-slate-500">
                No articles loaded. Ensure backend API is reachable and PostgreSQL is seeded via <code className="font-mono text-xs">/db/init.sql</code>.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-4 py-3 font-medium">SKU</th>
                      <th className="px-4 py-3 font-medium">Article Description</th>
                      <th className="px-4 py-3 font-medium">Category</th>
                      <th className="px-4 py-3 font-medium">Pack Unit</th>
                      <th className="px-4 py-3 font-medium">UOM</th>
                      <th className="px-4 py-3 font-medium text-right">Price</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredArticles.map((art) => (
                      <tr key={art.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-900 whitespace-nowrap">{art.sku}</td>
                        <td className="px-4 py-2.5 text-slate-800">{art.name}</td>
                        <td className="px-4 py-2.5 text-slate-600">{art.category}</td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600">{art.pack_unit_no}</td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600">{art.uom}</td>
                        <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-900">
                          {art.price.toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          ) : filteredCustomers.length === 0 ? (
            <div className="px-6 py-12 text-center text-sm text-slate-500">
              No generated customers found yet. Run a simulation in Order Manager to synthesize regional customers.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-3 font-medium">Customer No</th>
                    <th className="px-4 py-3 font-medium">Type &amp; Class</th>
                    <th className="px-4 py-3 font-medium">Primary Contact</th>
                    <th className="px-4 py-3 font-medium">Primary Address</th>
                    <th className="px-4 py-3 font-medium">Region</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredCustomers.map((cust) => {
                    const primary = cust.customerAddresses[0];
                    const regionLabel =
                      cust.regionProfile?.join(', ') ||
                      profileMap.get(cust.areaProfileId) ||
                      primary?.country ||
                      '—';
                    return (
                      <tr key={cust.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-900 whitespace-nowrap">
                          {cust.customerNo}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-700 whitespace-nowrap">
                          {cust.customerType} · {cust.customerClassification}
                        </td>
                        <td className="px-4 py-2.5 text-slate-800">
                          <div>
                            {primary
                              ? `${primary.firstName}${primary.lastName ? ` ${primary.lastName}` : ''}`
                              : 'No address'}
                          </div>
                          {cust.email && (
                            <div className="font-mono text-xs text-slate-500">{cust.email}</div>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {primary ? (
                            <div>
                              <div>
                                {primary.street} {primary.houseNo}, {primary.postalCode} {primary.placeName} ({primary.country})
                              </div>
                              {(primary.addressDetail || primary.geoLocation) && (
                                <div className="text-xs text-slate-500">
                                  {primary.addressDetail ? primary.addressDetail : ''}
                                  {primary.addressDetail && primary.geoLocation ? ' · ' : ''}
                                  {primary.geoLocation
                                    ? `${primary.geoLocation.latitude.toFixed(4)}, ${primary.geoLocation.longitude.toFixed(4)}`
                                    : ''}
                                </div>
                              )}
                            </div>
                          ) : (
                            <span className="text-xs text-slate-400">No addresses stored</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-600 whitespace-nowrap">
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
