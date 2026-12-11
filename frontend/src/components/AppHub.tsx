import React, { useState } from 'react';
import { ArrowRight, ChevronDown, ChevronUp, Layers, PackageCheck, Route, ShieldCheck } from 'lucide-react';

interface AppHubProps {
  onOpenOrderManager: () => void;
  onOpenCatalog: () => void;
  onOpenHistory: () => void;
  areaProfileCount: number;
  businessProfileCount: number;
  articleCount: number;
  recentRunCount: number;
  permissionRole: string;
  hasOperatorPermission: boolean;
}

interface PlannedModule {
  id: string;
  title: string;
  domain: string;
  endpointGroup: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}

const PLANNED_MODULES: PlannedModule[] = [
  {
    id: 'asn-receiving',
    title: 'ASN Receiving Simulator',
    domain: 'Inbound Logistics',
    endpointGroup: 'POST /asn-planning/AsnCreate & AsnClose',
    description: 'Simulate supplier advance shipping notices, pack units, and warehouse dock receiving.',
    icon: PackageCheck,
  },
  {
    id: 'route-dispatch',
    title: 'Route & Fleet Dispatcher',
    domain: 'Outbound Dispatch',
    endpointGroup: 'POST /route-dispatching/RouteDispatched',
    description: 'Validate transport order creation, time slot changes, and load-unit dispatch confirmations.',
    icon: Route,
  },
  {
    id: 'catalog-sync',
    title: 'Master Data & Partner Sync',
    domain: 'Catalog Governance',
    endpointGroup: 'POST /article-update/ArticleUpdate',
    description: 'Publish article attributes, pack-unit tolerances, and supplier/manufacturer partner records.',
    icon: Layers,
  },
];

