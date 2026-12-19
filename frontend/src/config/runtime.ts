import { Capacitor } from '@capacitor/core';

export interface RuntimeEnv {
  KEYCLOAK_URL: string;
  KEYCLOAK_REALM: string;
  KEYCLOAK_CLIENT_ID: string;
  ORDER_MANAGER_RESOURCE_ID: string;
  ORDER_MANAGER_ROLE: string;
  ADMIN_ROLE: string;
  SESSION_IDLE_TIMEOUT_SECONDS: number;
  API_BASE_URL: string;
  NATIVE_REDIRECT_URI: string;
  KEYCLOAK_OFFLINE_ACCESS: boolean;
  OTEL_ENABLED: boolean;
  OTEL_SERVICE_NAME: string;
  OTEL_SAMPLE_RATE: number;
}

declare global {
  interface Window {
    __ENV__?: Partial<{
      KEYCLOAK_URL: string;
      KEYCLOAK_REALM: string;
      KEYCLOAK_CLIENT_ID: string;
      ORDER_MANAGER_RESOURCE_ID: string;
      ORDER_MANAGER_ROLE: string;
      ADMIN_ROLE: string;
      SESSION_IDLE_TIMEOUT_SECONDS: string | number;
      API_BASE_URL: string;
      NATIVE_REDIRECT_URI: string;
      KEYCLOAK_OFFLINE_ACCESS: string | boolean;
      OTEL_ENABLED: string | boolean;
      OTEL_SERVICE_NAME: string;
      OTEL_SAMPLE_RATE: string | number;
    }>;
  }
}

function parseOptionalBool(value: unknown, fallback: boolean): boolean {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'string') {
    const norm = value.trim().toLowerCase();
    if (norm === 'true' || norm === '1' || norm === 'yes') return true;
    if (norm === 'false' || norm === '0' || norm === 'no') return false;
  }
  return fallback;
}

function parseSampleRate(value: unknown, fallback: number): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(1, num));
}

export function getRuntimeConfig(): RuntimeEnv {
  const winEnv = typeof window !== 'undefined' && window.__ENV__ ? window.__ENV__ : {};
  const rawTimeout = Number(
    winEnv.SESSION_IDLE_TIMEOUT_SECONDS ?? import.meta.env.VITE_SESSION_IDLE_TIMEOUT_SECONDS ?? 900
  );
  const isNative = Capacitor.isNativePlatform();

  return {
    KEYCLOAK_URL: (winEnv.KEYCLOAK_URL || import.meta.env.VITE_KEYCLOAK_URL || '').replace(/\/+$/, ''),
    KEYCLOAK_REALM: winEnv.KEYCLOAK_REALM || import.meta.env.VITE_KEYCLOAK_REALM || '',
    KEYCLOAK_CLIENT_ID: winEnv.KEYCLOAK_CLIENT_ID || import.meta.env.VITE_KEYCLOAK_CLIENT_ID || '',
    ORDER_MANAGER_RESOURCE_ID:
      winEnv.ORDER_MANAGER_RESOURCE_ID || import.meta.env.VITE_ORDER_MANAGER_RESOURCE_ID || 'order-manager',
    ORDER_MANAGER_ROLE:
      winEnv.ORDER_MANAGER_ROLE || import.meta.env.VITE_ORDER_MANAGER_ROLE || 'operator',
    ADMIN_ROLE:
      winEnv.ADMIN_ROLE || import.meta.env.VITE_ADMIN_ROLE || 'pac-admin',
    SESSION_IDLE_TIMEOUT_SECONDS: Number.isFinite(rawTimeout) && rawTimeout >= 30 ? rawTimeout : 900,
    API_BASE_URL: (winEnv.API_BASE_URL || import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, ''),
    NATIVE_REDIRECT_URI:
      winEnv.NATIVE_REDIRECT_URI ||
      import.meta.env.VITE_NATIVE_REDIRECT_URI ||
      'com.phedron.orderhub://oauth2redirect',
    KEYCLOAK_OFFLINE_ACCESS: parseOptionalBool(
      winEnv.KEYCLOAK_OFFLINE_ACCESS ?? import.meta.env.VITE_KEYCLOAK_OFFLINE_ACCESS,
      isNative
    ),
    OTEL_ENABLED: parseOptionalBool(
      winEnv.OTEL_ENABLED ?? import.meta.env.VITE_OTEL_ENABLED,
      false
    ),
    OTEL_SERVICE_NAME:
      winEnv.OTEL_SERVICE_NAME || import.meta.env.VITE_OTEL_SERVICE_NAME || 'phedron-frontend',
    OTEL_SAMPLE_RATE: parseSampleRate(
      winEnv.OTEL_SAMPLE_RATE ?? import.meta.env.VITE_OTEL_SAMPLE_RATE,
      1.0
    ),
  };
}

export function isKeycloakConfigured(cfg: RuntimeEnv = getRuntimeConfig()): boolean {
  return Boolean(cfg.KEYCLOAK_URL && cfg.KEYCLOAK_REALM && cfg.KEYCLOAK_CLIENT_ID);
}
