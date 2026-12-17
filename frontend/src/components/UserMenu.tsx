import React, { useEffect, useRef, useState } from 'react';
import {
  Check,
  ChevronDown,
  Fingerprint,
  Globe,
  Lock,
  LogIn,
  LogOut,
  Minus,
  Monitor,
  Moon,
  Plus,
  RotateCcw,
  Sun,
  User,
} from 'lucide-react';
import { usePreferences } from '../contexts/PreferencesContext';
import {
  FONT_SCALE_MAX,
  FONT_SCALE_MIN,
  FONT_SCALE_PRESETS,
  FONT_SCALE_STEP,
  SUPPORTED_LOCALES,
  getLocaleDescriptor,
  type ThemePreference,
} from '../i18n/types';
import type { AuthUser, TransientPermissions } from '../types/api';

interface UserMenuProps {
  authenticated: boolean;
  keycloakConfigured: boolean;
  user: AuthUser | null;
  permissions: TransientPermissions | null;
  orderManagerRole: string;
  adminRole?: string;
  biometricSupported?: boolean;
  biometricEnrolled?: boolean;
  onEnableBiometrics?: () => void;
  onDisableBiometrics?: () => void;
  onLockWithBiometrics?: () => void;
  onLogin: () => void;
  onLogout: () => void;
}

