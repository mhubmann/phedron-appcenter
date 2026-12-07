# Phedron Order Manager & Shopper Simulation Platform — Operations & User Manual

This manual documents container configuration, TLS certificate management, Keycloak OIDC/OAuth2 permission orchestration, external OMS CloudEvents headers, and day-to-day operation of the **Phedron Order Manager** Progressive Web App (PWA).

---

## 1. Container Architecture & RHEL 10.3 (Podman) Deployment

The platform runs as four standard OCI containers orchestrated via `docker-compose.yml` (compatible with `podman compose` on RHEL 10.3):

| Service | Image / Build | Port | Purpose |
| :--- | :--- | :--- | :--- |
| `postgres` | `docker.io/library/postgres:16-alpine` | `5432` (internal) | Stores `area_profiles`, `business_profiles`, `articles`, synthetic/reused `customers`, and `simulation_runs`. |
| `db-grpc` | `ghcr.io/<owner>/<repo>-db-grpc:latest` | `50051` (internal HTTP/2 gRPC) | High-performance async `grpc.aio` + Protobuf data gateway backed by a persistent `asyncpg` pool to PostgreSQL and JSON profile synchronization. |
| `backend` | `ghcr.io/<owner>/<repo>-backend:latest` | `8443` (HTTPS) | FastAPI control API, Keycloak JWT/UserInfo authorizer, and concurrent virtual shopper engine (internal **gRPC/Protobuf** to `db-grpc`; external **REST/JSON** to OMS). |
| `frontend` | `ghcr.io/<owner>/<repo>-frontend:latest` | `8080` (HTTP/Nginx) | Installable React PWA with startup runtime environment injection (`/env-config.js`). |

### Internal gRPC vs. External REST/JSON Transport

- **External OMS Gateway:** Calls `CustomerOrderPlanning`, `CustomerOrderPlanningConfirm`, and `ReservationAbort` over HTTPS **REST with JSON payloads** and CloudEvents headers.
- **Internal Database Layer:** Because PostgreSQL natively communicates via its binary wire protocol rather than gRPC directly, `db-grpc` sits directly in front of PostgreSQL with a warm `asyncpg` connection pool and exposes typed **HTTP/2 binary Protobuf gRPC** RPCs (`phedron.db.v1.PhedronDatabaseService`) to the backend.

### SELinux & Volume Mounts on RHEL 10.3

All bind-mounted host volumes in `docker-compose.yml` use the `:Z` (or `:ro,Z`) SELinux relabeling suffix so rootless Podman containers can read/write safely under enforcing SELinux:

- `./db/init.sql:/docker-entrypoint-initdb.d/init.sql:Z` — Initializes tables and seeds `Madrid`, `London`, `Vienna`, `Food`, plus 40 catalog articles on first database start.
- `${HOST_CERTS_DIR:-./certs}:/etc/phedron/certs:ro,Z` — Mounts the TLS certificate and private key read-only into `backend` and `db-grpc`.
- `${HOST_PROFILES_DIR:-./backend/config}:/etc/phedron/config:ro,Z` — Mounts JSON-based `region-profiles.json` and `business-profiles.json` read-only into `db-grpc` and `backend`.

### Runtime Configuration Without Rebuilding

All containers read settings from `.env` / container environment variables:

