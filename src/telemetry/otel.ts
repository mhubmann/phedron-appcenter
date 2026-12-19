import { getCurrentAccessToken } from '../auth/keycloak';
import { getRuntimeConfig } from '../config/runtime';
import {
  deleteSpanEntries,
  enqueueSpan,
  peekSpanBatch,
  type OtlpAttribute,
  type OtlpSpan,
} from './offlineQueue';

const TELEMETRY_INGEST_PATH = '/api/telemetry/v1/traces';
const FLUSH_INTERVAL_MS = 15_000;
const MAX_BATCH_SPANS = 50;
const MAX_ATTRS_PER_SPAN = 32;
const MAX_ATTR_VALUE_LEN = 256;
const MAX_SPAN_NAME_LEN = 160;
const SENSITIVE_ATTR_RE =
  /(authorization|cookie|token|secret|password|passwd|api[-_]?key|credential|email|phone|address|ssn|jwt|bearer|session[-_]?id)/i;

type SpanAttrValue = string | number | boolean | null | undefined;

export interface ClientSpanHandle {
  traceId: string;
  spanId: string;
  sampled: boolean;
  traceparent: string;
  setAttribute: (key: string, value: SpanAttrValue) => void;
  recordError: (message: string) => void;
  end: (status?: 'ok' | 'error', statusMessage?: string) => void;
}

const NOOP_HANDLE: ClientSpanHandle = {
  traceId: '',
  spanId: '',
  sampled: false,
  traceparent: '',
  setAttribute: () => undefined,
  recordError: () => undefined,
  end: () => undefined,
};

let initialized = false;
let flushInFlight = false;
let flushTimer: number | null = null;

