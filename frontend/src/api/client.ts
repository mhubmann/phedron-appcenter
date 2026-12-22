import { ensureValidAccessToken } from '../auth/keycloak';
import { getRuntimeConfig } from '../config/runtime';
import {
  parameterizeApiRoute,
  shouldPropagateTraceHeader,
  startClientSpan,
} from '../telemetry/otel';
import { parseAuthBlockReason, reportAuthAccessEvent, type AuthBlockReason } from '../utils/authAccess';
import {
  isDisconnectionStatus,
  reportBackendConnected,
  reportBackendDisconnected,
} from '../utils/connectionStatus';
import type {
  AdminDbInitRequest,
  AdminDbInitResult,
  AdminDbReorgResult,
  AdminDbStatus,
  AreaProfile,
  Article,
  BusinessProfile,
  Customer,
  CustomerCreateRequest,
  SimulationRun,
  SimulationStartRequest,
} from '../types/api';

export class ApiError extends Error {
  status: number;
  blockReason: AuthBlockReason | null;
  constructor(status: number, message: string, blockReason: AuthBlockReason | null = null) {
    super(message);
    this.status = status;
    this.blockReason = blockReason;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const { API_BASE_URL } = getRuntimeConfig();
  if (!API_BASE_URL) {
    throw new ApiError(0, 'API_BASE_URL is not configured in runtime environment.');
  }

  const method = (init?.method || 'GET').toUpperCase();
  const routeTemplate = parameterizeApiRoute(path);
  const fullUrl = `${API_BASE_URL}${path}`;
  const isOnline = typeof navigator === 'undefined' ? true : navigator.onLine !== false;

  const span = startClientSpan(`${method} ${routeTemplate}`, {
    kind: 3, // SPAN_KIND_CLIENT
    routePath: routeTemplate,
    attributes: {
      'http.request.method': method,
      'url.path': routeTemplate,
      'network.online': isOnline,
    },
  });

  try {
    const token = await ensureValidAccessToken();
    const headers = new Headers(init?.headers || {});
    headers.set('Accept', 'application/json');
    if (init?.body) {
      headers.set('Content-Type', 'application/json');
    }
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    if (span.traceparent && shouldPropagateTraceHeader(fullUrl)) {
      headers.set('traceparent', span.traceparent);
    }

    const response = await fetch(fullUrl, {
      ...init,
      headers,
    });

    span.setAttribute('http.response.status_code', response.status);
    const serverTraceId = response.headers.get('X-Trace-Id');
    if (serverTraceId) {
      span.setAttribute('phedron.trace_id', serverTraceId);
    }

    if (isDisconnectionStatus(response.status)) {
      reportBackendDisconnected(`HTTP ${response.status}`);
    } else {
      reportBackendConnected();
    }

    if (!response.ok) {
      const text = await response.text();
      const message = text || `HTTP ${response.status}`;
      const blockReason = parseAuthBlockReason(response.headers.get('X-Auth-Block-Reason'));
      if (response.status === 401) {
        reportAuthAccessEvent({ type: 'unauthorized', status: 401, message });
      } else if (response.status === 403 && blockReason !== null) {
        reportAuthAccessEvent({ type: 'blocked', status: 403, reason: blockReason, message });
      }
      span.end('error', `HTTP ${response.status}`);
      throw new ApiError(response.status, message, blockReason);
    }

    span.end('ok');
    return (await response.json()) as T;
  } catch (err) {
    if (!(err instanceof ApiError)) {
      const message = err instanceof Error ? err.message : 'Network error';
      reportBackendDisconnected(message);
      span.recordError(message);
      span.end('error', message);
    }
    throw err;
  }
}

export const apiClient = {
  getAreaProfiles: () => apiFetch<AreaProfile[]>('/api/area-profiles'),
  getBusinessProfiles: () => apiFetch<BusinessProfile[]>('/api/business-profiles'),
  getArticles: () => apiFetch<Article[]>('/api/articles'),
  getCustomers: (areaProfileId?: number) =>
    apiFetch<Customer[]>(
      areaProfileId ? `/api/customers?area_profile_id=${areaProfileId}` : '/api/customers'
    ),
  getCustomerByNo: (customerNo: string) =>
    apiFetch<Customer>(`/api/customers/${encodeURIComponent(customerNo)}`),
  createCustomer: (payload: CustomerCreateRequest) =>
    apiFetch<Customer>('/api/customers', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSimulations: () => apiFetch<SimulationRun[]>('/api/simulations'),
  getSimulation: (runId: string) => apiFetch<SimulationRun>(`/api/simulations/${runId}`),
  startSimulation: (payload: SimulationStartRequest) =>
    apiFetch<SimulationRun>('/api/simulations/start', {
      method: 'POST',
      headers: payload.idempotency_key
        ? { 'X-Idempotency-Key': payload.idempotency_key }
        : undefined,
      body: JSON.stringify(payload),
    }),
  cancelSimulation: (runId: string) =>
    apiFetch<{ status: string }>(`/api/simulations/${runId}/cancel`, {
      method: 'POST',
    }),
  getAdminDbStatus: (retentionDays = 30) =>
    apiFetch<AdminDbStatus>(`/api/admin/db/status?retention_days=${encodeURIComponent(retentionDays)}`),
  initializeAdminDb: (payload: AdminDbInitRequest) =>
    apiFetch<AdminDbInitResult>('/api/admin/db/init', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reorganizeAdminDb: (retentionDays: number) =>
    apiFetch<AdminDbReorgResult>('/api/admin/db/reorg', {
      method: 'POST',
      body: JSON.stringify({ retention_days: retentionDays }),
    }),
};