- **DB Gateway (`db-grpc`):** Reads `POSTGRES_DSN`, `POSTGRES_POOL_*`, `DB_GRPC_*`, and hot-syncs `REGION_PROFILES_FILE` / `BUSINESS_PROFILES_FILE` into PostgreSQL whenever modified.
- **Backend:** Reads environment variables at startup via Pydantic `Settings` and routes all persistence calls through `DB_GRPC_TARGET`.
- **Frontend PWA:** `/frontend/docker-entrypoint.sh` generates `/usr/share/nginx/html/env-config.js` (`window.__ENV__`) every time the container starts, allowing a single pre-built `ghcr.io` image to move across DEV, QA, Staging, and Production without rebuilding.

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `GITHUB_OWNER` / `GITHUB_REPO` | `org` / `order-manager-simulator` | Selects `ghcr.io/<owner>/<repo>-{backend,db-grpc,frontend}:latest` images in `docker-compose.yml`. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `oms_sim` / `...` / `order_simulator` | PostgreSQL container credentials and database name. |
| `POSTGRES_DSN` | `postgresql+asyncpg://...` | PostgreSQL connection string used by the `db-grpc` container's `asyncpg` pool. |
| `POSTGRES_POOL_MIN_SIZE` / `POSTGRES_POOL_MAX_SIZE` | `5` / `30` | Minimum and maximum pooled connections held by `db-grpc` against PostgreSQL. |
| `DB_GRPC_TARGET` / `DB_GRPC_PORT` | `db-grpc:50051` / `50051` | Internal HTTP/2 gRPC target address and listening port for PostgreSQL operations. |
| `DB_GRPC_TLS_ENABLED` / `DB_GRPC_TLS_CA_FILE` | `false` / *(empty)* | Enables TLS on internal gRPC channel between `backend` and `db-grpc`. |
| `HOST_PROFILES_DIR` | `./backend/config` | Host folder containing JSON profile configs mounted into `/etc/phedron/config:ro,Z`. |
| `REGION_PROFILES_FILE` | `/etc/phedron/config/region-profiles.json` | Path inside the container to the JSON region profile definitions. |
| `BUSINESS_PROFILES_FILE` | `/etc/phedron/config/business-profiles.json` | Path inside the container to the JSON business profile definitions. |
| `API_BASE_URL` | `https://localhost:8443` | Backend HTTPS URL injected into the PWA via `/env-config.js`. |
| `CORS_ORIGINS` | `https://localhost:8080,http://localhost:8080` | Comma-separated allowed origins for FastAPI CORS middleware. |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8443` / `8080` | Host port mappings exposed by Podman / Docker Compose. |

---

## 2. TLS 1.3+ Certificates & Runtime Certificate Exchange

The backend serves HTTPS via `python -m app.server` on port `8443` and enforces **TLS 1.3 or higher** by default (`TLSVersion.TLSv1_3`, omitting TLS 1.2 unless explicitly overridden).

### Certificate Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_ENV` | `production` | Runtime environment (`production`, `staging`, `test`, `dev`). |
| `HOST_CERTS_DIR` | `./certs` | Host directory mounted to `/etc/phedron/certs:ro,Z` in the backend container. |
| `TLS_ENABLED` | `true` | Enables HTTPS listener on the backend server. |
| `TLS_CERT_FILE` | `/etc/phedron/certs/tls.crt` | Path inside the container to the PEM server certificate (or full chain). |
| `TLS_KEY_FILE` | `/etc/phedron/certs/tls.key` | Path inside the container to the PEM private key. |
| `TLS_CA_FILE` | *(empty)* | Optional CA chain file loaded into the server TLS context. |
| `TLS_EXTRA_CA_BUNDLE` | *(empty)* | Optional CA bundle or self-signed peer certificate trusted for outbound HTTPS calls (Keycloak & OMS). |
| `TLS_ALLOW_TLS12` | `false` | Set `true` only if legacy peers cannot negotiate TLS 1.3. |
| `TLS_SKIP_ISSUER_VALIDATION` | `false` | Disables outbound certificate/issuer verification. **Strictly forbidden** when `APP_ENV=production` (startup fails fast if enabled outside `test`, `staging`, or `dev`). |
| `TLS_RELOAD_INTERVAL_SECONDS` | `5.0` | Interval for polling mounted certificate files for runtime rotation. |

### Zero-Restart Runtime Certificate Exchange

1. Replace `tls.crt` / `tls.key` (or `TLS_EXTRA_CA_BUNDLE`) in the mounted host `./certs` directory.
2. Within `TLS_RELOAD_INTERVAL_SECONDS` (or immediately on `podman kill -s HUP oms-sim-backend`), `RuntimeTLSManager` validates the new certificate/key pair into a fresh `ssl.SSLContext`.
3. Every new TLS handshake receives the updated context atomically via `sni_callback`, while in-flight requests finish cleanly without dropping connections.
4. For local test/staging setups, run `./certs/generate-dev-certs.sh` to generate a self-signed ECDSA P-256 certificate in `./certs/`.

---

## 3. Keycloak Authentication, UserInfo Permissions & Session Lifecycle

