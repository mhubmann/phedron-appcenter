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

-- 2. Business Profiles (synced from businesses/*.json or single business JSON)
CREATE TABLE IF NOT EXISTS business_profiles (
    id SERIAL PRIMARY KEY,
    config_version VARCHAR(32) NOT NULL DEFAULT '1.1',
    code VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    isic_division_name VARCHAR(32) NOT NULL DEFAULT 'ISIC_DIVISION_NAME_UNSPECIFIED' CHECK (
        isic_division_name IN ('ISIC_DIVISION_NAME_UNSPECIFIED', 'RETAIL', 'WHOLESALE')
    ),
    isic_division_code SMALLINT NOT NULL DEFAULT 0 CHECK (
        isic_division_code >= 0 AND isic_division_code <= 32767
    ),
    isic_subdivision_name VARCHAR(256) NOT NULL DEFAULT '',
    isic_subdivision_code SMALLINT NOT NULL DEFAULT 0 CHECK (
        isic_subdivision_code >= 0 AND isic_subdivision_code <= 32767
    ),
    channel_type VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_TYPE_UNSPECIFIED' CHECK (
        channel_type IN ('CHANNEL_TYPE_UNSPECIFIED', 'B2B', 'B2C', 'OMNI')
    ),
    article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
    average_order_lines INTEGER NOT NULL CHECK (average_order_lines >= 1),
    outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
    temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb,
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
    temperature_class VARCHAR(32) NOT NULL DEFAULT 'AMBIENT' CHECK (
        temperature_class IN ('AMBIENT', 'CHILLED', 'FROZEN', 'CONTROLLED_ROOM', 'DEEP_FROZEN')
    ),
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
    article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
    temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb,
    completed_orders INTEGER NOT NULL DEFAULT 0,
    failed_orders INTEGER NOT NULL DEFAULT 0,
    aborted_orders INTEGER NOT NULL DEFAULT 0,
    new_customers_created INTEGER NOT NULL DEFAULT 0,
    existing_customers_reused INTEGER NOT NULL DEFAULT 0,
    timeslot_adjustments INTEGER NOT NULL DEFAULT 0,
    triggered_by VARCHAR(128) NOT NULL DEFAULT 'manual',
    created_by VARCHAR(128) NOT NULL DEFAULT 'n/a',
    status VARCHAR(32) NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    event_log JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_simulation_runs_started_at ON simulation_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_simulation_runs_created_at ON simulation_runs(created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_simulation_runs_one_running_per_region
    ON simulation_runs(area_profile_id) WHERE status = 'running';
CREATE INDEX IF NOT EXISTS idx_simulation_runs_queue_order
    ON simulation_runs(area_profile_id, created_at ASC) WHERE status = 'queued';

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
-- Seed Data: Business Profiles (ISIC Div 47 Retail & Div 46 Wholesale)
-- ==============================================================================
INSERT INTO business_profiles (
    config_version, code, name, description,
    isic_division_name, isic_division_code, isic_subdivision_name, isic_subdivision_code, channel_type,
    article_categories, average_order_lines, outlier_exceed_percentage, temperature_contribution
)
VALUES
    (
        '1.1',
        'ecom_food',
        'E-com: Food',
        'Direct-to-consumer online grocery assortment covering fresh produce, chilled dairy, bakery, pantry staples, and frozen goods.',
        'RETAIL',
        47,
        'Retail sale in non-specialized stores with food, beverages or tobacco predominating',
        4711,
        'B2C',
        '["Dairy & Chilled","Bakery","Pantry","Beverages","Fresh & Seafood","Fresh Produce"]'::jsonb,
        14,
        15.00,
        '[{"temperature_class":"AMBIENT","contribution_factor":45},{"temperature_class":"CHILLED","contribution_factor":35},{"temperature_class":"FROZEN","contribution_factor":20}]'::jsonb
    ),
    (
        '1.1',
        'ecom_fashion',
        'E-com: Fashion',
        'Direct-to-consumer online apparel, footwear, and seasonal fashion accessories.',
        'RETAIL',
        47,
        'Retail sale of clothing, footwear and leather articles in specialized stores',
        4771,
        'B2C',
        '["Apparel & Tops","Bottoms & Outerwear","Footwear","Leather Goods & Bags","Seasonal Accessories"]'::jsonb,
        3,
        25.00,
        '[{"temperature_class":"AMBIENT","contribution_factor":100}]'::jsonb
    ),
    (
        '1.1',
        'wholesale_pharma',
        'Wholesale: Pharma',
        'Business-to-business pharmaceutical distribution supplying pharmacies, clinics, and hospitals with medications and medical devices.',
        'WHOLESALE',
        46,
        'Wholesale of other household goods (pharmaceutical and medical goods)',
        4649,
        'B2B',
        '["Prescription Medications","Over-the-Counter (OTC)","Cold-Chain Biologics","Dermocosmetics","Medical Supplies & Devices"]'::jsonb,
        25,
        15.00,
        '[{"temperature_class":"AMBIENT","contribution_factor":70},{"temperature_class":"CHILLED","contribution_factor":25},{"temperature_class":"FROZEN","contribution_factor":5}]'::jsonb
    ),
    (
        '1.1',
        'wholesale_cash_and_carry',
        'Wholesale: Cash''n''Carry',
        'Business-to-business bulk food, beverage, and hospitality supply distribution for restaurants, caterers, and independent grocers.',
        'WHOLESALE',
        46,
        'Wholesale of food, beverages and tobacco',
        4630,
        'B2B',
        '["Bulk Dry & Canned Goods","Chilled Dairy & Meats","Frozen Foodservice","Beverages & Spirits","Packaging & Disposables"]'::jsonb,
        35,
        20.00,
        '[{"temperature_class":"AMBIENT","contribution_factor":50},{"temperature_class":"CHILLED","contribution_factor":30},{"temperature_class":"FROZEN","contribution_factor":20}]'::jsonb
    )
ON CONFLICT (code) DO NOTHING;

-- ==============================================================================
-- Seed Data: Warehouse Catalog Articles (Food, Fashion, Pharma & Cash'n'Carry)
-- ==============================================================================
INSERT INTO articles (sku, name, category, price, uom, pack_unit_no, temperature_class, active)
VALUES
    ('ART-1001', 'Organic Whole Milk 1L', 'Dairy & Chilled', 1.65, 'PCS', 'PU-1L', 'CHILLED', TRUE),
    ('ART-1002', 'Free-Range Large Eggs (12 Pack)', 'Dairy & Chilled', 3.40, 'PACKUNITS', 'PU-12', 'CHILLED', TRUE),
    ('ART-1003', 'Artisan Sourdough Loaf 750g', 'Bakery', 3.90, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-1004', 'Extra Virgin Olive Oil 750ml', 'Pantry', 8.95, 'PCS', 'PU-750ML', 'AMBIENT', TRUE),
    ('ART-1005', 'San Marzano Peeled Tomatoes 400g', 'Pantry', 2.45, 'PCS', 'PU-400G', 'AMBIENT', TRUE),
    ('ART-1006', 'Bronze-Die Spaghetti 500g', 'Pantry', 1.95, 'PCS', 'PU-500G', 'AMBIENT', TRUE),
    ('ART-1007', 'Arabica Whole Bean Coffee 1kg', 'Beverages', 16.50, 'PCS', 'PU-1KG', 'AMBIENT', TRUE),
    ('ART-1008', 'Still Mineral Water 6x1.5L', 'Beverages', 4.20, 'PACKUNITS', 'PU-6X15', 'AMBIENT', TRUE),
    ('ART-1009', 'Cold-Pressed Orange Juice 1L', 'Beverages', 3.25, 'PCS', 'PU-1L', 'CHILLED', TRUE),
    ('ART-1010', 'Greek Strained Yogurt 500g', 'Dairy & Chilled', 2.80, 'PCS', 'PU-500G', 'CHILLED', TRUE),
    ('ART-1011', 'Aged Parmigiano Reggiano 200g', 'Dairy & Chilled', 5.60, 'PCS', 'PU-200G', 'CHILLED', TRUE),
    ('ART-1012', 'Atlantic Salmon Fillets 2x150g', 'Fresh & Seafood', 7.90, 'PACKUNITS', 'PU-2X150', 'CHILLED', TRUE),
    ('ART-1013', 'Baby Spinach Washed 250g', 'Fresh Produce', 2.15, 'PCS', 'PU-250G', 'CHILLED', TRUE),
    ('ART-1014', 'Hass Avocados (4 Pack)', 'Fresh Produce', 4.10, 'PACKUNITS', 'PU-4', 'CONTROLLED_ROOM', TRUE),
    ('ART-1015', 'Vine Ripened Cherry Tomatoes 500g', 'Fresh Produce', 2.75, 'PCS', 'PU-500G', 'AMBIENT', TRUE),
    ('ART-1016', 'Basmati Long Grain Rice 2kg', 'Pantry', 5.30, 'PCS', 'PU-2KG', 'AMBIENT', TRUE),
    ('ART-1017', 'Salted Cultured Butter 250g', 'Dairy & Chilled', 2.95, 'PCS', 'PU-250G', 'CHILLED', TRUE),
    ('ART-1018', 'Eco Dishwasher Tablets (40 Count)', 'Household', 9.40, 'PACKUNITS', 'PU-40', 'AMBIENT', TRUE),
    ('ART-1019', 'Recycled Kitchen Paper Towels (4 Rolls)', 'Household', 3.85, 'PACKUNITS', 'PU-4R', 'AMBIENT', TRUE),
    ('ART-1020', 'Sparkling Citrus Tonic Water 4x250ml', 'Beverages', 3.60, 'PACKUNITS', 'PU-4X250', 'AMBIENT', TRUE),
    ('ART-1021', 'Oat Barista Drink 1L', 'Beverages', 2.40, 'PCS', 'PU-1L', 'AMBIENT', TRUE),
    ('ART-1022', 'Brioche Burger Buns (4 Pack)', 'Bakery', 2.60, 'PACKUNITS', 'PU-4', 'AMBIENT', TRUE),
    ('ART-1023', 'Butter Croissants (4 Pack)', 'Bakery', 3.20, 'PACKUNITS', 'PU-4', 'AMBIENT', TRUE),
    ('ART-1024', 'Rye Seeded Farmhouse Bread 600g', 'Bakery', 3.45, 'PCS', 'PU-600G', 'AMBIENT', TRUE),
    ('ART-1025', 'Mozzarella Di Bufala 125g', 'Dairy & Chilled', 2.70, 'PCS', 'PU-125G', 'CHILLED', TRUE),
    ('ART-1026', 'Mature Cheddar Block 350g', 'Dairy & Chilled', 4.30, 'PCS', 'PU-350G', 'CHILLED', TRUE),
    ('ART-1027', 'Fresh Cream Fraiche 200ml', 'Dairy & Chilled', 1.85, 'PCS', 'PU-200ML', 'CHILLED', TRUE),
    ('ART-1028', 'Wild King Prawns 250g', 'Fresh & Seafood', 6.80, 'PCS', 'PU-250G', 'FROZEN', TRUE),
    ('ART-1029', 'Free-Range Chicken Breast 500g', 'Fresh & Seafood', 6.40, 'PCS', 'PU-500G', 'CHILLED', TRUE),
    ('ART-1030', 'Cod Loin Fillets 2x140g', 'Fresh & Seafood', 7.20, 'PACKUNITS', 'PU-2X140', 'FROZEN', TRUE),
    ('ART-1031', 'Fairtrade Bananas (5 Pack)', 'Fresh Produce', 1.75, 'PACKUNITS', 'PU-5', 'AMBIENT', TRUE),
    ('ART-1032', 'Honeycrisp Apples 1kg', 'Fresh Produce', 3.10, 'PCS', 'PU-1KG', 'AMBIENT', TRUE),
    ('ART-1033', 'Organic Carrots 1kg', 'Fresh Produce', 1.50, 'PCS', 'PU-1KG', 'AMBIENT', TRUE),
    ('ART-1034', 'Red Bell Peppers (3 Pack)', 'Fresh Produce', 2.45, 'PACKUNITS', 'PU-3', 'AMBIENT', TRUE),
    ('ART-1035', 'Rolled Jumbo Oats 1kg', 'Pantry', 2.25, 'PCS', 'PU-1KG', 'AMBIENT', TRUE),
    ('ART-1036', 'Chickpeas in Water 400g', 'Pantry', 1.15, 'PCS', 'PU-400G', 'AMBIENT', TRUE),
    ('ART-1037', 'Organic Clear Honey 340g', 'Pantry', 4.90, 'PCS', 'PU-340G', 'AMBIENT', TRUE),
    ('ART-1038', 'Sea Salt Roasted Almonds 200g', 'Pantry', 4.10, 'PCS', 'PU-200G', 'AMBIENT', TRUE),
    ('ART-1039', 'Green Sencha Loose Tea 100g', 'Beverages', 4.50, 'PCS', 'PU-100G', 'AMBIENT', TRUE),
    ('ART-1040', 'Sparkling Mineral Water 6x1L', 'Beverages', 3.95, 'PACKUNITS', 'PU-6X1L', 'AMBIENT', TRUE),
    ('ART-1041', 'Frozen Organic Garden Peas 750g', 'Fresh Produce', 2.35, 'PCS', 'PU-750G', 'FROZEN', TRUE),
    ('ART-1042', 'Frozen Wild Blueberries 500g', 'Fresh Produce', 4.40, 'PCS', 'PU-500G', 'FROZEN', TRUE),
    ('ART-1043', 'Artisan Vanilla Gelato 500ml', 'Dairy & Chilled', 5.20, 'PCS', 'PU-500ML', 'DEEP_FROZEN', TRUE),
    ('ART-1044', 'Deep-Frozen Yellowfin Tuna Steaks 2x140g', 'Fresh & Seafood', 9.90, 'PACKUNITS', 'PU-2X140', 'DEEP_FROZEN', TRUE),
    ('ART-1045', 'Frozen Stonebaked Garlic Baguettes (2 Pack)', 'Bakery', 2.85, 'PACKUNITS', 'PU-2', 'FROZEN', TRUE),
    ('ART-1046', 'Dark Chocolate Sorbet 500ml', 'Dairy & Chilled', 4.95, 'PCS', 'PU-500ML', 'DEEP_FROZEN', TRUE),
    -- E-com: Fashion (ISIC 4771)
    ('ART-2001', 'Heavyweight Organic Cotton Crew Tee — Charcoal', 'Apparel & Tops', 34.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2002', 'Oxford Button-Down Linen Shirt — Ivory', 'Apparel & Tops', 68.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2003', 'Selvedge Tapered Denim Jeans — Indigo', 'Bottoms & Outerwear', 115.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2004', 'Water-Repellent Waxed Field Jacket — Olive', 'Bottoms & Outerwear', 189.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2005', 'Full-Grain Leather Chelsea Boots — Espresso', 'Footwear', 165.00, 'PACKUNITS', 'PU-PAIR', 'AMBIENT', TRUE),
    ('ART-2006', 'Minimalist Suede Court Trainers — Sand', 'Footwear', 110.00, 'PACKUNITS', 'PU-PAIR', 'AMBIENT', TRUE),
    ('ART-2007', 'Vegetable-Tanned Crossbody Tote Bag', 'Leather Goods & Bags', 210.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2008', 'Full-Grain Bridle Leather Belt — Black', 'Leather Goods & Bags', 55.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2009', 'Fine Merino Ribbed Scarf — Slate', 'Seasonal Accessories', 48.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    ('ART-2010', 'Acetate Polarized Wayfarer Sunglasses', 'Seasonal Accessories', 92.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
    -- Wholesale: Pharma (ISIC 4649)
    ('ART-3001', 'Amoxicillin 500mg Capsules (100x Blister Case)', 'Prescription Medications', 42.50, 'PACKUNITS', 'PU-100', 'AMBIENT', TRUE),
    ('ART-3002', 'Atorvastatin 20mg Film-Coated Tablets (90x)', 'Prescription Medications', 36.80, 'PACKUNITS', 'PU-90', 'AMBIENT', TRUE),
    ('ART-3003', 'Insulin Glargine 100 U/ml Prefilled Pens (5x3ml)', 'Prescription Medications', 128.00, 'PACKUNITS', 'PU-5', 'CHILLED', TRUE),
    ('ART-3004', 'Ibuprofen 400mg Liqui-Gels (240x Pharmacy Pack)', 'Over-the-Counter (OTC)', 24.90, 'PACKUNITS', 'PU-240', 'AMBIENT', TRUE),
    ('ART-3005', 'Cetirizine 10mg Antihistamine Tabs (180x)', 'Over-the-Counter (OTC)', 19.60, 'PACKUNITS', 'PU-180', 'AMBIENT', TRUE),
    ('ART-3006', 'Monoclonal Antibody Infusion Vial 150mg/ml', 'Cold-Chain Biologics', 640.00, 'PCS', 'PU-VIAL', 'CHILLED', TRUE),
    ('ART-3007', 'Pneumococcal Conjugate Vaccine (10-Dose Carton)', 'Cold-Chain Biologics', 395.00, 'PACKUNITS', 'PU-10', 'CHILLED', TRUE),
    ('ART-3008', 'Frozen Cryopreserved Cellular Therapy Suspension', 'Cold-Chain Biologics', 980.00, 'PCS', 'PU-1', 'FROZEN', TRUE),
    ('ART-3009', 'Fresh-Frozen Plasma Reference Reagent 250ml', 'Cold-Chain Biologics', 215.00, 'PCS', 'PU-250ML', 'FROZEN', TRUE),
    ('ART-3010', 'Ceramide Barrier Repair Clinical Lotion 400ml (6x)', 'Dermocosmetics', 74.00, 'PACKUNITS', 'PU-6', 'AMBIENT', TRUE),
    ('ART-3011', 'Sterile Nitrile Exam Gloves Powder-Free (10x100)', 'Medical Supplies & Devices', 68.50, 'PACKUNITS', 'PU-1000', 'AMBIENT', TRUE),
    ('ART-3012', 'Digital Infrared Clinical Thermometer Unit (12x)', 'Medical Supplies & Devices', 156.00, 'PACKUNITS', 'PU-12', 'AMBIENT', TRUE),
    -- Wholesale: Cash'n'Carry (ISIC 4630)
    ('ART-4001', 'Extra Virgin Olive Oil Gastronomy Tin 5L (4x)', 'Bulk Dry & Canned Goods', 142.00, 'PACKUNITS', 'PU-4X5L', 'AMBIENT', TRUE),
    ('ART-4002', 'San Marzano Crushed Tomatoes #10 Can (6x2.5kg)', 'Bulk Dry & Canned Goods', 32.40, 'PACKUNITS', 'PU-6X25', 'AMBIENT', TRUE),
    ('ART-4003', 'Carnaroli Risotto Rice Catering Sack 10kg', 'Bulk Dry & Canned Goods', 26.50, 'PCS', 'PU-10KG', 'AMBIENT', TRUE),
    ('ART-4004', 'Unsalted Culinary Butter Block 2.5kg (4x)', 'Chilled Dairy & Meats', 78.00, 'PACKUNITS', 'PU-4X25', 'CHILLED', TRUE),
    ('ART-4005', 'Dry-Aged Beef Striploin Primal Vac-Pack 4kg', 'Chilled Dairy & Meats', 96.00, 'PCS', 'PU-4KG', 'CHILLED', TRUE),
    ('ART-4006', 'Grana Padano DOP Wheel Quarter 8kg', 'Chilled Dairy & Meats', 112.00, 'PCS', 'PU-8KG', 'CHILLED', TRUE),
    ('ART-4007', 'Skin-On French Fries 9mm Catering Case (4x2.5kg)', 'Frozen Foodservice', 22.80, 'PACKUNITS', 'PU-10KG', 'FROZEN', TRUE),
    ('ART-4008', 'IQF Atlantic Cod Portions 160g (30-Count Case)', 'Frozen Foodservice', 64.50, 'PACKUNITS', 'PU-30', 'FROZEN', TRUE),
    ('ART-4009', 'IQF Forest Mushroom Medley Foodservice 5x1kg', 'Frozen Foodservice', 38.90, 'PACKUNITS', 'PU-5KG', 'FROZEN', TRUE),
    ('ART-4010', 'Espresso Vending Roast Beans 6x1kg Case', 'Beverages & Spirits', 84.00, 'PACKUNITS', 'PU-6KG', 'AMBIENT', TRUE),
    ('ART-4011', 'Still & Sparkling Glass Table Water (24x750ml Pallet)', 'Beverages & Spirits', 29.40, 'PACKUNITS', 'PU-24', 'AMBIENT', TRUE),
    ('ART-4012', 'Compostable Kraft Takeaway Burger Boxes (500 Case)', 'Packaging & Disposables', 46.00, 'PACKUNITS', 'PU-500', 'AMBIENT', TRUE),
    ('ART-4013', 'Heavy-Duty Aluminum Catering Foil 450mm x 75m (4x)', 'Packaging & Disposables', 39.20, 'PACKUNITS', 'PU-4', 'AMBIENT', TRUE)
ON CONFLICT (sku) DO NOTHING;
