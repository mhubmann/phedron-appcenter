import React, { useState } from 'react';
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Layers,
  PackageCheck,
  Route,
  ShieldCheck,
} from 'lucide-react';
import { usePreferences } from '../contexts/PreferencesContext';
import type { TranslationKey } from '../i18n/translations';
import { PhedronHeroLogo, PhedronMark, PhedronWireframeBackdrop } from './PhedronBrand';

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
  titleKey: TranslationKey;
  domainKey: TranslationKey;
  endpointGroup: string;
  descriptionKey: TranslationKey;
  icon: React.ComponentType<{ className?: string }>;
}

const PLANNED_MODULES: PlannedModule[] = [
  {
    id: 'asn-receiving',
    titleKey: 'hub.planned.asnTitle',
    domainKey: 'hub.planned.asnDomain',
    endpointGroup: 'Inbound ASN Receiving API',
    descriptionKey: 'hub.planned.asnDesc',
    icon: PackageCheck,
  },
  {
    id: 'route-dispatch',
    titleKey: 'hub.planned.routeTitle',
    domainKey: 'hub.planned.routeDomain',
    endpointGroup: 'Outbound Route Dispatch API',
    descriptionKey: 'hub.planned.routeDesc',
    icon: Route,
  },
  {
    id: 'catalog-sync',
    titleKey: 'hub.planned.catalogTitle',
    domainKey: 'hub.planned.catalogDomain',
    endpointGroup: 'Master Data & Partner Sync API',
    descriptionKey: 'hub.planned.catalogDesc',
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
  const { t, formatNumber } = usePreferences();
  const [showPlanned, setShowPlanned] = useState(true);
  const [selectedModuleInfo, setSelectedModuleInfo] = useState<string | null>(null);

  return (
    <div className="space-y-8">
      {/* Phedron Dark Hero Canvas (Primary Ground: near-black / petrol + subdued wireframe + crisp white copy) */}
      <section className="relative overflow-hidden rounded-xl border border-[#1a2b3c] dark:border-cyan-400/25 bg-gradient-to-br from-[#060a0f] via-[#0b1521] to-[#112232] p-6 sm:p-8 text-white">
        <PhedronWireframeBackdrop className="absolute inset-0 h-full w-full opacity-55" />
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-r from-[#060a0f]/95 via-[#060a0f]/82 to-[#060a0f]/35 rtl:bg-gradient-to-l"
        />

        <div className="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-2xl">
            <div className="flex items-center gap-2.5">
              <PhedronMark className="h-5 w-5 shrink-0" />
              <p className="text-xs font-semibold tracking-wide text-slate-200">
                {t('hub.kicker')}
              </p>
            </div>
            <h1 className="mt-3 text-2xl font-bold tracking-tight text-white sm:text-3xl [text-wrap:balance]">
              {t('hub.title')}
            </h1>
            <p className="mt-2.5 text-sm text-slate-200 leading-relaxed">
              {t('hub.subtitle')}
            </p>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-5 shrink-0">
            <PhedronHeroLogo className="hidden xl:block h-28 w-28" />
            <div className="flex flex-wrap items-center gap-5 rounded-lg border border-cyan-400/20 bg-[#060a0f]/85 px-5 py-3.5 text-sm tabular-nums shrink-0 backdrop-blur-sm">
              <div>
                <div className="text-xs text-slate-300">{t('hub.metric.regions')}</div>
                <div className="mt-0.5 font-mono text-lg font-semibold text-white">
                  {formatNumber(areaProfileCount)}
                </div>
              </div>
              <div className="h-8 w-px bg-[#1f3448]" aria-hidden="true" />
              <div>
                <div className="text-xs text-slate-300">{t('hub.metric.business')}</div>
                <div className="mt-0.5 font-mono text-lg font-semibold text-white">
                  {formatNumber(businessProfileCount)}
                </div>
              </div>
              <div className="h-8 w-px bg-[#1f3448]" aria-hidden="true" />
              <div>
                <div className="text-xs text-slate-300">{t('hub.metric.articles')}</div>
                <div className="mt-0.5 font-mono text-lg font-semibold text-white">
                  {formatNumber(articleCount)}
                </div>
              </div>
              <div className="h-8 w-px bg-[#1f3448]" aria-hidden="true" />
              <div>
                <div className="text-xs text-slate-300">{t('hub.metric.runs')}</div>
                <div className="mt-0.5 font-mono text-lg font-semibold text-cyan-300">
                  {formatNumber(recentRunCount)}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="active-modules-heading" className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 id="active-modules-heading" className="text-base font-semibold text-[#070c12] dark:text-white">
            {t('hub.activeModules')}
          </h2>
          <span className="text-xs text-slate-500 dark:text-slate-400">
            {t('hub.readyExecution')}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 dark:border-cyan-400/25 bg-white dark:bg-[#0b121b] p-6 flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between gap-4">
                <div className="text-xs font-medium text-cyan-700 dark:text-cyan-300">
                  {t('hub.activeModuleKicker')}
                </div>
                <span className="text-xs font-mono text-slate-500 dark:text-slate-400">
                  {t('hub.syncLoop')}
                </span>
              </div>

              <h3 className="mt-2 text-xl font-bold text-[#070c12] dark:text-white">
                {t('hub.orderManagerTitle')}
              </h3>
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300 leading-relaxed max-w-2xl">
                {t('hub.orderManagerDesc')}
              </p>

              <div className="mt-5 grid grid-cols-1 gap-3 border-t border-slate-100 dark:border-[#1a2b3c] pt-4 sm:grid-cols-2 lg:grid-cols-4 text-xs text-slate-600 dark:text-slate-400">
                <div>
                  <span className="block text-slate-400 dark:text-slate-400">
                    {t('hub.spec.executionModes')}
                  </span>
                  <span className="mt-0.5 block font-medium text-[#070c12] dark:text-white">
                    {t('hub.spec.executionModesVal')}
                  </span>
                </div>
                <div>
                  <span className="block text-slate-400 dark:text-slate-400">
                    {t('hub.spec.permissionProfile')}
                  </span>
                  <span className="mt-0.5 block font-medium text-[#070c12] dark:text-white">
                    {permissionRole} ({hasOperatorPermission ? t('hub.spec.granted') : t('hub.spec.standby')})
                  </span>
                </div>
                <div>
                  <span className="block text-slate-400 dark:text-slate-400">
                    {t('hub.spec.timeslotReactions')}
                  </span>
                  <span className="mt-0.5 block font-medium text-[#070c12] dark:text-white">
                    {t('hub.spec.timeslotReactionsVal')}
                  </span>
                </div>
                <div>
                  <span className="block text-slate-400 dark:text-slate-400">
                    {t('hub.spec.sessionPolicy')}
                  </span>
                  <span className="mt-0.5 block font-medium text-[#070c12] dark:text-white">
                    {t('hub.spec.sessionPolicyVal')}
                  </span>
                </div>
              </div>
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={onOpenOrderManager}
                className="inline-flex items-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-4 py-2.5 text-sm font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors whitespace-nowrap shrink-0"
              >
                {t('hub.openOrderManager')}
                <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={onOpenHistory}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#101b27] px-4 py-2.5 text-sm font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#152435] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0"
              >
                {t('hub.viewRunHistory')}
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 flex flex-col justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-medium text-slate-500 dark:text-slate-300">
                <ShieldCheck className="h-4 w-4 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
                <span>{t('hub.explorerKicker')}</span>
              </div>
              <h3 className="mt-2 text-lg font-semibold text-[#070c12] dark:text-white">
                {t('hub.catalogTitle')}
              </h3>
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
                {t('hub.catalogDesc')}
              </p>
            </div>
            <div className="mt-6">
              <button
                type="button"
                onClick={onOpenCatalog}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#101b27] px-4 py-2.5 text-sm font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#152435] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0"
              >
                {t('hub.browseRecords')}
                <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="expandable-modules-heading" className="space-y-4">
        <div className="flex items-center justify-between border-t border-slate-200 dark:border-[#1a2b3c] pt-6">
          <div>
            <h2
              id="expandable-modules-heading"
              className="text-base font-semibold text-[#070c12] dark:text-white"
            >
              {t('hub.expandableTitle')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t('hub.expandableSubtitle')}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowPlanned((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-1.5 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] transition-colors whitespace-nowrap shrink-0"
          >
            {showPlanned ? (
              <>
                {t('hub.collapseGrid')}
                <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
              </>
            ) : (
              <>
                {t('hub.expandGrid')}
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
                  className="text-start rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-5 hover:border-slate-300 dark:hover:border-cyan-400/35 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-600 dark:focus-visible:outline-cyan-400"
                >
                  <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                    <span>{t(mod.domainKey)}</span>
                    <span>{t('hub.queued')}</span>
                  </div>
                  <div className="mt-2 flex items-center gap-2.5">
                    <Icon className="h-4 w-4 text-cyan-700 dark:text-cyan-400 shrink-0" aria-hidden="true" />
                    <h3 className="text-sm font-semibold text-[#070c12] dark:text-white">
                      {t(mod.titleKey)}
                    </h3>
                  </div>
                  <p className="mt-2 text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    {t(mod.descriptionKey)}
                  </p>
                  {isSelected && (
                    <div className="mt-3 border-t border-slate-100 dark:border-[#1a2b3c] pt-2.5 text-xs font-mono text-cyan-800 dark:text-cyan-300">
                      {t('hub.targetContract', { endpoint: mod.endpointGroup })}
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