User access uses **OIDC (Authorization Code Flow + PKCE)** for authentication and **OAuth2 Bearer tokens** for authorization. **No user PII or permission profiles are persisted** in browser localStorage, IndexedDB, or PostgreSQL—user data remains strictly transient in memory.

### Keycloak & Session Variables

| Variable | Example | Description |
| :--- | :--- | :--- |
| `KEYCLOAK_URL` | `https://sso.example.com` | Base URL of the self-hosted Keycloak server. |
| `KEYCLOAK_REALM` | `order-manager` | Keycloak realm name. |
| `KEYCLOAK_CLIENT_ID` | `order-manager-pwa` | Public OIDC PKCE client ID used by the PWA and verified (`azp`/`aud`) by the backend. |
| `KEYCLOAK_AUDIENCE` | `order-manager-pwa` | Optional explicit `aud` claim check on backend JWT verification. |
| `ORDER_MANAGER_RESOURCE_ID` | `order-manager` | Client/application resource key inspected in Keycloak UserInfo `resource_access`. |
| `ORDER_MANAGER_ROLE` | `operator` | Required permission profile role for Order Manager access. |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `900` | Inactivity timeout (seconds) before tokens are revoked and the session terminates. |

### Group-to-Role Orchestration via UserInfo (Not ID Token)

- Permissions are **queried from Keycloak's `/protocol/openid-connect/userinfo` endpoint** by both the PWA and the FastAPI backend—never extracted from ID tokens.
- In Keycloak, map your user groups to the **`operator`** role under the `order-manager` client (or `KEYCLOAK_CLIENT_ID`) and enable the UserInfo mapper so `resource_access.<resource>.roles` (or `roles` / `permissions`) includes `operator`.
- Users without the `operator` role are denied access (`403 Forbidden` on API calls and an Access Restricted screen in the UI).

### Active Refresh, Inactivity Revocation & Logout

- **Active Sessions:** While the user interacts with the PWA (`pointerdown`, `keydown`, `scroll`, `touchstart`), OAuth2 access tokens are refreshed proactively **45 seconds** before expiry and UserInfo permissions are re-verified.
- **Inactivity Termination:** When idle time reaches `SESSION_IDLE_TIMEOUT_SECONDS`, the PWA revokes tokens at Keycloak's `/protocol/openid-connect/revoke` endpoint, sends a `/logout` signal, clears all transient memory state, and displays a Session Terminated prompt.
- **Manual Log Out:** Clicking **Log Out** in the top bar clears transient state, revokes the refresh token, and redirects through Keycloak's OIDC end-session endpoint.

---

## 4. External OMS Gateway & CloudEvents Headers

The backend communicates with the external **HOST REST Client API v9** using an async-safe singleton `OMSTokenManager` (OAuth2 `client_credentials`, proactive refresh 45 seconds before expiry).

### OMS & Credential Variables

| Variable | Description |
| :--- | :--- |
| `OMS_API_BASE_URL` | Base gateway URL (e.g., `https://api.cloud.knapp.com/host-rest-client/v9`). |
| `OMS_OAUTH_TOKEN_URL` | OAuth2 token endpoint for client-credentials authentication. |
| `OMS_CLIENT_ID` / `OMS_CLIENT_SECRET` | External OMS OAuth2 client credentials (backend only; never exposed to browser). |
| `OMS_OAUTH_SCOPE` | Space-separated OAuth2 scopes (e.g., `openid email profile`). |
| `OMS_CLIENT_NO` | Warehouse client identifier sent in `customerOrder.clientNo` and confirm/abort payloads. |
| `OMS_BUSINESS_CASE_NO` | Order business case identifier sent in `customerOrder.businessCaseNo`. |
| `OMS_REQUEST_TIMEOUT_SECONDS` | HTTP request timeout in seconds (`30.0` default). |

### Required Custom CloudEvents HTTP Headers

Every request sent by `OMSClient` includes these CloudEvents headers required by the HOST REST Client API contract:

