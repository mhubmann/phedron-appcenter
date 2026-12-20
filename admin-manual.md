# Phedron Order Manager & Shopper Simulation Platform — Administrator & Operations Manual

This manual (`admin-manual.md`, `en-US` only) documents container orchestration, secrets management, TLS 1.3+ certificate lifecycle, Keycloak OIDC/OAuth2 authorization, external OMS CloudEvents gateway integration, CI/CD BOM attestations, and JSON profile contracts for administrators and platform operators.

> **Security Note:** This administrator manual is intended for repository and operations personnel only and is not exposed inside the end-user web application. End-user instructions live in `user_manual.md` and the localized in-app language packs.

---

### Quick Start

Before starting, copy `.env.example` to `.env` and replace the placeholder
PostgreSQL, Keycloak, OMS, and CloudEvents values. `POSTGRES_DSN` must match the
database credentials and use the Compose service name `postgres`.

Generate local TLS files and start the stack:

```sh
./certs/generate-dev-certs.sh
docker compose up --build -d
```

For RHEL/Podman, use `podman compose up --build -d`. The PWA is exposed on
`https://localhost:8080` and the backend API on `https://localhost:8443` by
default. Use `docker compose ps` or `podman compose ps` to verify the services.
Stop the stack with `down`; add `-v` only when the persisted PostgreSQL volume
should also be deleted.

## 1. Container Architecture & RHEL 10.3 (Podman) Deployment

The platform runs as four standard OCI containers orchestrated via `docker-compose.yml` (compatible with `podman compose` on RHEL 10.3):

| Service | Image / Build | Port | Purpose |
| :--- | :--- | :--- | :--- |
| `postgres` | `docker.io/library/postgres:16-alpine` | `5432` (internal) | Stores `area_profiles`, `business_profiles`, `articles`, synthetic/reused `customers`, and `simulation_runs`. |
| `db-grpc` | `ghcr.io/<owner>/<repo>-db-grpc:latest` | `50051` (internal HTTP/2 gRPC) | High-performance async `grpc.aio` + Protobuf data gateway backed by a persistent `asyncpg` pool to PostgreSQL and JSON profile synchronization. |
| `backend` | `ghcr.io/<owner>/<repo>-backend:latest` | `8443` (HTTPS) | FastAPI control API, Keycloak JWT/UserInfo authorizer, and concurrent virtual shopper engine (internal **gRPC/Protobuf** to `db-grpc`; external **REST/JSON** to OMS). |
| `frontend` | `ghcr.io/<owner>/<repo>-frontend:latest` | `8080` (HTTP/Nginx) | Installable React PWA with startup runtime environment injection (`/env-config.js`). |

### Internal gRPC vs. External REST/JSON Transport

- **External OMS Gateway:** Calls configurable order-planning, order-confirmation, and reservation-abort endpoints over HTTPS **REST with JSON payloads** and CloudEvents headers.
- **Internal Database Layer:** Because PostgreSQL natively communicates via its binary wire protocol rather than gRPC directly, `db-grpc` sits directly in front of PostgreSQL with a warm `asyncpg` connection pool and exposes typed **HTTP/2 binary Protobuf gRPC** RPCs (`phedron.db.v1.PhedronDatabaseService`) to the backend.
- **Normalized Customer Domain Model (`Customer` 1.0.1):** PostgreSQL stores immutable unique `customer_no` (`^[A-Za-z0-9_-]{1,64}$`), `customer_type` (`PRIVATE`, `BUSINESS`, `GOVERNMENTAL`), `customer_classification` (`AX`–`CZ`), `region_profiles` (`JSONB`), and `0..N` child rows in `customer_addresses` (`firstName`, `lastName`, `street`, `houseNo`, `postalCode`, `placeName`, `country`, optional `geoLocation` latitude/longitude, `addressDetail`, `instructions`). Exposed internally over gRPC (`CreateCustomer`, `GetCustomerByNo`, `ListCustomers`, `PickEligibleCustomers`) and via authenticated REST endpoints (`POST /api/customers` returning `201`/`400`/`409`, `GET /api/customers/{customerNo}` returning `200`/`404`).

### SELinux & Volume Mounts on RHEL 10.3

All bind-mounted host volumes in `docker-compose.yml` use the `:Z` (or `:ro,Z`) SELinux relabeling suffix so rootless Podman containers can read/write safely under enforcing SELinux:

- `./db/init.sql:/docker-entrypoint-initdb.d/init.sql:Z` — Initializes tables and seeds `Madrid`, `London`, `Vienna`, `Ciudad de México`, ISIC-classified Business Profiles (`E-com: Food`, `E-com: Fashion`, `Wholesale: Pharma`, `Wholesale: Cash'n'Carry`), plus 81 temperature-classified catalog articles on first database start.
- `${HOST_CERTS_DIR:-./certs}:/etc/phedron/certs:ro,Z` — Mounts the TLS certificate and private key read-only into `backend` and `db-grpc`.
- `${HOST_PROFILES_DIR:-./backend/config}:/etc/phedron/config:ro,Z` — Mounts per-country region configs (`regions/*.json`) and per-ISIC-division business configs (`businesses/*.json`) read-only into `db-grpc` and `backend`.

### Runtime Configuration Without Rebuilding

All containers read settings from `.env` / container environment variables:

