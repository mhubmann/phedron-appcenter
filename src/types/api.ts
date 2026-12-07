export type SimulationMode = 'fast' | 'normal';

export interface AreaProfile {
  id: number;
  code: string;
  name: string;
  locale: string;
  country_code: string;
  default_city: string;
  allowed_cities: string[];
  postal_code_patterns: string[];
  default_order_count: number;
  max_orders: number | null;
  existing_customer_ratio: number;
  default_mode: SimulationMode;
  min_concurrency: number;
  max_concurrency: number;
  default_concurrency: number;
}

export interface BusinessProfile {
  id: number;
  code: string;
  name: string;
  description: string;
  article_categories: string[];
  average_order_lines: number;
  outlier_exceed_percentage: number;
  max_outlier_order_lines: number;
}

export interface Article {
  id: number;
  sku: string;
  name: string;
  category: string;
  price: number;
  uom: string;
  pack_unit_no: string;
  active: boolean;
}

export interface Customer {
  id: number;
  external_customer_no: string;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  street: string;
  house_number: string;
  postal_code: string;
  city: string;
  country_code: string;
  area_profile_id: number;
  created_at: string;
}

export interface SimulationEventEntry {
  timestamp: string;
  shopper_id: number;
  customer_no: string;
  reservation_no: string | null;
  action: string;
  reason: string;
  detail: string;
}

export interface SimulationRun {
  id: string;
  area_profile_id: number;
  area_profile_name: string | null;
  business_profile_id: number | null;
  business_profile_name: string | null;
  mode: SimulationMode;
  concurrency: number;
  existing_customer_ratio: number;
  target_orders: number;
  average_order_lines: number;
  outlier_exceed_percentage: number;
  completed_orders: number;
  failed_orders: number;
  aborted_orders: number;
  new_customers_created: number;
  existing_customers_reused: number;
  timeslot_adjustments: number;
  triggered_by: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  event_log: SimulationEventEntry[];
  started_at: string;
  finished_at: string | null;
}

export interface SimulationStartRequest {
  area_profile_id: number;
  business_profile_id?: number;
  target_orders: number;
  existing_customer_ratio: number;
  concurrency: number;
  mode: SimulationMode;
}

export interface AuthUser {
  sub: string;
  preferred_username?: string;
  name?: string;
  email?: string;
}

export interface TransientPermissions {
  orderManagerOperator: boolean;
  roles: string[];
  groups: string[];
}
