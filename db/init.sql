-- ==============================================================================
-- Order Manager & Shopper Simulation Platform - PostgreSQL 16 Schema & Seed
-- ==============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Regional Area Profiles (synced from region-profiles.json or separate region JSONs)
CREATE TABLE IF NOT EXISTS area_profiles (
    id SERIAL PRIMARY KEY,
    config_version VARCHAR(32) NOT NULL DEFAULT '1.0',
    code VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    locale VARCHAR(16) NOT NULL,
    country_code VARCHAR(2) NOT NULL,
    default_city VARCHAR(128) NOT NULL,
    allowed_cities JSONB NOT NULL DEFAULT '[]'::jsonb,
    postal_code_patterns JSONB NOT NULL DEFAULT '[]'::jsonb,
    default_order_count INTEGER NOT NULL CHECK (default_order_count >= 0),
    max_orders BIGINT NULL CHECK (max_orders IS NULL OR max_orders >= 0),
    existing_customer_ratio NUMERIC(4, 3) NOT NULL CHECK (existing_customer_ratio >= 0.0 AND existing_customer_ratio <= 1.0),
    default_mode VARCHAR(16) NOT NULL CHECK (default_mode IN ('fast', 'normal', 'slow')),
    min_concurrency INTEGER NOT NULL DEFAULT 1 CHECK (min_concurrency >= 1),
    max_concurrency INTEGER NOT NULL DEFAULT 10 CHECK (max_concurrency >= min_concurrency),
    default_concurrency INTEGER NOT NULL DEFAULT 5 CHECK (default_concurrency >= min_concurrency AND default_concurrency <= max_concurrency),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Business Profiles (synced from business-profiles.json)
CREATE TABLE IF NOT EXISTS business_profiles (
    id SERIAL PRIMARY KEY,
    code VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
    average_order_lines INTEGER NOT NULL CHECK (average_order_lines >= 1),
    outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Customers (aligned with OpenAPI Customer 1.0.1 contract)
CREATE TABLE IF NOT EXISTS customers (
    id BIGSERIAL PRIMARY KEY,
    customer_no VARCHAR(64) NOT NULL UNIQUE CHECK (customer_no ~ '^[A-Za-z0-9_-]+$'),
    customer_type VARCHAR(24) NOT NULL DEFAULT 'PRIVATE' CHECK (customer_type IN ('PRIVATE', 'BUSINESS', 'GOVERNMENTAL')),
    customer_classification VARCHAR(4) NOT NULL DEFAULT 'BX' CHECK (customer_classification IN ('AX', 'AY', 'AZ', 'BX', 'BY', 'BZ', 'CX', 'CY', 'CZ')),
    region_profiles JSONB NOT NULL DEFAULT '[]'::jsonb,
    area_profile_id INTEGER NOT NULL REFERENCES area_profiles(id) ON DELETE RESTRICT,
    email VARCHAR(256) NOT NULL DEFAULT '',
    phone VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_customers_area_profile ON customers(area_profile_id);
CREATE INDEX IF NOT EXISTS idx_customers_region_profiles_gin ON customers USING GIN (region_profiles);

-- 4. Customer Addresses (0..N per Customer with optional GeoLocation)
CREATE TABLE IF NOT EXISTS customer_addresses (
    id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL DEFAULT '',
    street VARCHAR(150) NOT NULL,
    house_no VARCHAR(20) NOT NULL,
    postal_code VARCHAR(20) NOT NULL,
    place_name VARCHAR(100) NOT NULL,
    country VARCHAR(60) NOT NULL,
    latitude DOUBLE PRECISION NULL CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
    longitude DOUBLE PRECISION NULL CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180)),
    address_detail VARCHAR(255) NOT NULL DEFAULT '',
    instructions VARCHAR(255) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_geo_location_pair CHECK (
        (latitude IS NULL AND longitude IS NULL) OR (latitude IS NOT NULL AND longitude IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_customer_addresses_customer_id ON customer_addresses(customer_id);
CREATE INDEX IF NOT EXISTS idx_customer_addresses_region_lookup ON customer_addresses(country, place_name, postal_code);

-- 5. Product Catalog Articles
CREATE TABLE IF NOT EXISTS articles (
    id SERIAL PRIMARY KEY,
    sku VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(256) NOT NULL,
    category VARCHAR(128) NOT NULL,
    price NUMERIC(10, 2) NOT NULL CHECK (price >= 0),
    uom VARCHAR(16) NOT NULL DEFAULT 'PCS',
    pack_unit_no VARCHAR(64) NOT NULL DEFAULT 'PU1',
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS idx_articles_active ON articles(active);

-- 6. Simulation Execution Runs
CREATE TABLE IF NOT EXISTS simulation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    area_profile_id INTEGER NOT NULL REFERENCES area_profiles(id) ON DELETE RESTRICT,
    business_profile_id INTEGER REFERENCES business_profiles(id) ON DELETE RESTRICT,
    mode VARCHAR(16) NOT NULL CHECK (mode IN ('fast', 'normal', 'slow')),
    concurrency INTEGER NOT NULL DEFAULT 5 CHECK (concurrency >= 1),
    existing_customer_ratio NUMERIC(4, 3) NOT NULL DEFAULT 0.500,
    target_orders INTEGER NOT NULL CHECK (target_orders > 0),
    average_order_lines INTEGER NOT NULL DEFAULT 12 CHECK (average_order_lines >= 1),
    outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
    completed_orders INTEGER NOT NULL DEFAULT 0,
    failed_orders INTEGER NOT NULL DEFAULT 0,
    aborted_orders INTEGER NOT NULL DEFAULT 0,
    new_customers_created INTEGER NOT NULL DEFAULT 0,
    existing_customers_reused INTEGER NOT NULL DEFAULT 0,
    timeslot_adjustments INTEGER NOT NULL DEFAULT 0,
    triggered_by VARCHAR(128) NOT NULL DEFAULT 'manual',
    status VARCHAR(32) NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    event_log JSONB NOT NULL DEFAULT '[]'::jsonb,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_simulation_runs_started_at ON simulation_runs(started_at DESC);

-- ==============================================================================
-- Seed Data: Region Profiles (ES, GB, AT, MX — synced in full by db-grpc)
-- ==============================================================================
INSERT INTO area_profiles (
    config_version, code, name, locale, country_code, default_city, allowed_cities, postal_code_patterns,
    default_order_count, max_orders, existing_customer_ratio, default_mode,
    min_concurrency, max_concurrency, default_concurrency
)
VALUES
    (
        '1.0', 'madrid', 'Madrid', 'es_ES', 'ES', 'Madrid',
        '[{"name":"Madrid","postal_code_patterns":["28001","28002","28003","28004","28005","28006","28007","28008","28009","2801#","2802#","2803#","2804#","28050","28051","28052","28053","28054","28055","28070","28071","28080","28082","28083","28085","28086","28087"]}]'::jsonb,
        '["28001","28002","28003","28004","28005","28006","28007","28008","28009","2801#","2802#","2803#","2804#","28050","28051","28052","28053","28054","28055","28070","28071","28080","28082","28083","28085","28086","28087"]'::jsonb,
        25, NULL, 0.920, 'normal', 1, 10, 5
    ),
    (
        '1.0', 'london', 'London', 'en_GB', 'GB', 'London',
        '[{"name":"London","postal_code_patterns":["SW1A #AA","E1 #AA","EC2A #AA","W1D #AA","NW1 #AA","SE1 #AA","N1 #AA"]}]'::jsonb,
        '["SW1A #AA","E1 #AA","EC2A #AA","W1D #AA","NW1 #AA","SE1 #AA","N1 #AA"]'::jsonb,
        40, 2000, 0.950, 'normal', 1, 10, 5
    ),
    (
        '1.0', 'vienna', 'Vienna', 'de_AT', 'AT', 'Vienna',
        '[{"name":"Vienna","postal_code_patterns":["1010","1020","1030","1040","1050","1060","1070","1080","1090","1100","1110","1120","1130","1140","1150","1160","1170","1180","1190","1200","1210","1220","1230"]}]'::jsonb,
        '["1010","1020","1030","1040","1050","1060","1070","1080","1090","1100","1110","1120","1130","1140","1150","1160","1170","1180","1190","1200","1210","1220","1230"]'::jsonb,
        20, 500, 0.970, 'fast', 1, 8, 5
    ),
    (
        '1.0', 'cdmx', 'Ciudad de México', 'es_MX', 'MX', 'Ciudad de México',
        '[{"name":"Ciudad de México","postal_code_patterns":["01###","02###","03###","04###","05###","06###","07###","08###","09###","10###","11###","12###","13###","14###","15###","16###"]}]'::jsonb,
        '["01###","02###","03###","04###","05###","06###","07###","08###","09###","10###","11###","12###","13###","14###","15###","16###"]'::jsonb,
        30, NULL, 0.930, 'normal', 1, 10, 5
    )
ON CONFLICT (name) DO NOTHING;

-- ==============================================================================
-- Seed Data: Business Profile (Food starting baseline)
-- ==============================================================================
INSERT INTO business_profiles (code, name, description, article_categories, average_order_lines, outlier_exceed_percentage)
VALUES
    (
        'food',
        'Food',
        'Grocery assortment covering fresh produce, chilled dairy, bakery, pantry staples, fresh seafood, and beverages.',
        '["Dairy & Chilled","Bakery","Pantry","Beverages","Fresh & Seafood","Fresh Produce"]'::jsonb,
        12,
        10.00
    )
ON CONFLICT (code) DO NOTHING;

-- ==============================================================================
-- Seed Data: Warehouse Catalog Articles (Food assortment + Household non-food items)
-- ==============================================================================
INSERT INTO articles (sku, name, category, price, uom, pack_unit_no, active)
VALUES
    ('ART-1001', 'Organic Whole Milk 1L', 'Dairy & Chilled', 1.65, 'PCS', 'PU-1L', TRUE),
    ('ART-1002', 'Free-Range Large Eggs (12 Pack)', 'Dairy & Chilled', 3.40, 'PACKUNITS', 'PU-12', TRUE),
    ('ART-1003', 'Artisan Sourdough Loaf 750g', 'Bakery', 3.90, 'PCS', 'PU-1', TRUE),
    ('ART-1004', 'Extra Virgin Olive Oil 750ml', 'Pantry', 8.95, 'PCS', 'PU-750ML', TRUE),
    ('ART-1005', 'San Marzano Peeled Tomatoes 400g', 'Pantry', 2.45, 'PCS', 'PU-400G', TRUE),
    ('ART-1006', 'Bronze-Die Spaghetti 500g', 'Pantry', 1.95, 'PCS', 'PU-500G', TRUE),
    ('ART-1007', 'Arabica Whole Bean Coffee 1kg', 'Beverages', 16.50, 'PCS', 'PU-1KG', TRUE),
    ('ART-1008', 'Still Mineral Water 6x1.5L', 'Beverages', 4.20, 'PACKUNITS', 'PU-6X15', TRUE),
    ('ART-1009', 'Cold-Pressed Orange Juice 1L', 'Beverages', 3.25, 'PCS', 'PU-1L', TRUE),
    ('ART-1010', 'Greek Strained Yogurt 500g', 'Dairy & Chilled', 2.80, 'PCS', 'PU-500G', TRUE),
    ('ART-1011', 'Aged Parmigiano Reggiano 200g', 'Dairy & Chilled', 5.60, 'PCS', 'PU-200G', TRUE),
    ('ART-1012', 'Atlantic Salmon Fillets 2x150g', 'Fresh & Seafood', 7.90, 'PACKUNITS', 'PU-2X150', TRUE),
    ('ART-1013', 'Baby Spinach Washed 250g', 'Fresh Produce', 2.15, 'PCS', 'PU-250G', TRUE),
    ('ART-1014', 'Hass Avocados (4 Pack)', 'Fresh Produce', 4.10, 'PACKUNITS', 'PU-4', TRUE),
    ('ART-1015', 'Vine Ripened Cherry Tomatoes 500g', 'Fresh Produce', 2.75, 'PCS', 'PU-500G', TRUE),
    ('ART-1016', 'Basmati Long Grain Rice 2kg', 'Pantry', 5.30, 'PCS', 'PU-2KG', TRUE),
    ('ART-1017', 'Salted Cultured Butter 250g', 'Dairy & Chilled', 2.95, 'PCS', 'PU-250G', TRUE),
    ('ART-1018', 'Eco Dishwasher Tablets (40 Count)', 'Household', 9.40, 'PACKUNITS', 'PU-40', TRUE),
    ('ART-1019', 'Recycled Kitchen Paper Towels (4 Rolls)', 'Household', 3.85, 'PACKUNITS', 'PU-4R', TRUE),
    ('ART-1020', 'Sparkling Citrus Tonic Water 4x250ml', 'Beverages', 3.60, 'PACKUNITS', 'PU-4X250', TRUE),
    ('ART-1021', 'Oat Barista Drink 1L', 'Beverages', 2.40, 'PCS', 'PU-1L', TRUE),
    ('ART-1022', 'Brioche Burger Buns (4 Pack)', 'Bakery', 2.60, 'PACKUNITS', 'PU-4', TRUE),
    ('ART-1023', 'Butter Croissants (4 Pack)', 'Bakery', 3.20, 'PACKUNITS', 'PU-4', TRUE),
    ('ART-1024', 'Rye Seeded Farmhouse Bread 600g', 'Bakery', 3.45, 'PCS', 'PU-600G', TRUE),
    ('ART-1025', 'Mozzarella Di Bufala 125g', 'Dairy & Chilled', 2.70, 'PCS', 'PU-125G', TRUE),
    ('ART-1026', 'Mature Cheddar Block 350g', 'Dairy & Chilled', 4.30, 'PCS', 'PU-350G', TRUE),
    ('ART-1027', 'Fresh Cream Fraiche 200ml', 'Dairy & Chilled', 1.85, 'PCS', 'PU-200ML', TRUE),
    ('ART-1028', 'Wild King Prawns 250g', 'Fresh & Seafood', 6.80, 'PCS', 'PU-250G', TRUE),
    ('ART-1029', 'Free-Range Chicken Breast 500g', 'Fresh & Seafood', 6.40, 'PCS', 'PU-500G', TRUE),
    ('ART-1030', 'Cod Loin Fillets 2x140g', 'Fresh & Seafood', 7.20, 'PACKUNITS', 'PU-2X140', TRUE),
    ('ART-1031', 'Fairtrade Bananas (5 Pack)', 'Fresh Produce', 1.75, 'PACKUNITS', 'PU-5', TRUE),
    ('ART-1032', 'Honeycrisp Apples 1kg', 'Fresh Produce', 3.10, 'PCS', 'PU-1KG', TRUE),
    ('ART-1033', 'Organic Carrots 1kg', 'Fresh Produce', 1.50, 'PCS', 'PU-1KG', TRUE),
    ('ART-1034', 'Red Bell Peppers (3 Pack)', 'Fresh Produce', 2.45, 'PACKUNITS', 'PU-3', TRUE),
    ('ART-1035', 'Rolled Jumbo Oats 1kg', 'Pantry', 2.25, 'PCS', 'PU-1KG', TRUE),
    ('ART-1036', 'Chickpeas in Water 400g', 'Pantry', 1.15, 'PCS', 'PU-400G', TRUE),
    ('ART-1037', 'Organic Clear Honey 340g', 'Pantry', 4.90, 'PCS', 'PU-340G', TRUE),
    ('ART-1038', 'Sea Salt Roasted Almonds 200g', 'Pantry', 4.10, 'PCS', 'PU-200G', TRUE),
    ('ART-1039', 'Green Sencha Loose Tea 100g', 'Beverages', 4.50, 'PCS', 'PU-100G', TRUE),
    ('ART-1040', 'Sparkling Mineral Water 6x1L', 'Beverages', 3.95, 'PACKUNITS', 'PU-6X1L', TRUE)
ON CONFLICT (sku) DO NOTHING;