- **DB Gateway (`db-grpc`):** Reads `POSTGRES_DSN` (or secret fallback), `POSTGRES_POOL_*`, `DB_GRPC_*`, and hot-syncs all `*.json` files directly under `REGION_PROFILES_DIR` and `BUSINESS_PROFILES_DIR` into PostgreSQL whenever modified.
- **Backend:** Reads environment variables and secret mounts at startup via Pydantic `Settings` and routes all persistence calls through `DB_GRPC_TARGET`.
- **Frontend PWA:** `/frontend/docker-entrypoint.sh` generates `/usr/share/nginx/html/env-config.js` (`window.__ENV__`) every time the container starts, allowing a single pre-built `ghcr.io` image to move across DEV, QA, Staging, and Production without rebuilding.

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `GITHUB_OWNER` / `GITHUB_REPO` | `org` / `order-manager-simulator` | Selects `ghcr.io/<owner>/<repo>-{backend,db-grpc,frontend}:latest` images in `docker-compose.yml`. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `oms_sim` / `...` / `order_simulator` | PostgreSQL container credentials and database name. |
| `POSTGRES_DSN` / `POSTGRES_DSN_FILE` | `postgresql+asyncpg://...` / *(empty)* | PostgreSQL connection string used by `db-grpc` (leave `POSTGRES_DSN` empty to resolve from `POSTGRES_DSN_FILE` or container secrets store). |
| `POSTGRES_POOL_MIN_SIZE` / `POSTGRES_POOL_MAX_SIZE` | `5` / `30` | Minimum and maximum pooled connections held by `db-grpc` against PostgreSQL. |
| `DB_GRPC_TARGET` / `DB_GRPC_PORT` | `db-grpc:50051` / `50051` | Internal HTTP/2 gRPC target address and listening port for PostgreSQL operations. |
| `DB_GRPC_TLS_ENABLED` / `DB_GRPC_TLS_CA_FILE` | `false` / *(empty)* | Enables TLS on internal gRPC channel between `backend` and `db-grpc`. |
| `SECRETS_DIR` | `/run/secrets` | Directory scanned for file-mounted container secrets when secret env vars are kept empty. |
| `HOST_PROFILES_DIR` | `./backend/config` | Host folder containing JSON profile configs mounted into `/etc/phedron/config:ro,Z`. |
| `REGION_PROFILES_DIR` | `/etc/phedron/config/regions` | Directory of region config files; all `*.json` files directly under this directory (`at.json`, `es.json`, `gb.json`, `mx.json`, etc.) are loaded into PostgreSQL. |
| `BUSINESS_PROFILES_DIR` | `/etc/phedron/config/businesses` | Directory of business config files; all `*.json` files directly under this directory (`retail-div47.json`, `wholesale-div46.json`, etc.) are loaded into PostgreSQL. |
| `ARTICLES_INGEST_FILE` | `/etc/phedron/config/articles/articles.json` | Provisioned JSON catalog file (81 temperature-classified SKUs) ingested during Admin DB Initialization. |
| `API_BASE_URL` | `https://localhost:8443` | Backend HTTPS URL injected into the PWA via `/env-config.js`. |
| `CORS_ORIGINS` | `https://localhost:8080,http://localhost:8080` | Comma-separated allowed origins for FastAPI CORS middleware. |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8443` / `8080` | Host port mappings exposed by Podman / Docker Compose. |

### Automated SBOM + AI-BOM, Container Attestations & Immutable Release `bom.json`

Every build run in `.github/workflows/build-and-push.yml` produces a unified **CycloneDX v1.6** document combining the container software inventory (**SBOM**) and AI/synthetic-data inventory (**AI-BOM**):

- **Per-Container SBOM + AI-BOM & OCI Attestations:** Syft (`anchore/sbom-action`) scans each pushed GHCR image digest (`backend`, `db-grpc`, `frontend`), and `.github/scripts/generate_bom.py` enriches it with AI-BOM metadata (`machine-learning-model` cards, AI SDK discovery, `Faker` stochastic shopper generators, and profile dataset hashes). GitHub Actions attaches both the CycloneDX BOM (`actions/attest-sbom@v4`) and SLSA build provenance (`actions/attest-build-provenance@v4`) directly to each container digest in `ghcr.io`.
- **Unified `bom.json` & Immutable Release Assets:** The downstream `finalize-bom-release` job merges all three service BOMs into a single `bom.json` + `bom.json.sha256` artifact. On version tags (`v*`) or published GitHub Releases, it uploads `bom.json` and `bom.json.sha256` **without overwrite (`--clobber` disabled)** and refuses to replace an existing asset so release BOMs remain immutable.
- **Verification:** Verify container attestations via `gh attestation verify oci://ghcr.io/<owner>/<repo>-backend:latest --owner <owner>` and verify release downloads via `sha256sum -c bom.json.sha256`.

---

## 2. Secrets Management (.env, Podman & Kubernetes)

Backend and data-gateway secrets—such as `OMS_CLIENT_SECRET` (in `backend`) and `POSTGRES_DSN` (in `db-grpc`)—support both **plaintext `.env` input** for quick local development and **container secrets store fallback** for production Podman and Kubernetes deployments.

### Resolution Order & Behavior

1. **Plaintext `.env` or Environment Variable:** If `OMS_CLIENT_SECRET` (or `POSTGRES_DSN`) has a non-empty value in `.env` or the container environment (including Kubernetes `secretKeyRef` env injection or `podman run --secret ...,type=env`), the service uses that value directly.
2. **Explicit `*_FILE` Path (when `.env` value is empty or omitted):** If the plaintext variable is kept empty (e.g., `OMS_CLIENT_SECRET=` in `.env`) and `OMS_CLIENT_SECRET_FILE` (or `POSTGRES_DSN_FILE`) is set, the container reads that file and strips trailing newlines.
3. **Container Secrets Store Fallback (`SECRETS_DIR`):** If both the plaintext variable and `*_FILE` are empty, the service searches `SECRETS_DIR` (default `/run/secrets`) and `/var/run/secrets` for any of:
   - Exact uppercase name: `OMS_CLIENT_SECRET` (or `POSTGRES_DSN`)
   - Lowercase snake_case name: `oms_client_secret` (or `postgres_dsn`)
   - Lowercase kebab-case name: `oms-client-secret` (or `postgres-dsn`)
4. **Fail-Fast Validation:** If no non-empty secret is resolved across `.env`, environment variables, `*_FILE`, or the container secrets store, startup aborts immediately with an explicit configuration error. Secret fields are excluded from `repr(settings)` so they are not exposed in diagnostic object dumps.

### Podman Secrets Store (RHEL 10.3 / `podman secret` & Compose)

Keep `OMS_CLIENT_SECRET=` empty in `.env` so Podman supplies the credential at `/run/secrets/oms_client_secret`.

- **Create a secret** *(use `printf '%s'` to avoid trailing newlines and shell history expansion)*:

```bash
printf '%s' 'your-oms-client-secret' | podman secret create oms_client_secret -
```

