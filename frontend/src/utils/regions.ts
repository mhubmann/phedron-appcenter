import type { AreaProfile } from '../types/api';

let regionDisplayNames: Intl.DisplayNames | null = null;

function getRegionDisplayNames(): Intl.DisplayNames | null {
  if (regionDisplayNames !== null) return regionDisplayNames;
  if (typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function') {
    regionDisplayNames = new Intl.DisplayNames(['en'], { type: 'region' });
  }
  return regionDisplayNames;
}

export function getCountryDisplayName(countryCode: string): string {
  const normalized = countryCode.trim().toUpperCase();
  if (!normalized) return 'Other';
  try {
    return getRegionDisplayNames()?.of(normalized) ?? normalized;
  } catch {
    return normalized;
  }
}

export interface CountryProfileGroup {
  countryCode: string;
  countryName: string;
  profiles: AreaProfile[];
}

export function groupProfilesByCountry(profiles: AreaProfile[]): CountryProfileGroup[] {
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
      countryName: getCountryDisplayName(countryCode),
      profiles: [...list].sort((a, b) => a.name.localeCompare(b.name)),
    }))
    .sort((a, b) => a.countryName.localeCompare(b.countryName));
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