export const AppHub: React.FC<AppHubProps> = ({
  onOpenOrderManager,
  onOpenCatalog,
  onOpenHistory,
  areaProfileCount,
  businessProfileCount,
  articleCount,
  recentRunCount,
  permissionRole,
  hasOperatorPermission,
}) => {
  const [showPlanned, setShowPlanned] = useState(true);
  const [selectedModuleInfo, setSelectedModuleInfo] = useState<string | null>(null);

  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 border-b border-slate-200 pb-6 md:flex-row md:items-end md:justify-between">
        <div className="max-w-2xl">
          <p className="text-xs font-medium text-slate-500">
            Phedron Operations Platform · HOST REST Client API v9
          </p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl [text-wrap:balance]">
            Simulation & Order Operations Hub
          </h1>
          <p className="mt-2 text-sm text-slate-600 leading-relaxed">
            Launch active warehouse simulation modules, configure JSON region and business profiles, and inspect live HOST API v9 order planning runs.
          </p>
        </div>

        <div className="flex items-center gap-5 text-sm text-slate-600 tabular-nums shrink-0">
          <div>
            <div className="text-xs text-slate-500">Regions</div>
            <div className="mt-0.5 font-mono text-lg font-semibold text-slate-900">{areaProfileCount}</div>
          </div>
          <div className="h-8 w-px bg-slate-200" aria-hidden="true" />
          <div>
            <div className="text-xs text-slate-500">Business</div>
            <div className="mt-0.5 font-mono text-lg font-semibold text-slate-900">{businessProfileCount}</div>
          </div>
          <div className="h-8 w-px bg-slate-200" aria-hidden="true" />
          <div>
            <div className="text-xs text-slate-500">Articles</div>
            <div className="mt-0.5 font-mono text-lg font-semibold text-slate-900">{articleCount}</div>
          </div>
          <div className="h-8 w-px bg-slate-200" aria-hidden="true" />
          <div>
            <div className="text-xs text-slate-500">Runs</div>
            <div className="mt-0.5 font-mono text-lg font-semibold text-slate-900">{recentRunCount}</div>
          </div>
        </div>
      </section>

      <section aria-labelledby="active-modules-heading" className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 id="active-modules-heading" className="text-base font-semibold text-slate-900">
            Active Modules
          </h2>
          <span className="text-xs text-slate-500">Ready for immediate execution</span>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-6 flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between gap-4">
                <div className="text-xs font-medium text-blue-700">
                  Active Module · Customer Order Planning
                </div>
                <span className="text-xs font-mono text-slate-500">v9.0 Sync Loop</span>
              </div>

              <h3 className="mt-2 text-xl font-bold text-slate-900">Order Manager</h3>
              <p className="mt-2 text-sm text-slate-600 leading-relaxed max-w-2xl">
                Orchestrate concurrent virtual shoppers against <code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">CustomerOrderPlanning</code> and <code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">CustomerOrderPlanningConfirm</code>. Automatically synthesizes regional customers via Faker, negotiates delivery timeslots on <code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">ALTERNATIVE_TIMESLOTS</code>, and tracks live execution telemetry.
              </p>

              <div className="mt-5 grid grid-cols-1 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2 lg:grid-cols-4 text-xs text-slate-600">
                <div>
                  <span className="block text-slate-400">Execution Modes</span>
                  <span className="mt-0.5 block font-medium text-slate-800">Fast (0s) · Normal (2–12s) · Slow (12–30s)</span>
                </div>
                <div>
                  <span className="block text-slate-400">Permission Profile</span>
                  <span className="mt-0.5 block font-medium text-slate-800">
                    {permissionRole} ({hasOperatorPermission ? 'granted via UserInfo' : 'standby'})
                  </span>
                </div>
                <div>
                  <span className="block text-slate-400">Timeslot Reactions</span>
                  <span className="mt-0.5 block font-medium text-slate-800">Undo · Switch · Abort</span>
                </div>
                <div>
                  <span className="block text-slate-400">Session Policy</span>
                  <span className="mt-0.5 block font-medium text-slate-800">Active Refresh · Idle Revoke</span>
                </div>
              </div>
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={onOpenOrderManager}
                className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-700 transition-colors whitespace-nowrap shrink-0"
              >
                Open Order Manager
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={onOpenHistory}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
              >
                View Run History
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6 flex flex-col justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                <ShieldCheck className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                <span>Data &amp; Catalog Explorer</span>
              </div>
              <h3 className="mt-2 text-lg font-semibold text-slate-900">Catalog &amp; Customers</h3>
              <p className="mt-2 text-sm text-slate-600 leading-relaxed">
                Inspect active PostgreSQL warehouse SKUs, pack units, and synthetic customer records generated per regional area profile.
              </p>
            </div>
            <div className="mt-6">
              <button
                type="button"
                onClick={onOpenCatalog}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
              >
                Browse Records
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="expandable-modules-heading" className="space-y-4">
        <div className="flex items-center justify-between border-t border-slate-200 pt-6">
          <div>
            <h2 id="expandable-modules-heading" className="text-base font-semibold text-slate-900">
              Expandable Platform Modules
            </h2>
            <p className="text-xs text-slate-500">
              Additional HOST REST Client API v9 capabilities queued for this workspace hub.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowPlanned((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
          >
            {showPlanned ? (
              <>
                Collapse Grid
                <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
              </>
            ) : (
              <>
                Expand Grid
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              </>
            )}
          </button>
        </div>

        {showPlanned && (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {PLANNED_MODULES.map((mod) => {
              const Icon = mod.icon;
              const isSelected = selectedModuleInfo === mod.id;
              return (
                <button
                  key={mod.id}
                  type="button"
                  onClick={() => setSelectedModuleInfo(isSelected ? null : mod.id)}
                  className="text-left rounded-xl border border-slate-200 bg-white p-5 hover:border-slate-300 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                >
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>{mod.domain}</span>
                    <span>Queued</span>
                  </div>
                  <div className="mt-2 flex items-center gap-2.5">
                    <Icon className="h-4 w-4 text-slate-700 shrink-0" aria-hidden="true" />
                    <h3 className="text-sm font-semibold text-slate-900">{mod.title}</h3>
                  </div>
                  <p className="mt-2 text-xs text-slate-600 leading-relaxed">{mod.description}</p>
                  {isSelected && (
                    <div className="mt-3 border-t border-slate-100 pt-2.5 text-xs font-mono text-slate-700">
                      Target Contract: {mod.endpointGroup}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
};