- **Attach to containers:**
  - *Single container (`podman run`):* pass `--secret oms_client_secret` (mounts `/run/secrets/oms_client_secret`) or `--secret oms_client_secret,type=env,target=OMS_CLIENT_SECRET`.
  - *Compose (`docker-compose.yml`):* add `secrets: [oms_client_secret]` under `services.backend` and uncomment the top-level `secrets:` block at the bottom of `docker-compose.yml`, then run `podman compose up -d`.
- **Modify (rotate) a secret:** Podman secrets are immutable once created. Replace the secret (or create a versioned name such as `oms_client_secret_v2` and update the target mount to `oms_client_secret`) and recreate the container so `backend` loads the updated credential:

```bash
podman secret rm oms_client_secret
printf '%s' 'your-new-oms-client-secret' | podman secret create oms_client_secret -
podman compose up -d --force-recreate backend
```

- **Remove a secret:** Detach it from `services.backend` (or remove the container) first, then delete the stored secret:

```bash
podman secret rm oms_client_secret
```

### Kubernetes Secrets (`kubectl`)

In Kubernetes, leave `OMS_CLIENT_SECRET` omitted or empty in ConfigMaps/`.env` and inject the `Secret` either via `volumeMounts` at `/run/secrets` (auto-detected by `SECRETS_DIR=/run/secrets`) or via `envFrom` / `valueFrom.secretKeyRef`.

- **Create a secret:**

```bash
kubectl create secret generic phedron-secrets \
  --from-literal=OMS_CLIENT_SECRET='your-oms-client-secret'
```

- **Mount or inject into the `backend` Pod spec:** Mount the secret volume at `/run/secrets` (so `/run/secrets/OMS_CLIENT_SECRET` is picked up automatically) or reference `secretKeyRef` under `env:`.
- **Modify (rotate) a secret:** Re-apply the Secret manifest and restart the deployment so running Pods pick up the new value:

```bash
kubectl create secret generic phedron-secrets \
  --from-literal=OMS_CLIENT_SECRET='your-new-oms-client-secret' \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deployment/phedron-backend
```

- **Remove a secret:** Remove the `secretKeyRef` or `volumes`/`volumeMounts` reference from the Deployment first so new Pods do not fail scheduling, then delete the Secret:

```bash
kubectl delete secret phedron-secrets
```

---

## 3. TLS 1.3+ Certificates & Runtime Certificate Exchange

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

## 4. Keycloak Authentication, UserInfo Permissions & Session Lifecycle

User access uses **OIDC (Authorization Code Flow + PKCE)** for authentication and **OAuth2 Bearer tokens** for authorization. **No user PII or permission profiles are persisted** in browser localStorage, IndexedDB, or PostgreSQL—user data remains strictly transient in memory.

### Keycloak & Session Variables

| Variable | Example | Description |
| :--- | :--- | :--- |
| `KEYCLOAK_URL` | `https://sso.example.com` | Base URL of the self-hosted Keycloak server. |
| `KEYCLOAK_REALM` | `order-manager` | Keycloak realm name. |
| `KEYCLOAK_CLIENT_ID` | `order-manager-pwa` | Public OIDC PKCE client ID used by the PWA and verified (`azp`/`aud`) by the backend. |
| `KEYCLOAK_AUDIENCE` | `order-manager-pwa` | Optional explicit `aud` claim check on backend JWT verification. |
| `ORDER_MANAGER_RESOURCE_ID` | `order-manager` | Client/application resource key inspected in Keycloak UserInfo `resource_access`. |
| `ORDER_MANAGER_ROLE` | `operator` | Required permission profile role for Order Manager, Catalog, and Run History access. |
| `ADMIN_ROLE` | `pac-admin` | Phedron Application Center administrator role granting exclusive visibility and API access to the Admin section (`DB Init` & `DB Reorg`). |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `900` | Inactivity timeout (seconds) before tokens are revoked and the session terminates. |

### Group-to-Role Orchestration via UserInfo (Not ID Token)

- Permissions are **queried from Keycloak's `/protocol/openid-connect/userinfo` endpoint** by both the PWA and the FastAPI backend—never extracted from ID tokens.
- In Keycloak, map your operator groups to **`operator`** and platform administrator groups to **`pac-admin`** under the `order-manager` client (or `KEYCLOAK_CLIENT_ID`), and enable the UserInfo mapper so `resource_access.<resource>.roles` (or `roles` / `permissions`) includes those roles.
- Users without the required role are denied access (`403 Forbidden` on API calls). The **Admin** navigation entry and view are completely hidden in the PWA unless **`pac-admin`** is granted in UserInfo, and every `/api/admin/*` endpoint enforces `pac-admin` independently on the backend.

### Active Refresh, Inactivity Revocation & Logout

- **Active Sessions:** While the user interacts with the PWA (`pointerdown`, `keydown`, `scroll`, `touchstart`), OAuth2 access tokens are refreshed proactively **45 seconds** before expiry and UserInfo permissions are re-verified.
- **Inactivity Termination:** When idle time reaches `SESSION_IDLE_TIMEOUT_SECONDS`, the PWA revokes tokens at Keycloak's `/protocol/openid-connect/revoke` endpoint, sends a `/logout` signal, clears all transient memory state, and displays a Session Terminated prompt.
- **Manual Log Out:** Clicking **Log Off** in the user menu clears transient state, revokes the refresh token, and redirects through Keycloak's OIDC end-session endpoint.

---

## 5. External OMS Gateway, CloudEvents Headers & Protocol Rules

The backend communicates with the external **OMS REST Gateway** using an async-safe singleton `OMSTokenManager` (OAuth2 `client_credentials`, proactive refresh 45 seconds before expiry). Internal target endpoints, header names, and CloudEvents `ce-type` identifiers are non-hardcoded and configured purely at deployment time via private environment variables.

### OMS & Credential Variables