export const UserMenu: React.FC<UserMenuProps> = ({
  authenticated,
  keycloakConfigured,
  user,
  permissions,
  orderManagerRole,
  adminRole = 'pac-admin',
  biometricSupported = false,
  biometricEnrolled = false,
  onEnableBiometrics,
  onDisableBiometrics,
  onLockWithBiometrics,
  onLogin,
  onLogout,
}) => {
  const {
    locale,
    setLocale,
    theme,
    setTheme,
    fontScale,
    setFontScale,
    resetFontScale,
    t,
    formatNumber,
  } = usePreferences();

  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const currentLocale = getLocaleDescriptor(locale);
  const displayName = authenticated
    ? user?.preferred_username || user?.name || user?.email || t('auth.signedInAs')
    : currentLocale.shortCode;
  const scalePercent = Math.round(fontScale * 100);

  const themeOptions: {
    value: ThemePreference;
    label: string;
    Icon: React.ComponentType<{ className?: string }>;
  }[] = [
    { value: 'light', label: t('userMenu.themeLight'), Icon: Sun },
    { value: 'dark', label: t('userMenu.themeDark'), Icon: Moon },
    { value: 'system', label: t('userMenu.themeSystem'), Icon: Monitor },
  ];

  return (
    <div ref={containerRef} className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={t('userMenu.buttonLabel')}
        className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] px-3 py-2 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#101b27] dark:hover:border-cyan-400/40 transition-colors whitespace-nowrap shrink-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-600 dark:focus-visible:outline-cyan-400"
      >
        <User className="h-3.5 w-3.5 text-slate-500 dark:text-cyan-400 shrink-0" aria-hidden="true" />
        <span className="max-w-32 truncate">{displayName}</span>
        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
          {currentLocale.shortCode}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 text-slate-400 transition-transform duration-150 ${
            open ? 'rotate-180' : ''
          }`}
          aria-hidden="true"
        />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute end-0 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 dark:border-[#1c3042] bg-white dark:bg-[#0b121b] shadow-xl z-50 text-start divide-y divide-slate-100 dark:divide-[#1a2b3c]"
        >
          {/* User / Session Identity */}
          <div className="px-4 py-3 space-y-0.5">
            <div className="text-xs font-semibold text-[#070c12] dark:text-white truncate">
              {authenticated
                ? user?.name || user?.preferred_username || user?.email || t('auth.signedInAs')
                : t('auth.guestSession')}
            </div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
              {authenticated
                ? [
                    user?.email && user.email !== user.preferred_username ? user.email : null,
                    permissions?.orderManagerOperator
                      ? t('auth.operatorRole', { role: orderManagerRole })
                      : null,
                    permissions?.pacAdmin ? t('auth.adminRole', { role: adminRole }) : null,
                  ]
                    .filter(Boolean)
                    .join(' · ') || t('auth.signedInAs')
                : t('auth.guestSubtitle')}
            </div>
          </div>

          {/* Language Selector */}
          <div className="px-4 py-3 space-y-2">
            <div className="flex items-center justify-between text-xs font-medium text-slate-700 dark:text-slate-200">
              <span className="inline-flex items-center gap-1.5">
                <Globe className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
                {t('userMenu.language')}
              </span>
              <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                {currentLocale.dir.toUpperCase()}
              </span>
            </div>
            <div className="space-y-1">
              {SUPPORTED_LOCALES.map((loc) => {
                const active = loc.code === locale;
                return (
                  <button
                    key={loc.code}
                    type="button"
                    role="menuitemradio"
                    aria-checked={active}
                    onClick={() => setLocale(loc.code)}
                    className={`w-full flex items-center justify-between rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                      active
                        ? 'bg-slate-100 dark:bg-[#111e2b] font-semibold text-[#070c12] dark:text-white border border-slate-200 dark:border-cyan-400/30'
                        : 'text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#101b27]'
                    }`}
                  >
                    <span className="flex items-center gap-2 truncate">
                      <span>{loc.nativeName}</span>
                      <span className="font-mono text-[11px] text-slate-400 dark:text-slate-400">
                        {loc.code}
                      </span>
                    </span>
                    <span className="flex items-center gap-2 shrink-0">
                      <span className="font-mono text-[10px] text-slate-400 dark:text-slate-400">
                        {loc.dir === 'rtl' ? t('userMenu.rtlTag') : t('userMenu.ltrTag')}
                      </span>
                      {active && (
                        <Check
                          className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400"
                          aria-hidden="true"
                        />
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Theme Selector (Light / Dark / System Default) */}
          <div className="px-4 py-3 space-y-2">
            <div className="text-xs font-medium text-slate-700 dark:text-slate-200">
              {t('userMenu.theme')}
            </div>
            <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
              {themeOptions.map(({ value, label, Icon }) => {
                const active = theme === value;
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setTheme(value)}
                    className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                      active
                        ? 'bg-white dark:bg-[#132232] text-[#070c12] dark:text-white shadow-xs dark:border dark:border-cyan-400/30'
                        : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span className="truncate">{label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Reactive Font Scaling */}
          <div className="px-4 py-3 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-slate-700 dark:text-slate-200">
                {t('userMenu.fontScale')}
              </span>
              <div className="flex items-center gap-2">
                <span className="font-mono tabular-nums text-[#070c12] dark:text-white font-semibold">
                  {formatNumber(scalePercent)}%
                </span>
                {Math.abs(fontScale - 1) > 0.001 && (
                  <button
                    type="button"
                    onClick={resetFontScale}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-700 dark:text-cyan-300 hover:underline whitespace-nowrap"
                  >
                    <RotateCcw className="h-3 w-3" aria-hidden="true" />
                    {t('userMenu.fontReset')}
                  </button>
                )}
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setFontScale(fontScale - FONT_SCALE_STEP)}
                disabled={fontScale <= FONT_SCALE_MIN + 0.001}
                aria-label={t('userMenu.decreaseFont')}
                className="inline-flex items-center justify-center rounded-md border border-slate-200 dark:border-[#1f3448] bg-white dark:bg-[#101b27] p-1.5 text-slate-700 dark:text-white hover:bg-slate-50 dark:hover:bg-[#162636] disabled:opacity-40 transition-colors"
              >
                <Minus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>

              <div className="grid flex-1 grid-cols-4 gap-1 rounded-lg bg-slate-100 dark:bg-[#070d14] p-1 border border-transparent dark:border-[#1a2b3c]">
                {FONT_SCALE_PRESETS.map((preset) => {
                  const isActive = Math.abs(fontScale - preset) < 0.015;
                  return (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setFontScale(preset)}
                      className={`rounded-md py-1 text-[11px] font-mono tabular-nums transition-colors ${
                        isActive
                          ? 'bg-white dark:bg-[#132232] font-semibold text-[#070c12] dark:text-white shadow-xs'
                          : 'text-slate-600 dark:text-slate-400 hover:text-[#070c12] dark:hover:text-white'
                      }`}
                    >
                      {Math.round(preset * 100)}%
                    </button>
                  );
                })}
              </div>

              <button
                type="button"
                onClick={() => setFontScale(fontScale + FONT_SCALE_STEP)}
                disabled={fontScale >= FONT_SCALE_MAX - 0.001}
                aria-label={t('userMenu.increaseFont')}
                className="inline-flex items-center justify-center rounded-md border border-slate-200 dark:border-[#1f3448] bg-white dark:bg-[#101b27] p-1.5 text-slate-700 dark:text-white hover:bg-slate-50 dark:hover:bg-[#162636] disabled:opacity-40 transition-colors"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>

          {/* Native Biometric Unlock & Lock Controls (Capacitor Wrapper Only) */}
          {authenticated && biometricSupported && (
            <div className="px-4 py-3 space-y-2">
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-200">
                  <Fingerprint className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
                  {t('bio.menuLabel')}
                </span>
                <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                  {biometricEnrolled ? t('bio.menuEnabled') : t('bio.menuDisabled')}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {biometricEnrolled ? (
                  <>
                    {onLockWithBiometrics && (
                      <button
                        type="button"
                        onClick={() => {
                          setOpen(false);
                          onLockWithBiometrics();
                        }}
                        className="flex-1 min-h-[40px] inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#101b27] px-3 py-1.5 text-xs font-medium text-[#070c12] dark:text-white hover:bg-slate-50 dark:hover:bg-[#162636] transition-colors whitespace-nowrap"
                      >
                        <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        {t('bio.menuLockNow')}
                      </button>
                    )}
                    {onDisableBiometrics && (
                      <button
                        type="button"
                        onClick={() => {
                          setOpen(false);
                          onDisableBiometrics();
                        }}
                        className="min-h-[40px] inline-flex items-center justify-center rounded-lg border border-red-300 dark:border-red-900/70 bg-red-50 dark:bg-red-950/40 px-3 py-1.5 text-xs font-medium text-red-700 dark:text-red-300 hover:bg-red-100 dark:hover:bg-red-900/50 transition-colors whitespace-nowrap"
                      >
                        {t('bio.menuDisableAction')}
                      </button>
                    )}
                  </>
                ) : (
                  onEnableBiometrics && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        onEnableBiometrics();
                      }}
                      className="w-full min-h-[40px] inline-flex items-center justify-center gap-1.5 rounded-lg border border-cyan-600 dark:border-cyan-400/50 bg-cyan-50 dark:bg-cyan-950/30 px-3 py-1.5 text-xs font-semibold text-cyan-800 dark:text-cyan-300 hover:bg-cyan-100 dark:hover:bg-cyan-900/40 transition-colors whitespace-nowrap"
                    >
                      <Fingerprint className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      {t('bio.menuEnableAction')}
                    </button>
                  )
                )}
              </div>
            </div>
          )}

          {/* Session Actions (Log Off / Sign In) */}
          {(authenticated || keycloakConfigured) && (
            <div className="px-4 py-3">
              {authenticated ? (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false);
                    onLogout();
                  }}
                  className="w-full min-h-[40px] inline-flex items-center justify-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-3.5 py-2 text-xs font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors whitespace-nowrap"
                >
                  <LogOut className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden="true" />
                  {t('nav.logOut')}
                </button>
              ) : (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false);
                    onLogin();
                  }}
                  className="w-full min-h-[40px] inline-flex items-center justify-center gap-2 rounded-lg bg-[#070c12] dark:bg-cyan-400 px-3.5 py-2 text-xs font-semibold text-white dark:text-[#050a0f] hover:bg-[#111c29] dark:hover:bg-cyan-300 transition-colors whitespace-nowrap"
                >
                  <LogIn className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden="true" />
                  {t('nav.signIn')}
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
