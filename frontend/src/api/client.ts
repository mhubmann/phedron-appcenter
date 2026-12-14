import { ensureValidAccessToken } from '../auth/keycloak';
import { getRuntimeConfig } from '../config/runtime';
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
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const { API_BASE_URL } = getRuntimeConfig();
  if (!API_BASE_URL) {
    throw new ApiError(0, 'API_BASE_URL is not configured in runtime environment.');
  }

  const token = await ensureValidAccessToken();
  const headers = new Headers(init?.headers || {});
  headers.set('Accept', 'application/json');
  if (init?.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(response.status, text || `HTTP ${response.status}`);
  }

  return (await response.json()) as T;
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