| Variable | Description |
| :--- | :--- |
| `OMS_API_BASE_URL` | Internal OMS gateway base URL (e.g., `https://oms.internal.example.com/v9`; supply real internal endpoints via private `.env` / deployment secrets only). |
| `OMS_OAUTH_TOKEN_URL` | Internal OAuth2 token endpoint for client-credentials authentication (e.g., `https://sso.internal.example.com/realms/oms/protocol/openid-connect/token`). |
| `OMS_CLIENT_ID` / `OMS_CLIENT_SECRET` | External OMS OAuth2 client credentials (backend only; never exposed to browser). Keep `OMS_CLIENT_SECRET=` empty in `.env` to load from `OMS_CLIENT_SECRET_FILE` or the Podman/Kubernetes secrets store (see Section 2). |
| `OMS_CLIENT_SECRET_FILE` | Optional explicit path to a file containing `OMS_CLIENT_SECRET` when not passed in `.env` or `/run/secrets`. |
| `OMS_OAUTH_SCOPE` | Space-separated OAuth2 scopes (e.g., `openid email profile`). |
| `OMS_CLIENT_NO` | Warehouse client identifier sent in order and confirmation/abort payloads. |
| `OMS_BUSINESS_CASE_NO` | Order business case identifier sent in order payloads. |
| `OMS_PLANNING_PATH` / `OMS_CONFIRM_PATH` / `OMS_ABORT_PATH` | Configurable relative HTTP paths for planning (`/orders/plan`), confirmation (`/orders/confirm`), and abort (`/orders/abort`) calls. Override privately in `.env` for internal target contracts. |
| `OMS_REQUEST_TIMEOUT_SECONDS` | HTTP request timeout in seconds (`30.0` default). |

### Standard & Configurable Custom HTTP Headers

Every request sent by `OMSClient` includes standard HTTP and CloudEvents envelope headers plus any arbitrary custom headers configured via `OMS_CUSTOM_HEADERS` (or mounted via `OMS_CUSTOM_HEADERS_FILE` / container secrets store `/run/secrets/oms_custom_headers` when `OMS_CUSTOM_HEADERS=` is empty):

| Header / Setting | Source | Description |
| :--- | :--- | :--- |
| `Authorization` / `Content-Type` / `Accept` | `OMSTokenManager` / Fixed | OAuth2 `Bearer` token and `application/json` content negotiation (cannot be overridden by custom headers). |
| `ce-id` | Auto-generated UUID v4 | Unique UUID identifying each HTTP request event. |
| `ce-source` | `OMS_CE_SOURCE` | Event producer URI (default `urn:phedron:order-simulator`; omitted if empty). |
| `ce-time` | Auto UTC ISO-8601 | Request timestamp in UTC. |
| `ce-type` | `OMS_CE_TYPE_PLANNING`, `OMS_CE_TYPE_CONFIRM`, `OMS_CE_TYPE_ABORT` | Configurable CloudEvents message type per endpoint operation (omitted if empty). |
| Custom HTTP headers | `OMS_CUSTOM_HEADERS` / `OMS_CUSTOM_HEADERS_FILE` | Arbitrary key/value pairs applied to every OMS request, supplied either as a JSON object (`{"X-Header":"value"}`, list values joined with `,`) or semicolon/newline-delimited `Header=Value` pairs. Values are excluded from `repr(settings)`. |