| Wire HTTP Header | Contract Name | Environment Variable / Source | Description |
| :--- | :--- | :--- | :--- |
| `ce-id` | `ce-id` | Auto-generated UUID v4 per call | Unique UUID identifying each HTTP telegram event. |
| `ce-source` | `ce-source` | `OMS_CE_SOURCE` | Event producer URI (default `urn:phedron:order-simulator`). |
| `ce-knappaccount` | `ceKnappAccount` | `OMS_CE_KNAPP_ACCOUNT` | Unique account identifier for the target warehouse environment. |
| `ce-knappstage` | `ceKnappStage` | `OMS_CE_KNAPP_STAGE` | Target stage (`DEV`, `QA`, `STAGE`, `PROD`). |
| `ce-knappinstance` | `ceKnappInstance` | `OMS_CE_KNAPP_INSTANCE` | Optional comma-separated list of site/warehouse instance IDs (omitted if empty). |
| `ce-time` / `ce-type` | `ce-time` / `ce-type` | Auto-generated | UTC ISO-8601 timestamp and v9 message type. |

### Background Scheduler Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SCHEDULER_ENABLED` | `false` | Enables periodic automatic simulation runs in the backend. |
| `SCHEDULER_INTERVAL_SECONDS` | `300` | Seconds between scheduled simulation runs. |
| `SCHEDULER_AREA_PROFILE_ID` | `1` | Region profile ID used by scheduled runs. |
| `SCHEDULER_BUSINESS_PROFILE_CODE` | `food` | Business profile code used by scheduled runs. |
| `SCHEDULER_CONCURRENCY` | `5` | Concurrency target (clamped to the selected region profile's `min`/`max`) for scheduled runs. |

---

## 5. JSON Region & Business Profiles

Simulation behavior is driven by two hot-synced JSON files mounted at `/etc/phedron/config`:

### Region Profiles (`region-profiles.json`)

Each region profile defines strict geographic containment and workload guardrails:

- **Core Region Containment:** `core_city`, `allowed_cities`, and `postal_code_patterns` (`#` digit, `?` uppercase letter) ensure both newly generated Faker customers and reused PostgreSQL customers strictly match that city and postal zone (for example, `Madrid` never generates or reuses `Barcelona`, `Graz`, or `Paris` addresses).
- **Concurrent Shoppers (`concurrent_shoppers`):** Per-region `{ "min", "max", "default" }` bounds controlling the UI slider and enforced by the backend API.
- **Max Orders (`max_orders`):** Maximum orders allowed per simulation run (`null` = unlimited; minimum `1` when set).

### Business Profiles (`business-profiles.json`)

Each business profile controls basket assortment and order line sizing (starting with **`Food`**):

- **Article Filtering (`article_categories`):** Only active catalog articles matching the profile's configured categories are eligible for shopper baskets.
- **Average Order Lines (`average_order_lines`):** Target mean number of order lines per customer order.
- **Outlier Exceed Percentage (`outlier_exceed_percentage`, default `10%`):** Upper-tail outlier cap above the average. For example, an average of `30` lines with `50%` configured allows outlier orders up to `45` lines. Computed line counts are always rounded to a **natural number (`>= 1`)**.

---

## 6. Using the Order Manager PWA

### Navigation & App Hub

- **App Hub:** Entry workspace showing active and upcoming platform modules plus live counts of Region Profiles, Business Profiles, Catalog Articles, and Recorded Runs. Click **Open Order Manager** to configure and run simulations.
- **Order Manager:** Main simulation control panel and live execution monitor.
- **Catalog & Customers:** Searchable inspector for active PostgreSQL `articles`, regional `customers`, and the **Profiles** tab showing the live JSON Region & Business Profile definitions.
- **Run History:** Audit table of past and active `simulation_runs`. Click **Inspect Log** on any row to reload its counters and shopper transaction log in the Order Manager view.
- **Manual:** In-app copy of this guide for self-service reference.

### Order Manager Control Panel Parameters

Selecting a **Region Profile** and **Business Profile** populates regional defaults and limits before clicking **Start Simulation**:

| Parameter | Range / Options | What It Controls & What to Expect |
| :--- | :--- | :--- |
| **Region Profile** | `Madrid`, `London`, `Vienna` | Enforces core-city & postal-code containment for reused/Faker customers and applies the profile's concurrency bounds and `max_orders` limit. |
| **Business Profile** | `Food` *(JSON extensible)* | Filters eligible catalog categories and sets `average_order_lines` plus `outlier_exceed_percentage` (default `10%`) for natural-number basket sizing. |
| **Number of Orders** | `1` – `max_orders` *(or unlimited if `null`)* | Total number of virtual shopper journeys spawned during this simulation run. |
| **Concurrent Shoppers** | Slider `min` – `max` *(region default)* | Maximum parallel virtual shoppers running simultaneously via `asyncio.Semaphore`. |
| **Existing Customer Usage Rate** | Slider `0%` – `100%` | Probability that each shopper reuses an existing core-region customer from Postgres instead of generating a new regional customer via Faker. |
| **Creation Mode** | `Fast` / `Normal` | **Fast (`0s`):** Sends planning and confirmation calls immediately with zero think-time delay. **Normal (`2–12s`):** Sleeps randomized human-like intervals between browsing, line additions, and checkout. |

### What Happens During a Simulation (Virtual Shopper State Machine)

1. **Customer Selection:** Picks a random existing customer matching the region profile's core city/country/postal patterns, or synthesizes and saves a new regional customer via Faker.
2. **Basket Sizing:** Computes a natural-number line count around the Business Profile's `average_order_lines` with upper-tail outliers up to `outlier_exceed_percentage`, selecting articles from matching categories.
3. **Initial Discovery (`CustomerOrderPlanning`):** Sends line 1 with `customerOrderNo` omitted, no `selectedTimeSlot`, and no `reservationNo`. Expects `ALTERNATIVE_TIMESLOTS`; filters for slots where `available === true`, sorts chronologically, and picks the **earliest eligible slot** (or abandons immediately if none are available).
4. **Reservation Lock (`CustomerOrderPlanning`):** Sends line 1 with the chosen `selectedTimeSlot` (still without `reservationNo`). Once `OK` is returned, the returned `reservationNo` is carried on every subsequent planning call.
5. **Shopping Loop & Timeslot Conflict Reaction:** Adds remaining basket lines one by one synchronously. If the server returns `ALTERNATIVE_TIMESLOTS` mid-basket, the shopper randomly executes one of:
   - **Undo Last Modification** *(only permitted when `order_lines > 1`)* — reverts the last line to preserve the current timeslot.
   - **Switch Timeslot** — selects an alternative `available === true` timeslot and continues shopping.
   - **Abort Reservation** — calls `POST /customer-order-planning/ReservationAbort` and marks the journey aborted.
6. **Checkout (`CustomerOrderPlanningConfirm`):** Converts the reserved basket into a confirmed customer order.

### HTTP Interface Response Control Rules

| HTTP Status | Backend Action | Effect on Counters |
| :--- | :--- | :--- |
| `400` | Immediate abort intervention (calls `ReservationAbort` if a reservation exists). | Increments **Aborted / Abandoned**. |
| `401`, `403` | Obtains a fresh OAuth2 token (deduplicated across concurrent shoppers) and retries up to **3 times**. | Increments **Failed** if retries exhaust. |
| `408`, `5xx` | Exponential-backoff delayed retries (refreshing token if needed) up to **3 times**. | Increments **Failed** if retries exhaust. |
| Other `4xx` | Immediately abandons the order (quietly releases any reservation). | Increments **Failed**. |

### Live Progress & Counters

While a run is active, the right-hand panel polls `GET /api/simulations/{id}` every 1.5 seconds and displays:

- **Progress Bar:** `(Orders Confirmed + Aborted + Failed) / Number of Orders`.
- **Orders Confirmed / Aborted / Failed:** Outcome totals across all virtual shoppers.
- **New Customers (Faker) / Reused Customers:** Live breakdown of synthetic customer creation vs. database reuse.
- **Timeslot Adjustments:** Count of mid-basket `ALTERNATIVE_TIMESLOTS` conflicts negotiated.
- **Shopper Transaction Log:** Chronological feed of each shopper's `RESERVATION_ACQUIRED`, `TIMESLOT_UNDO_LINE`, `TIMESLOT_SWITCHED`, `RESERVATION_ABORT`, `ABORT_INTERVENTION`, `OMS_HTTP_ABANDONED`, and `ORDER_CONFIRMED` events. Click **Stop** at any time to cancel remaining shoppers cleanly.
