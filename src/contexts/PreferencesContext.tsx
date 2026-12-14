import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { translate, type TranslationKey } from '../i18n/translations';
import {
  DEFAULT_LOCALE,
  FONT_SCALE_MAX,
  FONT_SCALE_MIN,
  getLocaleDescriptor,
  isSupportedLocale,
  type LocaleCode,
  type TextDirection,
  type ThemePreference,
} from '../i18n/types';

const STORAGE_KEYS = {
  locale: 'phedron.ui.locale',
  theme: 'phedron.ui.theme',
  fontScale: 'phedron.ui.fontScale',
} as const;

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage failures in restricted contexts
  }
}

export function resolveInitialLocale(): LocaleCode {
  const stored = readStorage(STORAGE_KEYS.locale);
  if (isSupportedLocale(stored)) {
    return stored;
  }

  if (typeof navigator !== 'undefined') {
    const candidates = [
      ...(Array.isArray(navigator.languages) ? navigator.languages : []),
      navigator.language,
    ].filter((v): v is string => Boolean(v));

    for (const raw of candidates) {
      const normalized = raw.trim();
      if (isSupportedLocale(normalized)) {
        return normalized;
      }
      const lower = normalized.toLowerCase();
      if (lower.startsWith('es')) return 'es-ES';
      if (lower.startsWith('de')) return 'de-AT';
      if (lower.startsWith('ja')) return 'ja-JP';
      if (lower.startsWith('he') || lower.startsWith('iw')) return 'he-IL';
      if (lower.startsWith('en')) return 'en-US';
    }
  }

  return DEFAULT_LOCALE;
}

export function resolveInitialTheme(): ThemePreference {
  const stored = readStorage(STORAGE_KEYS.theme);
  if (stored === 'light' || stored === 'dark' || stored === 'system') {
    return stored;
  }
  return 'system';
}

export function clampFontScale(value: number): number {
  if (!Number.isFinite(value)) return 1;
  return Math.min(FONT_SCALE_MAX, Math.max(FONT_SCALE_MIN, Math.round(value * 1000) / 1000));
}

export function resolveInitialFontScale(): number {
  const raw = readStorage(STORAGE_KEYS.fontScale);
  if (!raw) return 1;
  return clampFontScale(Number(raw));
}

function getSystemPrefersDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

export function applyDocumentPreferences(
  locale: LocaleCode,
  resolvedTheme: 'light' | 'dark',
  fontScale: number
): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  const descriptor = getLocaleDescriptor(locale);

  root.lang = descriptor.code;
  root.dir = descriptor.dir;
  root.classList.toggle('dark', resolvedTheme === 'dark');
  root.style.colorScheme = resolvedTheme;
  root.style.setProperty('--ui-font-scale', String(clampFontScale(fontScale)));

  const themeMeta = document.querySelector('meta[name="theme-color"]');
  if (themeMeta) {
    themeMeta.setAttribute('content', resolvedTheme === 'dark' ? '#060a0f' : '#0b121b');
  }
}

export function applyInitialDocumentPreferences(): void {
  const locale = resolveInitialLocale();
  const theme = resolveInitialTheme();
  const fontScale = resolveInitialFontScale();
  const resolvedTheme: 'light' | 'dark' =
    theme === 'system' ? (getSystemPrefersDark() ? 'dark' : 'light') : theme;
  applyDocumentPreferences(locale, resolvedTheme, fontScale);
}

interface PreferencesContextValue {
  locale: LocaleCode;
  dir: TextDirection;
  setLocale: (next: LocaleCode) => void;
  theme: ThemePreference;
  resolvedTheme: 'light' | 'dark';
  setTheme: (next: ThemePreference) => void;
  fontScale: number;
  setFontScale: (next: number) => void;
  resetFontScale: () => void;
  t: (key: TranslationKey, params?: Record<string, string | number>) => string;
  formatNumber: (value: number, options?: Intl.NumberFormatOptions) => string;
  formatDateTime: (
    value: string | number | Date,
    options?: Intl.DateTimeFormatOptions
  ) => string;
}

const PreferencesContext = createContext<PreferencesContextValue | null>(null);

export const PreferencesProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [locale, setLocaleState] = useState<LocaleCode>(() => resolveInitialLocale());
  const [theme, setThemeState] = useState<ThemePreference>(() => resolveInitialTheme());
  const [systemDark, setSystemDark] = useState<boolean>(() => getSystemPrefersDark());
  const [fontScale, setFontScaleState] = useState<number>(() => resolveInitialFontScale());

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const handleChange = (event: MediaQueryListEvent) => {
      setSystemDark(event.matches);
    };
    setSystemDark(media.matches);
    media.addEventListener('change', handleChange);
    return () => media.removeEventListener('change', handleChange);
  }, []);

  const resolvedTheme: 'light' | 'dark' =
    theme === 'system' ? (systemDark ? 'dark' : 'light') : theme;
  const dir: TextDirection = getLocaleDescriptor(locale).dir;

  useEffect(() => {
    applyDocumentPreferences(locale, resolvedTheme, fontScale);
  }, [locale, resolvedTheme, fontScale]);

  const setLocale = useCallback((next: LocaleCode) => {
    setLocaleState(next);
    writeStorage(STORAGE_KEYS.locale, next);
  }, []);

  const setTheme = useCallback((next: ThemePreference) => {
    setThemeState(next);
    writeStorage(STORAGE_KEYS.theme, next);
  }, []);

  const setFontScale = useCallback((next: number) => {
    const clamped = clampFontScale(next);
    setFontScaleState(clamped);
    writeStorage(STORAGE_KEYS.fontScale, String(clamped));
  }, []);

  const resetFontScale = useCallback(() => {
    setFontScale(1);
  }, [setFontScale]);

  const t = useCallback(
    (key: TranslationKey, params?: Record<string, string | number>) =>
      translate(locale, key, params),
    [locale]
  );

  const formatNumber = useCallback(
    (value: number, options?: Intl.NumberFormatOptions) => {
      try {
        return new Intl.NumberFormat(locale, options).format(value);
      } catch {
        return String(value);
      }
    },
    [locale]
  );

  const formatDateTime = useCallback(
    (value: string | number | Date, options?: Intl.DateTimeFormatOptions) => {
      const dt = value instanceof Date ? value : new Date(value);
      if (Number.isNaN(dt.getTime())) return String(value);
      try {
        return new Intl.DateTimeFormat(locale, options ?? {
          dateStyle: 'short',
          timeStyle: 'medium',
        }).format(dt);
      } catch {
        return dt.toLocaleString();
      }
    },
    [locale]
  );

  const value = useMemo<PreferencesContextValue>(
    () => ({
      locale,
      dir,
      setLocale,
      theme,
      resolvedTheme,
      setTheme,
      fontScale,
      setFontScale,
      resetFontScale,
      t,
      formatNumber,
      formatDateTime,
    }),
    [
      locale,
      dir,
      setLocale,
      theme,
      resolvedTheme,
      setTheme,
      fontScale,
      setFontScale,
      resetFontScale,
      t,
      formatNumber,
      formatDateTime,
    ]
  );

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
};

export function usePreferences(): PreferencesContextValue {
  const ctx = useContext(PreferencesContext);
  if (!ctx) {
    throw new Error('usePreferences must be used within a PreferencesProvider');
  }
  return ctx;
}