### Background Scheduler Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SCHEDULER_ENABLED` | `false` | Enables periodic automatic simulation runs in the backend. |
| `SCHEDULER_INTERVAL_SECONDS` | `300` | Seconds between scheduled simulation runs. |
| `SCHEDULER_AREA_PROFILE_ID` | `1` | Region profile ID used by scheduled runs. |
| `SCHEDULER_BUSINESS_PROFILE_CODE` | `ecom_food` | Business profile code used by scheduled runs. |
| `SCHEDULER_CONCURRENCY` | `5` | Concurrency target (clamped to the selected region profile's `min`/`max`) for scheduled runs. |

### Virtual Shopper Protocol & HTTP Response Control Rules

1. **Initial Discovery (Planning Endpoint):** Sends line 1 with `customerOrderNo` omitted, no `selectedTimeSlot`, and no `reservationNo`. Expects `ALTERNATIVE_TIMESLOTS`; filters for slots where `available === true`, sorts chronologically, and picks the **earliest eligible slot** (or abandons immediately if none are available).
2. **Reservation Lock (Planning Endpoint):** Sends line 1 with the chosen `selectedTimeSlot` (still without `reservationNo`). Once `OK` is returned, the returned `reservationNo` is carried on every subsequent planning call.
3. **Shopping Loop & Conflict Reaction:** Adds remaining basket lines sequentially; on mid-basket `ALTERNATIVE_TIMESLOTS`, randomly executes **Undo Last Modification** (`order_lines > 1`), **Switch Timeslot**, or **Abort Reservation** (via `OMS_ABORT_PATH`).
4. **Checkout (Confirmation Endpoint):** Converts the reserved basket into a confirmed customer order via `OMS_CONFIRM_PATH`.

| HTTP Status | Backend Action | Effect on Counters |
| :--- | :--- | :--- |
| `400` | Immediate abort intervention (calls `OMS_ABORT_PATH` if a reservation exists). | Increments **Aborted / Abandoned**. |
| `401`, `403` | Obtains a fresh OAuth2 token (deduplicated across concurrent shoppers) and retries up to **3 times**. | Increments **Failed** if retries exhaust. |
| `408`, `5xx` | Exponential-backoff delayed retries (refreshing token if needed) up to **3 times**. | Increments **Failed** if retries exhaust. |
| Other `4xx` | Immediately abandons the order (quietly releases any reservation). | Increments **Failed**. |

---

## 6. JSON Region & Business Profiles

Simulation behavior is driven by two hot-synced JSON config directories mounted under `/etc/phedron/config`:

### Region Profiles (Per-Country `regions/*.json` or Single JSON)

Region profiles follow the **`regionprofile.v1`** Protobuf contract (`RegionProfile`, `AllowedCity`, `ConcurrentShoppers`, `DeliveryMode`, and `RegionProfileService` RPCs `GetRegionProfile`, `ListRegionProfiles`, and `UpsertRegionProfile` on `db-grpc`):

- **Directory Scanning (`REGION_PROFILES_DIR`):** `db-grpc` automatically loads and hot-syncs **all `*.json` files laying directly under `REGION_PROFILES_DIR`** (default `/etc/phedron/config/regions`: `at.json` for Vienna, `es.json` for Madrid & surrounding municipalities, `gb.json` for London, `mx.json` for Ciudad de México & Valley of Mexico municipalities; subdirectories are ignored). Each `.json` file may contain `{ "version": "1.0", "profiles": [...] }`, a JSON array `[...]`, or a single profile object, provided profile `code` values remain unique across the directory.
- **Per-City Containment (`allowed_cities`):** Each entry in `allowed_cities` defines `{ "name": "<city>", "postal_code_patterns": [...] }` (`#` digit, `?` uppercase letter), guaranteeing reused and newly generated Faker customers strictly match both that municipality and that municipality's exact postal patterns.
- **Concurrent Shoppers (`concurrent_shoppers`):** Per-region `{ "min", "max", "default_value" }` bounds controlling the UI slider and enforced by the backend API.
- **Max Orders (`max_orders`):** `optional int64` cap (`null` = unlimited, `0` = orders disabled, or positive integer).
- **Default Delivery Mode (`default_mode`):** `fast` (`0s`), `normal` (`2–12s`), or `slow` (`12–30s`).

### Business Profiles (Per-ISIC-Division `businesses/*.json` or Single JSON)

Business profiles follow the **`supplychain.config.v1` (`v1.1`)** Protobuf contract (`BusinessProfilesConfig`, `BusinessProfile`, `ProfileType`, `IsicDivisionName`, `ChannelType`, `TemperatureContribution`, and `TemperatureClass` enum) and are organized by **ISIC Trade Division** under `/etc/phedron/config/businesses/`:

- **Per-Division Split (`businesses/*.json`):**
  - `retail-div47.json` (ISIC Division `47` — `RETAIL`): `ecom_food` (**E-com: Food**, ISIC `4711`, `B2C`, avg `14` lines `+15%`, Ambient `45%` / Chilled `35%` / Frozen `20%`) and `ecom_fashion` (**E-com: Fashion**, ISIC `4771`, `B2C`, avg `3` lines `+25%`, Ambient `100%`).
  - `wholesale-div46.json` (ISIC Division `46` — `WHOLESALE`): `wholesale_pharma` (**Wholesale: Pharma**, ISIC `4649`, `B2B`, avg `25` lines `+15%`, Ambient `70%` / Chilled `25%` / Frozen `5%`) and `wholesale_cash_and_carry` (**Wholesale: Cash'n'Carry**, ISIC `4630`, `B2B`, avg `35` lines `+20%`, Ambient `50%` / Chilled `30%` / Frozen `20%`).
- **ISIC Classification & Channel (`profile_type`):** Captures `isic_division_name` (`RETAIL` or `WHOLESALE`), 2-digit `isic_division_code` (`47` or `46`), official 4-digit `isic_subdivision_code` & `isic_subdivision_name`, and commercial `channel_type` (`B2B`, `B2C`, or `OMNI`). When generating new Faker customers, `channel_type` weights synthetic `customerType` (`B2B` favors `BUSINESS`, `B2C` favors `PRIVATE`, `OMNI` mixes `PRIVATE`/`BUSINESS`/`GOVERNMENTAL`).
- **Article Filtering (`article_categories`):** Only active catalog articles matching the profile's configured categories are eligible for shopper baskets.
- **Average Order Lines (`average_order_lines`):** Target mean number of order lines per customer order.
- **Outlier Exceed Percentage (`outlier_exceed_percentage`, default `10%`):** Upper-tail outlier cap above the average. For example, an average of `30` lines with `50%` configured allows outlier orders up to `45` lines. Computed line counts are always rounded to a **natural number (`>= 1`)**.
- **Temperature Contribution (`temperature_contribution`):** Optional list of `{ "temperature_class", "contribution_factor" }` entries (`contribution_factor` in `1..100`, total `<= 100`) spanning `AMBIENT`, `CHILLED`, `FROZEN`, `CONTROLLED_ROOM`, and `DEEP_FROZEN`. When omitted or empty, articles are assigned arbitrarily across temperature zones; if the sum is under `100`, the remaining share is allocated across all eligible zones.

---

## 7. Database Administration (`pac-admin` — DB Init & DB Reorg)

Platform administrators holding the Keycloak `ADMIN_ROLE` (`pac-admin`) gain access to the **Admin** console in the PWA (`GET /api/admin/db/status`, `POST /api/admin/db/init`, `POST /api/admin/db/reorg`, backed by `phedron.db.v1.PhedronDatabaseService` gRPC RPCs `GetDatabaseStatus`, `InitializeDatabase`, `ReorganizeDatabase`).

### DB Initialization (`InitializeDatabase`)

- **Virgin Database Detection:** A database is considered virgin only when `articles`, `customers`, and `simulation_runs` all have `0` rows. `db-grpc` provisions PostgreSQL tables and syncs JSON region/business profiles idempotently without auto-populating articles on an empty database, allowing explicit Admin DB Init on fresh deployments.
- **Git-Style Erasure Guard:** If the database already contains any records (`is_virgin = false`), direct initialization is blocked. Both the Admin UI and the `db-grpc` service require `force_reinit = true` and an exact confirmation keyword (`REINIT-DATABASE`) typed interactively before wiping `simulation_runs`, `customer_addresses`, `customers`, and `articles`. If any simulation is currently `queued` or `running`, initialization is rejected with HTTP `409 Conflict`.
- **Master Article Ingest & Empty Customers:** Catalog master records are parsed from `ARTICLES_INGEST_FILE` (`/etc/phedron/config/articles/articles.json`, 81 SKUs across `ART-1001`–`ART-4013`) and bulk-loaded inside an atomic transaction alongside `area_profiles` and `business_profiles`. Customer tables (`customers`, `customer_addresses`) remain intentionally empty so virtual shoppers synthesize realistic regional records on demand via `Faker`.

### DB Reorganization (`ReorganizeDatabase`)

- **Retention Cutoff (`today - N days`):** Accepts an integer `retention_days` window (default **`30`**, range `0–3650`). All eligible operational records strictly older than `UTC_NOW() - N days` are removed inside an atomic CTE/delete transaction:
  - Finished `simulation_runs` (`status NOT IN ('queued', 'running')` and `COALESCE(finished_at, started_at) < cutoff_at`).
  - Stale `customers` (`created_at < cutoff_at`) together with their cascaded child `customer_addresses`.
- **Master Data Preservation & Space Reclamation:** Master tables (`area_profiles`, `business_profiles`, `articles`) are never modified or truncated during reorganization. Immediately after commit, `db-grpc` executes `VACUUM ANALYZE` on `simulation_runs`, `customer_addresses`, and `customers` outside the transaction block to reclaim PostgreSQL disk pages and refresh query planner statistics.

---

## 8. Android Wrapper App (`com.phedron.orderhub`), Biometric Offline Login & Restricted Google Play Distribution

Alongside the standard installable browser PWA, **Phedron Order Hub** ships a **Capacitor 8 Android wrapper** under `frontend/android/` (`applicationId: com.phedron.orderhub`) engineered for managed mobile devices with hardware-backed biometric unlock and non-public distribution.

### Browser PWA vs. Android Wrapper Behavior

| Capability | Browser PWA | Android Wrapper (`com.phedron.orderhub`) |
| :--- | :--- | :--- |
| **Install Prompt** | Shows browser **Install App** button (`usePWAInstall`). | Hidden automatically via `Capacitor.isNativePlatform()`. |
| **OIDC Redirect Flow** | Full-page redirect to Keycloak (`<origin>/`). | Chrome Custom Tabs (`@capacitor/browser`) + deep-link callback `com.phedron.orderhub://oauth2redirect` (`@capacitor/app`). |
| **OAuth2 Scope** | `openid profile email` (strictly transient in-memory tokens). | Adds `offline_access` when `KEYCLOAK_OFFLINE_ACCESS=true` (falls back gracefully if client disables `offline_access`). |
| **Idle Timeout Behavior** | Revokes session and terminates cleanly. | When **Biometric Unlock** is enrolled, clears active in-memory session and shows the native **Biometric Lock** screen so the operator can resume quickly without losing the idle boundary. |
| **Manual Log Off** | Revokes tokens and ends Keycloak SSO session. | Revokes tokens, clears transient memory, wipes the hardware biometric vault (`BiometricVault.clear()`), and removes Android Keystore keys. |

### Native Security & Cryptographic Architecture (`BiometricVaultPlugin`)

The custom native Capacitor plugin (`frontend/android/app/src/main/java/com/phedron/orderhub/BiometricVaultPlugin.java`, registered in `MainActivity.java`) never stores plaintext refresh tokens on disk:

1. **Hardware Key Pair:** Generates a non-exportable **RSA-2048 OAEP (`SHA-256` / `MGF1-SHA1`)** key pair (`PHEDRON_OFFLINE_VAULT_RSA_V1`) inside `AndroidKeyStore` with `setUserAuthenticationRequired(true)` (`BIOMETRIC_STRONG`) and `setInvalidatedByBiometricEnrollment(true)`. Adding or changing device fingerprints invalidates the vault automatically (`KeyPermanentlyInvalidatedException`).
2. **Hybrid Envelope & Silent Rotation:** The offline refresh token is encrypted using an ephemeral **AES-256-GCM** key whose raw key bytes are wrapped by the Keystore `PublicKey` (`updateTokenEnvelope`). This allows silent Keycloak refresh-token rotation while an active session runs without re-prompting the user, whereas unwrapping via the `PrivateKey` (`unlockToken`) strictly requires a fresh `BiometricPrompt` `CryptoObject` scan.
3. **Backup & Transport Hardening:** `AndroidManifest.xml` enforces `android:allowBackup="false"`, `backup_rules.xml`, and `data_extraction_rules.xml` excluding `phedron_biometric_vault.xml` from Android cloud backups and device-to-device transfers; `network_security_config.xml` disables cleartext HTTP traffic in release builds.

### Keycloak Configuration for Native Biometric Sessions

Configure the OIDC client in Keycloak (`KEYCLOAK_CLIENT_ID`, or a dedicated native client) as follows:

1. **Valid Redirect URIs:** Add `com.phedron.orderhub://oauth2redirect` (or custom `NATIVE_REDIRECT_URI`, plus optional verified HTTPS App Link `https://<host>/oauth2redirect`).
2. **Valid Post Logout Redirect URIs:** Add `com.phedron.orderhub://oauth2redirect` alongside your web origin.
3. **Client Scopes:** Ensure `offline_access` is assigned under **Optional** (or Default) client scopes so mobile users can mint offline refresh tokens while browser sessions continue using regular transient tokens.
4. **Offline Session Idle & Max Lifespan:** Under **Realm Settings → Sessions** (or client overrides), set **Offline Session Idle** (default 30 days) and optionally **Offline Session Max** to match your corporate re-authentication policy. When Keycloak expires or revokes an offline token (`invalid_grant` / `400` / `401`), the wrapper clears its vault automatically and requires a fresh SSO login.
5. **UserInfo Role Gating:** Keep `operator` (`ORDER_MANAGER_ROLE`) and `pac-admin` (`ADMIN_ROLE`) mapped into `/protocol/openid-connect/userinfo`. Even if a user installs the wrapper app, signing in without granted roles is denied cleanly.

### Building & Non-Public Google Play Distribution

**Never publish `com.phedron.orderhub` to the open Google Play Production track** while restricted to authorized personnel. Use either of Google's controlled distribution models:

1. **Play Console Closed / Internal Testing (Authorized Email Allowlist):**
   - Create the app in Google Play Console, leave **Production** empty/unpublished, and upload the signed `.aab` exclusively to **Internal Testing** (up to 100 testers) or a **Closed Testing** track.
   - Maintain a strict Google Group / tester email allowlist containing only authorized operators. Users outside the allowlist cannot find or download the listing on Google Play.
2. **Managed Google Play Private App (Enterprise MDM / Google Workspace):**
   - Distribute as an **Organization Private App** bound to your organization ID so the app is only visible inside managed work profiles / enterprise EMM catalogs.

**Build Commands & CI:**

```sh
# 1. Build web assets and sync into the Android Capacitor project
cd frontend
npm run cap:sync

# 2. Build a signed Release Android App Bundle (.aab) via Gradle (uses env vars, never committed secrets)
export PHEDRON_KEYSTORE_PATH=/secure/path/phedron-upload.jks
export PHEDRON_KEYSTORE_PASSWORD='<keystore-password>'
export PHEDRON_KEY_ALIAS='phedron-upload'
export PHEDRON_KEY_PASSWORD='<key-password>'
cd android
./gradlew bundleRelease
```

In GitHub Actions, trigger **Build Private Android Wrapper (`.aab`)** (`.github/workflows/build-android.yml`) manually (`workflow_dispatch`) or via an `android-v*` tag to download the compiled `.aab` workflow artifact (add `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and `ANDROID_KEY_PASSWORD` as repository secrets for signed Play Console uploads).

---

## 9. OpenTelemetry End-to-End Tracing, Offline PWA Queuing & CORS Security

When `OTEL_ENABLED=true`, Phedron propagates **W3C Trace Context (`traceparent` / `tracestate`)** end to end across every tier:

`Browser / Capacitor PWA` → `FastAPI backend` (HTTP server span + trace-correlated JSON logs) → outbound `HTTPX` (`Keycloak` & `OMS REST/JSON` with CloudEvents `oms.ce_id`/`oms.ce_type`) and `db-grpc` (HTTP/2 gRPC server span, health checks dropped) → `asyncpg` (PostgreSQL query spans with **`capture_parameters=False`** so raw SQL bind parameters containing customer PII are never recorded).

### Same-API Authenticated Browser Proxy & Offline PWA Queue

- **No Public Collector Exposure:** Browser clients never talk directly to the OpenTelemetry Collector and never receive `OTEL_EXPORTER_OTLP_ENDPOINT` or `OTEL_EXPORTER_OTLP_HEADERS` in `window.__ENV__`. Instead, client spans post to the authenticated backend proxy **`POST /api/telemetry/v1/traces`** (`Authorization: Bearer <token>`, rate-limited per user, strict `application/json`, size/span caps, hex ID & timestamp validation, sensitive attribute scrubbing, and pinned `service.name="phedron-frontend"`).
- **Offline Buffering:** Browser spans are queued in a bounded IndexedDB store (`phedron_otel_queue`, max **500 spans**, **24-hour TTL**, FIFO eviction, in-memory fallback if IndexedDB is unavailable). Queued batches flush automatically on `online`, `visibilitychange` (`keepalive: true` when hidden), sign-in, and every **15 seconds**. On network outages, `401`, `429`, or collector `503`, spans remain queued until recovery; malformed `400`/`413` batches are discarded.
- **CORS & Header Propagation Policy:** Wildcard `*` origins are rejected in `CORS_ORIGINS` (explicit `https://`, `http://`, or `capacitor://` origins required). The backend permits only `GET`, `POST`, `OPTIONS` with headers `Authorization`, `Content-Type`, `Accept`, `traceparent`, `tracestate`, and `baggage`, exposing `traceparent`, `X-Trace-Id`, and `Retry-After`. The browser only injects `traceparent` on relative `/api/*` paths or the exact configured `API_BASE_URL` origin — never on Keycloak or third-party endpoints.

### Running the Optional Internal Collector

Start the bundled collector on the private `oms_sim_net` network (no public ports exposed) using the `observability` Compose profile:

```sh
OTEL_ENABLED=true docker compose --profile observability up -d
```

Customize upstream export (Tempo, Jaeger, or SaaS OTLP/HTTP) in `otel/otel-collector-config.yaml` and supply collector auth headers server-side via `OTEL_EXPORTER_OTLP_HEADERS` or `OTEL_EXPORTER_OTLP_HEADERS_FILE` (`/run/secrets/otel_exporter_otlp_headers`).

---

## 10. UI Icon Standard & Server Disconnected Indicator

- **Approved Icon Sources (Commercial-Use Safe):** All UI icons are bundled locally from a small set of packaged sources so the UX stays visually uniform and reliable offline: `lucide-react` (**ISC License**) for standard UI controls, and **SVG Repo — Modern UI Icons** by Templarian (**Public Domain / PD License**) for specialized infrastructure glyphs (registered in `frontend/src/assets/icons/README.md`). Icons are never hotlinked at runtime.
- **Server Disconnected State:** When the browser goes offline or backend/service requests fail with a network error or gateway outage (`502`/`503`/`504`), the PWA displays a localized **Server Disconnected** notice accompanied by the locally bundled SVG Repo `#370383` (`network-server-disconnect`) icon, automatically re-probes `GET /health` every 15 seconds while online, and offers a manual **Retry** button that refreshes workspace data on recovery.

---

## 11. Structured Container Logging (NDJSON)

All application containers emit single-line **NDJSON** (one JSON object per line) to `stdout`/`stderr` **independently of OpenTelemetry** (`OTEL_ENABLED=false` and `OTEL_LOG_CORRELATION=false` still produce structured JSON logs).

### Canonical Field Schema

| Field | Format | Description |
| :--- | :--- | :--- |
| `timestamp` | RFC 3339 UTC (`YYYY-MM-DDTHH:MM:SS.sssZ` / `$time_iso8601`) | Event timestamp in UTC |
| `level` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` | Normalized severity |
| `service` | String (e.g. `phedron-backend`, `phedron-db-grpc`, `phedron-frontend`) | Container service identifier (`SERVICE_NAME`) |
| `message` | String | Human-readable single-line event message |

Optional structured fields are included when relevant:
- `logger` (Python logger name), `exception` / `stack` (JSON-escaped so every record stays strictly one line)
- `http_method`, `http_path` (query strings stripped to avoid leaking tokens/PII), `http_status`, `remote_addr`, plus `bytes_sent`, `request_time_s`, `user_agent` on nginx
- `trace_id`, `span_id` (attached automatically **only** when OpenTelemetry is enabled and a valid span is active)

### Stream Routing

- **`backend` & `db-grpc` (Python):** `DEBUG`/`INFO` → `stdout`; `WARNING`/`ERROR`/`CRITICAL` → `stderr`. Uvicorn startup, error, and access logs use the same NDJSON schema.
- **`frontend` (nginx + entrypoint):** Entrypoint startup logs emit NDJSON to `stdout` (`INFO`) / `stderr` (`WARNING`+). nginx access logs use native `escape=json` NDJSON (`2xx`/`3xx` as `INFO` → `/dev/stdout`; `4xx` as `WARNING` and `5xx` as `ERROR` → `/dev/stderr`). Note: nginx's `error_log` directive does not natively support JSON templates and writes warnings/errors directly to `/dev/stderr`.
- **`otel-collector` (optional profile):** Configured with `service.telemetry.logs.encoding: json`.
- **`postgres` (PostgreSQL 16):** Writes UTC-timestamped logs directly to `stderr` (`log_timezone=UTC`, `log_line_prefix='%m [%p] %q%u@%d '`). Native PostgreSQL `jsonlog` requires `logging_collector=on` and writes `.json` files to `log_directory` rather than `stderr`, so file-based `jsonlog` should be enabled only when paired with a log-shipping agent tailing the log directory.

### Configuration

- `LOG_LEVEL` (default `INFO`) — controls `backend` and `db-grpc` log verbosity.
- `BACKEND_SERVICE_NAME`, `DB_GRPC_SERVICE_NAME`, `FRONTEND_SERVICE_NAME` — override the emitted `service` field independently of OpenTelemetry.

---

## 12. Reverse Proxy, mTLS & CrowdSec App-Level Security Wrapper

Phedron runs behind a reverse proxy or load balancer in production (and can also run directly exposed in small labs). Without altering Keycloak IdP internals, the backend provides an in-app **CrowdSec wrapper** and emits machine-readable security events for direct CrowdSec ingestion.

### 1. Frontend & Capacitor Origin / Ban UX Protections
- **Public PKCE Client:** Browser PWA and Capacitor Android wrapper use Authorization Code Flow + PKCE (`S256`) via system browser (`@capacitor/browser` Custom Tabs) with zero embedded `client_secret`.
- **Strict Origins:** `CORS_ORIGINS` rejects wildcard `*` and explicitly allowlists your web origin alongside Capacitor origins (`https://localhost`, `capacitor://localhost`). Any `/api/*` request supplying an unapproved `Origin` header is rejected with HTTP `403` and emits `bad_origin`.
- **Ban & Re-Auth UX:** `apiClient` intercepts HTTP `401` and security-block HTTP `403` (`X-Auth-Block-Reason: crowdsec_ban | bad_origin | integrity_failed`) responses globally, stops background polling immediately, displays a localized blocked or session-expired screen across all 5 locales, and uses a bounded `sessionStorage` redirect guard to prevent infinite OAuth redirect loops.

### 2. Trusted Proxy Real Client IP & mTLS
- **Real Client IP (`TRUSTED_PROXY_CIDRS`):** Leave empty when directly exposed (lab mode) so `X-Forwarded-For` and `CF-Connecting-IP` are ignored. Behind a reverse proxy/load balancer, configure the proxy CIDRs (e.g. `127.0.0.1/32,10.0.0.0/8,172.16.0.0/12`). The backend evaluates `CF-Connecting-IP` first, then walks `X-Forwarded-For` from **right to left** skipping trusted proxy hops so spoofed client headers are ignored.
- **mTLS Transport Auth:**
  - **Incoming backend TLS:** Set `TLS_REQUIRE_CLIENT_CERT=true` and `TLS_CA_FILE=<ca.crt>` to require client certificates from the reverse proxy or internal callers.
  - **Internal `backend` → `db-grpc`:** Enable `DB_GRPC_TLS_ENABLED=true`, set `DB_GRPC_TLS_REQUIRE_CLIENT_AUTH=true` on `db-grpc`, and supply `DB_GRPC_TLS_CLIENT_CERT_FILE` / `DB_GRPC_TLS_CLIENT_KEY_FILE` on `backend`.
  - **Backend → CrowdSec LAPI:** Provide `CROWDSEC_LAPI_CERT_FILE`, `CROWDSEC_LAPI_KEY_FILE`, and optionally `CROWDSEC_LAPI_CA_FILE` for mTLS (or `CROWDSEC_LAPI_API_KEY` / secret store fallback for labs).

### 3. Fail-Open CrowdSec LAPI Stream Sync & Identity Bans
- Enable with `CROWDSEC_ENABLED=true` and `CROWDSEC_LAPI_URL=https://crowdsec:8080`.
- A background task polls `GET /v1/decisions/stream` (`startup=true` on connect, incremental thereafter) into a zero-latency in-memory cache (`user`/`sub`, `tenant`, `ip`, `range`).
- **Fail-Open:** Strict HTTP timeout (`CROWDSEC_TIMEOUT_SECONDS`, default `2.0s`) ensures CrowdSec outages log a warning and retry with backoff without blocking legitimate operator traffic.
- **Identity & Tenant Bans (CGNAT-Safe):** Right after validating the RS256 Keycloak JWT (`signature`, `iss`, `aud`/`azp`, `exp`, `sub`), the backend checks the local cache against `sub` and `tenant` claims (shielding Keycloak UserInfo from banned accounts) and immediately returns HTTP `403` with `X-Auth-Block-Reason: crowdsec_ban`. `CROWDSEC_ENFORCE_IP_BANS` defaults to `false` to avoid long IP bans across shared mobile CGNAT carriers.

### 4. Structured Security Event Schema (`stdout` & optional `SECURITY_LOG_FILE`)
Every security-relevant event (`auth_missing_token`, `invalid_jwt`, `auth_userinfo_rejected`, `permission_denied`, `crowdsec_identity_banned`, `crowdsec_tenant_banned`, `crowdsec_ip_banned`, `bad_origin`, `rate_limit_exceeded`, `id_enumeration_suspect`, `play_integrity_failed`) is emitted as a single-line JSON object:

```json
{"timestamp":"2026-12-21T00:00:00Z","source_ip":"203.0.113.10","user_id":"<keycloak_sub_or_null>","origin":"capacitor://localhost","event":"crowdsec_identity_banned","route":"POST /api/simulations/start","status":403,"service":"phedron-backend","level":"WARNING"}
```

Tokens, passwords, query strings, emails, and names are never logged. Configure CrowdSec to tail `SECURITY_LOG_FILE` (or container `stdout`) with a JSON acquisition block:

```yaml
filenames:
  - /var/log/phedron/security.ndjson
labels:
  type: phedron_security
```

### 5. Optional Google Play Integrity Hook
Set `PLAY_INTEGRITY_ENABLED=true` and `PLAY_INTEGRITY_VERIFY_URL=<internal-verifier-endpoint>` to verify `X-Play-Integrity-Token` on login/session check and high-risk mutations (`POST /api/simulations/start`, `POST /api/customers`, `/api/admin/*`). Failed or missing attestations emit `play_integrity_failed` at `ERROR` severity and return HTTP `403` (`X-Auth-Block-Reason: integrity_failed`). Note: Client-side Play Integrity SDK token minting requires configuring your Google Play Console Cloud project number inside the Android app wrapper.
