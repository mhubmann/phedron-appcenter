import React, { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import type { AreaProfile, Article, BusinessProfile, Customer } from '../types/api';

interface CatalogCustomersViewProps {
  articles: Article[];
  customers: Customer[];
  areaProfiles: AreaProfile[];
  businessProfiles: BusinessProfile[];
  onRefresh: () => void;
  loading: boolean;
}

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

  const profileMap = useMemo(
    () => new Map(areaProfiles.map((p) => [p.id, p.name])),
    [areaProfiles]
  );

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
      if (profileFilter !== 'all' && c.area_profile_id !== profileFilter) return false;
      if (!q) return true;
      return (
        c.external_customer_no.toLowerCase().includes(q) ||
        `${c.first_name} ${c.last_name}`.toLowerCase().includes(q) ||
        c.city.toLowerCase().includes(q) ||
        c.email.toLowerCase().includes(q)
      );
    });
  }, [customers, profileFilter, search]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">PostgreSQL 16 &amp; JSON Profile Configs</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            Catalog, Customers &amp; Profiles
          </h1>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setTab('articles')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                tab === 'articles' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Articles ({articles.length})
            </button>
            <button
              type="button"
              onClick={() => setTab('customers')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                tab === 'customers' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Customers ({customers.length})
            </button>
            <button
              type="button"
              onClick={() => setTab('profiles')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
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

      {tab !== 'profiles' && (
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative w-full sm:max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={tab === 'articles' ? 'Filter by SKU, name, or category...' : 'Filter by customer no, name, or city...'}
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
              {areaProfiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
        </div>
      )}

      {tab === 'profiles' ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Region Profiles</h2>
                <p className="text-xs text-slate-500">Loaded from <code className="font-mono">region-profiles.json</code></p>
              </div>
              <span className="font-mono text-xs text-slate-500">{areaProfiles.length} active</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-3 font-medium">Region</th>
                    <th className="px-4 py-3 font-medium">Locale</th>
                    <th className="px-4 py-3 font-medium">Allowed Core Cities</th>
                    <th className="px-4 py-3 font-medium">Postal Patterns</th>
                    <th className="px-4 py-3 font-medium">Concurrent Shoppers</th>
                    <th className="px-4 py-3 font-medium text-right">Max Orders</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {areaProfiles.map((rp) => (
                    <tr key={rp.id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-medium text-slate-900 whitespace-nowrap">
                        {rp.name} <span className="font-mono text-xs text-slate-500">({rp.code})</span>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-600 whitespace-nowrap">
                        {rp.locale} · {rp.country_code}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-slate-700">
                        {rp.allowed_cities.join(', ') || rp.default_city}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-600">
                        {rp.postal_code_patterns.slice(0, 4).join(', ')}
                        {rp.postal_code_patterns.length > 4 ? ` (+${rp.postal_code_patterns.length - 4})` : ''}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-700 whitespace-nowrap">
                        {rp.min_concurrency}–{rp.max_concurrency} (default {rp.default_concurrency})
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-right tabular-nums text-slate-900 whitespace-nowrap">
                        {rp.max_orders === null ? 'Unlimited' : rp.max_orders}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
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
                    <th className="px-4 py-3 font-medium">Name</th>
                    <th className="px-4 py-3 font-medium">Address</th>
                    <th className="px-4 py-3 font-medium">Region</th>
                    <th className="px-4 py-3 font-medium">Email</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredCustomers.map((cust) => (
                    <tr key={cust.id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-900 whitespace-nowrap">
                        {cust.external_customer_no}
                      </td>
                      <td className="px-4 py-2.5 text-slate-800 whitespace-nowrap">
                        {cust.first_name} {cust.last_name}
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {cust.street} {cust.house_number}, {cust.postal_code} {cust.city}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-slate-600 whitespace-nowrap">
                        {profileMap.get(cust.area_profile_id) ?? cust.country_code}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-600">{cust.email}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
