export type LocaleCode = 'en-US' | 'es-ES' | 'de-AT' | 'ja-JP' | 'he-IL';

export type TextDirection = 'ltr' | 'rtl';

export type ThemePreference = 'light' | 'dark' | 'system';

export interface LocaleDescriptor {
  code: LocaleCode;
  nativeName: string;
  englishName: string;
  shortCode: string;
  dir: TextDirection;
}

export const DEFAULT_LOCALE: LocaleCode = 'en-US';

export const SUPPORTED_LOCALES: LocaleDescriptor[] = [
  {
    code: 'en-US',
    nativeName: 'English (US)',
    englishName: 'English (United States)',
    shortCode: 'EN',
    dir: 'ltr',
  },
  {
    code: 'es-ES',
    nativeName: 'Español (ES)',
    englishName: 'Spanish (Spain)',
    shortCode: 'ES',
    dir: 'ltr',
  },
  {
    code: 'de-AT',
    nativeName: 'Deutsch (AT)',
    englishName: 'German (Austria)',
    shortCode: 'DE',
    dir: 'ltr',
  },
  {
    code: 'ja-JP',
    nativeName: '日本語 (JP)',
    englishName: 'Japanese (Japan)',
    shortCode: 'JA',
    dir: 'ltr',
  },
  {
    code: 'he-IL',
    nativeName: 'עברית (IL)',
    englishName: 'Hebrew (Israel)',
    shortCode: 'HE',
    dir: 'rtl',
  },
];

export const FONT_SCALE_PRESETS: readonly number[] = [0.9, 1, 1.125, 1.25];
export const FONT_SCALE_MIN = 0.85;
export const FONT_SCALE_MAX = 1.3;
export const FONT_SCALE_STEP = 0.05;

export function getLocaleDescriptor(locale: LocaleCode): LocaleDescriptor {
  return SUPPORTED_LOCALES.find((item) => item.code === locale) ?? SUPPORTED_LOCALES[0];
}

export function isSupportedLocale(value: string | null | undefined): value is LocaleCode {
  if (!value) return false;
  return SUPPORTED_LOCALES.some((item) => item.code === value);
}
