import { getRuntimeConfig } from '../config/runtime';

export type BackendConnectionState = 'unknown' | 'connected' | 'disconnected';

export interface ConnectionSnapshot {
  browserOnline: boolean;
  backendState: BackendConnectionState;
  lastError: string | null;
  checking: boolean;
}

type Listener = () => void;

const listeners = new Set<Listener>();
let windowListenersAttached = false;

let snapshot: ConnectionSnapshot = {
  browserOnline: typeof navigator !== 'undefined' ? navigator.onLine : true,
  backendState: 'unknown',
  lastError: null,
  checking: false,
};

function emit(): void {
  listeners.forEach((listener) => listener());
}

function updateSnapshot(patch: Partial<ConnectionSnapshot>): void {
  const next: ConnectionSnapshot = { ...snapshot, ...patch };
  if (
    next.browserOnline === snapshot.browserOnline &&
    next.backendState === snapshot.backendState &&
    next.lastError === snapshot.lastError &&
    next.checking === snapshot.checking
  ) {
    return;
  }
  snapshot = next;
  emit();
}

function ensureWindowListeners(): void {
  if (windowListenersAttached || typeof window === 'undefined') return;
  windowListenersAttached = true;

  window.addEventListener('online', () => {
    updateSnapshot({ browserOnline: true });
    if (snapshot.backendState === 'disconnected' && getRuntimeConfig().API_BASE_URL) {
      void checkBackendHealth();
    }
  });

  window.addEventListener('offline', () => {
    updateSnapshot({ browserOnline: false });
  });
}

export function subscribeConnectionStatus(listener: Listener): () => void {
  ensureWindowListeners();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getConnectionSnapshot(): ConnectionSnapshot {
  ensureWindowListeners();
  return snapshot;
}

export function isDisconnectionStatus(status: number): boolean {
  return status === 0 || status === 502 || status === 503 || status === 504;
}

export function reportBackendConnected(): void {
  updateSnapshot({
    browserOnline: typeof navigator !== 'undefined' ? navigator.onLine : true,
    backendState: 'connected',
    lastError: null,
  });
}

export function reportBackendDisconnected(reason?: string): void {
  updateSnapshot({
    browserOnline: typeof navigator !== 'undefined' ? navigator.onLine : true,
    backendState: 'disconnected',
    lastError: reason?.trim() || null,
  });
}

let healthProbeInFlight: Promise<boolean> | null = null;

export async function checkBackendHealth(timeoutMs = 5000): Promise<boolean> {
  const { API_BASE_URL } = getRuntimeConfig();
  const isOnline = typeof navigator !== 'undefined' ? navigator.onLine : true;

  if (!isOnline) {
    updateSnapshot({ browserOnline: false, checking: false });
    return false;
  }

  if (!API_BASE_URL) {
    updateSnapshot({ browserOnline: true, checking: false });
    return true;
  }

  if (healthProbeInFlight) return healthProbeInFlight;

  updateSnapshot({ browserOnline: true, checking: true });

  healthProbeInFlight = (async () => {
    const controller = new AbortController();
    const timer =
      typeof window !== 'undefined'
        ? window.setTimeout(() => controller.abort(), timeoutMs)
        : null;

    try {
      const response = await fetch(`${API_BASE_URL}/health`, {
        method: 'GET',
        cache: 'no-store',
        signal: controller.signal,
      });

      if (isDisconnectionStatus(response.status)) {
        updateSnapshot({
          browserOnline: true,
          backendState: 'disconnected',
          lastError: `HTTP ${response.status}`,
          checking: false,
        });
        return false;
      }

      updateSnapshot({
        browserOnline: true,
        backendState: 'connected',
        lastError: null,
        checking: false,
      });
      return true;
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Network error';
      updateSnapshot({
        browserOnline: typeof navigator !== 'undefined' ? navigator.onLine : true,
        backendState: 'disconnected',
        lastError: message,
        checking: false,
      });
      return false;
    } finally {
      if (timer !== null && typeof window !== 'undefined') {
        window.clearTimeout(timer);
      }
      healthProbeInFlight = null;
    }
  })();

  return healthProbeInFlight;
}
