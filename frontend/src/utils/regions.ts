import type { LocaleCode } from '../i18n/types';
import { translate, type TranslationKey } from '../i18n/translations';
import type {
  AreaProfile,
  BusinessProfile,
  ChannelType,
  IsicDivisionName,
  ProfileType,
  TemperatureClass,
  TemperatureContribution,
} from '../types/api';

const displayNamesCache = new Map<string, Intl.DisplayNames | null>();

function getRegionDisplayNames(locale: LocaleCode): Intl.DisplayNames | null {
  if (displayNamesCache.has(locale)) {
    return displayNamesCache.get(locale) ?? null;
  }
  let instance: Intl.DisplayNames | null = null;
  if (typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function') {
    try {
      instance = new Intl.DisplayNames([locale, 'en'], { type: 'region' });
    } catch {
      instance = new Intl.DisplayNames(['en'], { type: 'region' });
    }
  }
  displayNamesCache.set(locale, instance);
  return instance;
}

export function getCountryDisplayName(
  countryCode: string,
  locale: LocaleCode = 'en-US'
): string {
  const normalized = countryCode.trim().toUpperCase();
  if (!normalized) return translate(locale, 'domain.otherCountry');
  try {
    return getRegionDisplayNames(locale)?.of(normalized) ?? normalized;
  } catch {
    return normalized;
  }
}

export interface CountryProfileGroup {
  countryCode: string;
  countryName: string;
  profiles: AreaProfile[];
}

export function groupProfilesByCountry(
  profiles: AreaProfile[],
  locale: LocaleCode = 'en-US'
): CountryProfileGroup[] {
  const groups = new Map<string, AreaProfile[]>();
  for (const profile of profiles) {
    const code = (profile.country_code || 'OTHER').trim().toUpperCase();
    const list = groups.get(code) ?? [];
    list.push(profile);
    groups.set(code, list);
  }

  return Array.from(groups.entries())
    .map(([countryCode, list]) => ({
      countryCode,
      countryName: getCountryDisplayName(countryCode, locale),
      profiles: [...list].sort((a, b) => a.name.localeCompare(b.name, locale)),
    }))
    .sort((a, b) => a.countryName.localeCompare(b.countryName, locale));
}

export function getCityCount(profile: AreaProfile): number {
  return profile.allowed_cities.length > 0 ? profile.allowed_cities.length : 1;
}

export function getPostalPatternCount(profile: AreaProfile): number {
  if (profile.postal_code_patterns.length > 0) {
    return profile.postal_code_patterns.length;
  }
  const unique = new Set<string>();
  for (const city of profile.allowed_cities) {
    for (const pat of city.postal_code_patterns) {
      unique.add(pat);
    }
  }
  return unique.size;
}

export const TEMPERATURE_CLASS_VALUES: TemperatureClass[] = [
  'AMBIENT',
  'CONTROLLED_ROOM',
  'CHILLED',
  'FROZEN',
  'DEEP_FROZEN',
];

export function getTemperatureClassOptions(
  locale: LocaleCode = 'en-US'
): { value: TemperatureClass; label: string }[] {
  return TEMPERATURE_CLASS_VALUES.map((value) => ({
    value,
    label: getTemperatureClassLabel(value, locale),
  }));
}

export function getTemperatureClassLabel(
  tc: TemperatureClass,
  locale: LocaleCode = 'en-US'
): string {
  const keyMap: Record<TemperatureClass, TranslationKey> = {
    AMBIENT: 'domain.temp.AMBIENT',
    CHILLED: 'domain.temp.CHILLED',
    FROZEN: 'domain.temp.FROZEN',
    CONTROLLED_ROOM: 'domain.temp.CONTROLLED_ROOM',
    DEEP_FROZEN: 'domain.temp.DEEP_FROZEN',
  };
  const key = keyMap[tc];
  return key ? translate(locale, key) : tc;
}

export function getTemperatureSegmentClass(tc: TemperatureClass): string {
  switch (tc) {
    case 'AMBIENT':
      return 'bg-slate-400 dark:bg-slate-500';
    case 'CONTROLLED_ROOM':
      return 'bg-emerald-500';
    case 'CHILLED':
      return 'bg-cyan-400';
    case 'FROZEN':
      return 'bg-sky-600';
    case 'DEEP_FROZEN':
      return 'bg-cyan-800 dark:bg-cyan-700';
    default:
      return 'bg-slate-400';
  }
}