function randomHex(byteCount: number): string {
  const bytes = new Uint8Array(byteCount);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < byteCount; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  // Ensure IDs are never all zeros per W3C Trace Context spec
  if (bytes.every((b) => b === 0)) {
    bytes[byteCount - 1] = 1;
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

function nowUnixNano(): string {
  const ms = Date.now();
  return `${Math.trunc(ms)}000000`;
}

function sampleDecision(sampleRate: number): boolean {
  if (sampleRate >= 1) return true;
  if (sampleRate <= 0) return false;
  return Math.random() < sampleRate;
}

function sanitizeAttributeEntry(key: string, value: SpanAttrValue): OtlpAttribute | null {
  if (value === null || value === undefined) return null;
  const cleanKey = key.trim().slice(0, 64);
  if (!cleanKey || SENSITIVE_ATTR_RE.test(cleanKey)) return null;

  if (typeof value === 'boolean') {
    return { key: cleanKey, value: { boolValue: value } };
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
    if (Number.isInteger(value)) {
      return { key: cleanKey, value: { intValue: String(value) } };
    }
    return { key: cleanKey, value: { doubleValue: value } };
  }
  return { key: cleanKey, value: { stringValue: String(value).slice(0, MAX_ATTR_VALUE_LEN) } };
}

/**
 * Only attach W3C `traceparent` header to relative `/api/*` paths or the exact configured
 * `API_BASE_URL` origin — never to Keycloak or third-party hosts (prevents CORS preflight failures
 * and trace leakage).
 */
export function shouldPropagateTraceHeader(targetUrl: string): boolean {
  const trimmed = targetUrl.trim();
  if (!trimmed) return false;

  const { API_BASE_URL } = getRuntimeConfig();
  if (trimmed.startsWith('/api/')) {
    return !trimmed.startsWith(TELEMETRY_INGEST_PATH);
  }
  if (!API_BASE_URL) return false;

  try {
    const base = new URL(
      API_BASE_URL,
      typeof window !== 'undefined' ? window.location.origin : undefined
    );
    const target = new URL(trimmed, base.origin);
    if (target.origin !== base.origin) return false;
    const basePath = base.pathname.replace(/\/+$/, '');
    const relativePath =
      basePath && target.pathname.startsWith(basePath)
        ? target.pathname.slice(basePath.length)
        : target.pathname;
    if (relativePath.startsWith(TELEMETRY_INGEST_PATH)) return false;
    return relativePath.startsWith('/api/');
  } catch {
    return false;
  }
}

export function parameterizeApiRoute(rawPath: string): string {
  const pathOnly = rawPath.split('?')[0] || '/';
  return pathOnly
    .replace(/\/api\/customers\/[^/]+/g, '/api/customers/:customerNo')
    .replace(/\/api\/simulations\/[^/]+\/cancel/g, '/api/simulations/:runId/cancel')
    .replace(/\/api\/simulations\/(?!start(?:\/|$))[^/]+/g, '/api/simulations/:runId');
}

export function startClientSpan(
  name: string,
  options?: {
    kind?: number;
    attributes?: Record<string, SpanAttrValue>;
    routePath?: string;
  }
): ClientSpanHandle {
  const cfg = getRuntimeConfig();
  if (!cfg.OTEL_ENABLED) {
    return NOOP_HANDLE;
  }
  if (options?.routePath && options.routePath.startsWith(TELEMETRY_INGEST_PATH)) {
    return NOOP_HANDLE;
  }

  const sampled = sampleDecision(cfg.OTEL_SAMPLE_RATE);
  if (!sampled) {
    return NOOP_HANDLE;
  }

  const traceId = randomHex(16);
  const spanId = randomHex(8);
  const traceparent = `00-${traceId}-${spanId}-01`;
  const startTimeUnixNano = nowUnixNano();
  const attrMap = new Map<string, OtlpAttribute>();
  let ended = false;
  let recordedError: string | undefined;

  const setAttribute = (key: string, value: SpanAttrValue) => {
    if (ended || attrMap.size >= MAX_ATTRS_PER_SPAN) return;
    const sanitized = sanitizeAttributeEntry(key, value);
    if (sanitized) {
      attrMap.set(sanitized.key, sanitized);
    }
  };

  if (options?.attributes) {
    for (const [k, v] of Object.entries(options.attributes)) {
      setAttribute(k, v);
    }
  }

  const recordError = (message: string) => {
    if (ended) return;
    recordedError = message.slice(0, MAX_ATTR_VALUE_LEN);
  };

  const end = (status: 'ok' | 'error' = 'ok', statusMessage?: string) => {
    if (ended) return;
    ended = true;

    const endTimeUnixNano = nowUnixNano();
    const finalMessage = (statusMessage ?? recordedError)?.slice(0, MAX_ATTR_VALUE_LEN);
    const span: OtlpSpan = {
      traceId,
      spanId,
      name: name.trim().slice(0, MAX_SPAN_NAME_LEN) || 'client.operation',
      kind: options?.kind ?? 3, // SPAN_KIND_CLIENT
      startTimeUnixNano,
      endTimeUnixNano,
      attributes: Array.from(attrMap.values()),
      status: {
        code: status === 'error' ? 2 : 1,
        ...(finalMessage ? { message: finalMessage } : {}),
      },
    };

    void enqueueSpan(span).then(() => {
      if (typeof navigator === 'undefined' || navigator.onLine !== false) {
        void flushTelemetryQueue();
      }
    });
  };

  return {
    traceId,
    spanId,
    sampled: true,
    traceparent,
    setAttribute,
    recordError,
    end,
  };
}

export async function flushTelemetryQueue(options?: { keepalive?: boolean }): Promise<void> {
  const cfg = getRuntimeConfig();
  if (!cfg.OTEL_ENABLED || !cfg.API_BASE_URL) return;
  if (flushInFlight) return;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return;

  // Read-only token lookup avoids interactive redirects or refresh loops during background flushes.
  const token = getCurrentAccessToken();
  if (!token) return;

  flushInFlight = true;
  try {
    const batch = await peekSpanBatch(MAX_BATCH_SPANS);
    if (batch.length === 0) return;

    const payload = {
      resourceSpans: [
        {
          resource: {
            attributes: [
              {
                key: 'service.name',
                value: { stringValue: cfg.OTEL_SERVICE_NAME || 'phedron-frontend' },
              },
            ],
          },
          scopeSpans: [
            {
              scope: { name: 'phedron.web', version: '1.0.0' },
              spans: batch.map((entry) => entry.span),
            },
          ],
        },
      ],
    };

    const response = await fetch(`${cfg.API_BASE_URL}${TELEMETRY_INGEST_PATH}`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
      keepalive: Boolean(options?.keepalive),
    });

    if (response.ok || response.status === 400 || response.status === 413) {
      await deleteSpanEntries(batch.map((entry) => entry.id));
    }
    // Retain queued spans on 401/429/5xx/503 so they flush cleanly when auth or collector recovers.
  } catch {
    // Offline or transient transport error: keep spans queued in IndexedDB.
  } finally {
    flushInFlight = false;
  }
}

export function initBrowserTelemetry(): void {
  if (initialized || typeof window === 'undefined') return;
  initialized = true;

  const cfg = getRuntimeConfig();
  if (!cfg.OTEL_ENABLED) return;

  window.addEventListener('online', () => {
    void flushTelemetryQueue();
  });

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      void flushTelemetryQueue({ keepalive: true });
    } else if (document.visibilityState === 'visible') {
      void flushTelemetryQueue();
    }
  });

  flushTimer = window.setInterval(() => {
    void flushTelemetryQueue();
  }, FLUSH_INTERVAL_MS);

  void flushTelemetryQueue();
}

export function teardownBrowserTelemetryForTest(): void {
  if (flushTimer !== null && typeof window !== 'undefined') {
    window.clearInterval(flushTimer);
    flushTimer = null;
  }
  initialized = false;
  flushInFlight = false;
}
