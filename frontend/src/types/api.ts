export type SimulationMode = 'fast' | 'normal' | 'slow';

export interface AllowedCity {
  name: string;
  postal_code_patterns: string[];
}

export interface AreaProfile {
  id: number;
  code: string;
  name: string;
  locale: string;
  country_code: string;
  default_city: string;
  allowed_cities: AllowedCity[];
  postal_code_patterns: string[];
  default_order_count: number;
  max_orders: number | null;
  existing_customer_ratio: number;
  default_mode: SimulationMode;
  min_concurrency: number;
  max_concurrency: number;
  default_concurrency: number;
}

export type TemperatureClass =
  | 'AMBIENT'
  | 'CHILLED'
  | 'FROZEN'
  | 'CONTROLLED_ROOM'
  | 'DEEP_FROZEN';

export interface TemperatureContribution {
  temperature_class: TemperatureClass;
  contribution_factor: number;
}

export type IsicDivisionName =
  | 'ISIC_DIVISION_NAME_UNSPECIFIED'
  | 'RETAIL'
  | 'WHOLESALE';

export type ChannelType =
  | 'CHANNEL_TYPE_UNSPECIFIED'
  | 'B2B'
  | 'B2C'
  | 'OMNI';

export interface ProfileType {
  isic_division_name: IsicDivisionName;
  isic_division_code: number;
  isic_subdivision_name: string;
  isic_subdivision_code: number;
  channel_type: ChannelType;
}

export interface BusinessProfile {
  id: number;
  code: string;
  name: string;
  description: string;
  profile_type?: ProfileType;
  article_categories: string[];
  average_order_lines: number;
  outlier_exceed_percentage: number;
  max_outlier_order_lines: number;
  config_version?: string;
  temperature_contribution: TemperatureContribution[];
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
  temperature_class: TemperatureClass;
}

export type CustomerType = 'PRIVATE' | 'BUSINESS' | 'GOVERNMENTAL';

export type CustomerClassification =
  | 'AX'
  | 'AY'
  | 'AZ'
  | 'BX'
  | 'BY'
  | 'BZ'
  | 'CX'
  | 'CY'
  | 'CZ';

export interface GeoLocation {
  latitude: number;
  longitude: number;
}

export interface CustomerAddress {
  firstName: string;
  lastName?: string | null;
  street: string;
  houseNo: string;
  postalCode: string;
  placeName: string;
  country: string;
  geoLocation?: GeoLocation | null;
  addressDetail?: string | null;
  instructions?: string | null;
}

export interface Customer {
  id: number;
  customerNo: string;
  customerType: CustomerType;
  customerClassification: CustomerClassification;
  regionProfile?: string[] | null;
  customerAddresses: CustomerAddress[];
  areaProfileId: number;
  email: string;
  phone: string;
  createdAt: string;
}

export interface CustomerCreateRequest {
  customerNo: string;
  customerType: CustomerType;
  customerClassification: CustomerClassification;
  regionProfile?: string[];
  customerAddresses?: CustomerAddress[];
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
  created_at: string;
  created_by: string;
  article_categories?: string[];
  temperature_contribution?: TemperatureContribution[];
  queue_position?: number | null;
  collision_policy?: CollisionPolicy | null;
  deduplicated?: boolean;
  started_at: string;
  finished_at: string | null;
}

export type CollisionPolicy = 'queue' | 'single_winner' | 'unspecified';

export interface SimulationStartRequest {
  area_profile_id: number;
  business_profile_id?: number;
  target_orders: number;
  existing_customer_ratio: number;
  concurrency: number;
  mode: SimulationMode;
  article_categories?: string[];
  average_order_lines?: number;
  outlier_exceed_percentage?: number;
  temperature_contribution?: TemperatureContribution[];
  collision_policy?: CollisionPolicy;
  idempotency_key?: string;
  lock_timeout_seconds?: number;
}

export interface AuthUser {
  sub: string;
  preferred_username?: string;
  name?: string;
  email?: string;
}

export interface TransientPermissions {
  orderManagerOperator: boolean;
  pacAdmin: boolean;
  roles: string[];
  groups: string[];
}

export interface AdminTableStats {
  table_name: string;
  table_kind: 'master' | 'operational';
  row_count: number;
  reorg_eligible_count: number;
  size_bytes: number;
}

export interface AdminDbStatus {
  is_virgin: boolean;
  confirmation_keyword: string;
  articles_ingest_source: string;
  articles_ingest_count: number;
  retention_days: number;
  cutoff_at: string;
  tables: AdminTableStats[];
}

export interface AdminDbInitRequest {
  force_reinit: boolean;
  confirmation_keyword: string;
}

export interface AdminDbInitResult {
  was_virgin: boolean;
  articles_loaded: number;
  area_profiles_synced: number;
  business_profiles_synced: number;
  cleared_articles: number;
  cleared_customers: number;
  cleared_customer_addresses: number;
  cleared_simulation_runs: number;
  tables: AdminTableStats[];
}

export interface AdminDbReorgRequest {
  retention_days: number;
}

export interface AdminDbReorgResult {
  retention_days: number;
  cutoff_at: string;
  deleted_simulation_runs: number;
  deleted_customers: number;
  deleted_customer_addresses: number;
  vacuumed: boolean;
  tables: AdminTableStats[];
}