export function formatTemperatureMixText(
  contributions: TemperatureContribution[] | undefined,
  locale: LocaleCode = 'en-US'
): string {
  if (!contributions || contributions.length === 0) {
    return translate(locale, 'domain.temp.arbitraryMix');
  }
  const parts = contributions.map(
    (item) =>
      `${getTemperatureClassLabel(item.temperature_class, locale)} ${item.contribution_factor}%`
  );
  const sum = contributions.reduce((acc, item) => acc + item.contribution_factor, 0);
  if (sum < 100) {
    parts.push(translate(locale, 'domain.temp.arbitraryShare', { pct: 100 - sum }));
  }
  return parts.join(' · ');
}

export function getIsicDivisionLabel(
  div: IsicDivisionName | undefined,
  locale: LocaleCode = 'en-US'
): string {
  switch (div) {
    case 'RETAIL':
      return translate(locale, 'domain.isic.RETAIL');
    case 'WHOLESALE':
      return translate(locale, 'domain.isic.WHOLESALE');
    default:
      return translate(locale, 'domain.isic.UNSPECIFIED');
  }
}

export function getChannelTypeLabel(
  channel: ChannelType | undefined,
  locale: LocaleCode = 'en-US'
): string {
  if (!channel || channel === 'CHANNEL_TYPE_UNSPECIFIED') {
    return translate(locale, 'domain.isic.UNSPECIFIED');
  }
  return channel;
}

export function formatProfileTypeHeadline(
  pt: ProfileType | undefined,
  locale: LocaleCode = 'en-US'
): string {
  if (!pt) return translate(locale, 'domain.isic.notClassified');
  const parts: string[] = [];
  if (pt.isic_division_name !== 'ISIC_DIVISION_NAME_UNSPECIFIED') {
    const divLabel = getIsicDivisionLabel(pt.isic_division_name, locale);
    parts.push(
      pt.isic_division_code > 0
        ? `${divLabel} · ${translate(locale, 'domain.isic.divLabel', { code: pt.isic_division_code })}`
        : divLabel
    );
  } else if (pt.isic_division_code > 0) {
    parts.push(translate(locale, 'domain.isic.divLabel', { code: pt.isic_division_code }));
  }
  if (pt.isic_subdivision_code > 0) {
    parts.push(`ISIC ${pt.isic_subdivision_code}`);
  }
  if (pt.channel_type && pt.channel_type !== 'CHANNEL_TYPE_UNSPECIFIED') {
    parts.push(pt.channel_type);
  }
  return parts.length > 0 ? parts.join(' · ') : translate(locale, 'domain.isic.notClassified');
}

export interface BusinessDivisionGroup {
  divisionKey: string;
  divisionName: IsicDivisionName;
  divisionCode: number;
  label: string;
  shortLabel: string;
  profiles: BusinessProfile[];
}

export function groupBusinessProfilesByDivision(
  profiles: BusinessProfile[],
  locale: LocaleCode = 'en-US'
): BusinessDivisionGroup[] {
  const groups = new Map<string, BusinessProfile[]>();
  for (const profile of profiles) {
    const divName =
      profile.profile_type?.isic_division_name &&
      profile.profile_type.isic_division_name !== 'ISIC_DIVISION_NAME_UNSPECIFIED'
        ? profile.profile_type.isic_division_name
        : 'ISIC_DIVISION_NAME_UNSPECIFIED';
    const list = groups.get(divName) ?? [];
    list.push(profile);
    groups.set(divName, list);
  }

  return Array.from(groups.entries())
    .map(([divisionKey, list]) => {
      const sampleCode =
        list.find((p) => (p.profile_type?.isic_division_code ?? 0) > 0)?.profile_type
          ?.isic_division_code ?? 0;
      const divName = divisionKey as IsicDivisionName;
      const nameLabel = getIsicDivisionLabel(divName, locale);
      const label =
        sampleCode > 0
          ? translate(locale, 'domain.isic.groupLabel', { name: nameLabel, code: sampleCode })
          : translate(locale, 'domain.isic.groupFallback', { name: nameLabel });
      const shortLabel =
        sampleCode > 0
          ? translate(locale, 'domain.isic.shortLabel', { code: sampleCode, name: nameLabel })
          : nameLabel;
      return {
        divisionKey,
        divisionName: divName,
        divisionCode: sampleCode,
        label,
        shortLabel,
        profiles: [...list].sort((a, b) => a.name.localeCompare(b.name, locale)),
      };
    })
    .sort((a, b) => {
      if (a.divisionCode > 0 && b.divisionCode > 0) return b.divisionCode - a.divisionCode;
      return a.label.localeCompare(b.label, locale);
    });
}
