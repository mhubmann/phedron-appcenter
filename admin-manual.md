# Phedron Order Manager & Shopper Simulation Platform - Administrator Guide

| Attribute | Value |
| :--- | :--- |
| **Document Title** | Phedron Order Manager & Shopper Simulation Platform - Administrator Guide |
| **Document Version** | `1.0.0` |
| **Release Date** | `2026-12-20` |
| **Audience** | Platform Administrators, System Operators, Security Engineers |
| **Language** | English (`en-US`) |
| **Licensing Model** | |

> **Scope & Confidentiality Notice:** This guide is intended exclusively for administrators and operations personnel responsible for installing, configuring, and securing the platform. End-user instructions are maintained separately in `user_manual.md` and the localized in-app interface.

---

## Table of Contents

- [Overview & Compatibility](#overview--compatibility)
  - [Logical Architecture](#logical-architecture)
  - [Supported Components & Compatibility Matrix](#supported-components--compatibility-matrix)
- [Part I - Installation Guideline](#part-i---installation-guideline)
  - [1. Prerequisites & Environment Preparation](#1-prerequisites--environment-preparation)
  - [2. Quick Start Deployment](#2-quick-start-deployment)
  - [3. RHEL / Podman & SELinux Considerations](#3-rhel--podman--selinux-considerations)
  - [4. Kubernetes & Supply-Chain Verification](#4-kubernetes--supply-chain-verification)
  - [5. Initial Database Provisioning](#5-initial-database-provisioning)
  - [6. Mobile Wrapper App Distribution (Android)](#6-mobile-wrapper-app-distribution-android)
- [Part II - Operational Configuration Guideline](#part-ii---operational-configuration-guideline)
  - [7. Runtime Configuration & Variables Reference](#7-runtime-configuration--variables-reference)
  - [8. Secrets Management](#8-secrets-management)
  - [9. External OMS Gateway & CloudEvents](#9-external-oms-gateway--cloudevents)
  - [10. Region, Business & Catalog Profiles](#10-region-business--catalog-profiles)
  - [11. Scheduler & Database Maintenance](#11-scheduler--database-maintenance)
  - [12. Structured Logging & Optional OpenTelemetry](#12-structured-logging--optional-opentelemetry)
  - [13. UI Assets & Connectivity Behavior](#13-ui-assets--connectivity-behavior)
- [Part III - Security Guideline](#part-iii---security-guideline)
  - [14. Security Baseline & Hardening Checklist](#14-security-baseline--hardening-checklist)
  - [15. How-To: Configure Keycloak (26.8)](#15-how-to-configure-keycloak-268)
  - [16. How-To: Exposure Topology (Load Balancer, Reverse Proxy, or Direct Exposure)](#16-how-to-exposure-topology-load-balancer-reverse-proxy-or-direct-exposure)
  - [17. How-To: TLS 1.3+, mTLS & Certificate Rotation](#17-how-to-tls-13-mtls--certificate-rotation)
  - [18. How-To: Optional CrowdSec Integration](#18-how-to-optional-crowdsec-integration)
  - [19. Application Safeguards & Optional App Attestation](#19-application-safeguards--optional-app-attestation)
- [Part IV - Reference & Appendices](#part-iv---reference--appendices)
  - [Appendix A: Troubleshooting Matrix](#appendix-a-troubleshooting-matrix)
  - [Appendix B: Structured Security Event Schema](#appendix-b-structured-security-event-schema)
  - [Document Revision History](#document-revision-history)

---

## Overview & Compatibility

The Phedron Order Manager & Shopper Simulation Platform is delivered as a set of OCI container images orchestrated via Compose or Kubernetes, paired with a browser Progressive Web App (PWA) and an optional restricted-distribution Android wrapper app.

### Logical Architecture

| Logical Tier | Role | External Exposure |
| :--- | :--- | :--- |
| **Web Frontend (PWA)** | Serves the static React application and injects runtime configuration (`window.__ENV__`) at container startup. | Recommended behind TLS-terminating reverse proxy / load balancer (HTTP port `8080` internally). |
| **Application API** | Authenticates OIDC bearer tokens, enforces authorization and optional CrowdSec policies, orchestrates simulation runs, and calls the external OMS REST gateway. | Recommended behind reverse proxy / load balancer (HTTPS port `8443` internally). |
| **Internal Data Gateway** | Mediates database access over internal HTTP/2 gRPC with connection pooling and hot-syncs JSON configuration profiles. | **Internal network only** (port `50051`). Never expose publicly. |
| **Relational Database** | PostgreSQL 16 storage for profiles, catalog master data, customers, and run history. | **Internal network only** (port `5432`). Never expose publicly. |
| **Identity Provider (External)** | Self-hosted Keycloak providing OIDC authentication, dynamic UserInfo roles, and token revocation. | External / enterprise SSO endpoint. |
| **Observability (Optional)** | Private OpenTelemetry Collector activated via an opt-in Compose profile. | **Internal network only**. Never expose collector endpoints to browsers. |

### Supported Components & Compatibility Matrix

| Component | Supported Version | Notes |
| :--- | :--- | :--- |
| **Keycloak** | **26.8** | See warning below regarding earlier releases. |
| **PostgreSQL** | 16 (`postgres:16-alpine` default) | Persistent volume required for data retention. |
| **Container Runtime** | Docker Engine / Compose v2 or Podman / `podman compose` (RHEL 10+) | Rootless Podman supported with SELinux `:Z` volume labels. |
| **Transport Security** | TLS 1.3+ (default) | TLS 1.2 can be opted in only for legacy peer interoperability. |
| **Android Wrapper** | Android API 24+ (target SDK 36) | Distributed privately via Google Play Internal/Closed Testing or Managed Google Play. |
| **CrowdSec (Optional)** | CrowdSec Local API v1 (`/v1/decisions/stream`) | Fail-open integration; not required for core operation. |

> **Warning - Keycloak Version Compatibility:** This platform is explicitly validated against **Keycloak 26.8**. System behavior with earlier Keycloak versions is unverified and may result in authentication failures, missing UserInfo role claims, or incompatible offline-session lifecycle handling. Upgrading to Keycloak 26.8 is strongly recommended before production rollout.

---

## Part I - Installation Guideline

### 1. Prerequisites & Environment Preparation

Ensure the following are available before deploying:

- **Container engine:** Docker Compose or Podman Compose with outbound registry access to pull container images (or local build capability).
- **Identity Provider:** A reachable **Keycloak 26.8** realm configured for OIDC Authorization Code Flow + PKCE (see [Section 15](#15-how-to-configure-keycloak-268)).
- **OMS Integration Target:** Reachable HTTPS base URL, OAuth2 client-credentials token endpoint, and service credentials for the target OMS gateway.
- **TLS Certificates:** Valid PEM server certificate and private key for production (or self-signed certificates for isolated labs).
- **Configuration Directory:** Host directory holding region, business, and article JSON ingest files.

Copy the configuration template to a private `.env` file (never commit `.env` to version control):

```sh
cp .env.example .env
chmod 600 .env
```

Replace all placeholder values for database credentials, Keycloak, OMS endpoints, `CORS_ORIGINS`, and `API_BASE_URL`. Ensure `POSTGRES_DSN` uses the Compose service hostname `postgres` and matches `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB`.

### 2. Quick Start Deployment

For a local evaluation or isolated lab environment:

```sh
# 1. Generate self-signed lab TLS certificates
./certs/generate-dev-certs.sh

# 2. Build and start the core stack
docker compose up --build -d

# 3. Verify container health
docker compose ps
```

Default endpoints:
- **Web PWA:** `https://localhost:8080` (or via your reverse proxy URL)
- **Backend API:** `https://localhost:8443` (`/health` readiness probe)

To stop the stack without losing data, run `docker compose down`.

> **Warning:** Append `-v` (`down -v`) **only** when you intentionally want to permanently erase the PostgreSQL persistent volume.

### 3. RHEL / Podman & SELinux Considerations

On Red Hat Enterprise Linux (RHEL) with enforcing SELinux:

- Replace `docker compose` with `podman compose`.
- Preserve the `:Z` (read-write) and `:ro,Z` (read-only) volume suffixes defined in `docker-compose.yml` so rootless Podman containers receive proper SELinux relabeling for:
  - Database initialization scripts
  - Mounted TLS certificates (`HOST_CERTS_DIR` → `/etc/phedron/certs:ro,Z`)
  - Mounted JSON profile configs (`HOST_PROFILES_DIR` → `/etc/phedron/config:ro,Z`)
- Verify host certificate and private key permissions allow read access for the mapped container UID in rootless deployments.
- For production services, prefer systemd-managed Podman units or Quadlet definitions over interactive terminal launches.

### 4. Kubernetes & Supply-Chain Verification

Pre-built container images are published to GitHub Container Registry (`ghcr.io/<owner>/<repo>-{backend,db-grpc,frontend}:latest`). Because the frontend injects runtime settings at container startup via `/env-config.js`, a single promoted image can move across development, QA, staging, and production without rebuilding.

Recommended Kubernetes deployment practices:
- Run the data gateway and PostgreSQL on internal-only Services (`ClusterIP`) restricted by `NetworkPolicy`.
- Mount TLS material and secrets via Kubernetes `Secret` objects (see [Section 8](#8-secrets-management)).
- Configure readiness and liveness probes against `/health` on the API service and the standard gRPC health check on the data gateway.

**Artifact Integrity & BOM Verification:**
Release builds generate a CycloneDX v1.6 Bill of Materials (combining container SBOM and synthetic-data/AI inventory metadata) along with immutable release checksums (`bom.json` and `bom.json.sha256`).

```sh
# Verify image attestation against your GitHub organization
gh attestation verify oci://ghcr.io/<owner>/<repo>-backend:latest --owner <owner>

# Verify downloaded release BOM checksum
sha256sum -c bom.json.sha256
```

### 5. Initial Database Provisioning

On a fresh installation, schema tables and JSON profiles are synchronized automatically, while operational tables (`articles`, `customers`, `simulation_runs`) remain empty until initialized by an administrator holding the `ADMIN_ROLE` (`pac-admin`).

1. Sign in to the PWA as a user granted `pac-admin`.
2. Open the **Admin** section and confirm the database reports a **virgin** state (`0` rows in `articles`, `customers`, and `simulation_runs`).
3. Run **DB Init**. Master articles are ingested atomically from `ARTICLES_INGEST_FILE` (`/etc/phedron/config/articles/articles.json`). Customer tables intentionally remain empty and are populated dynamically as simulations run.

> **Warning - Destructive Re-Initialization Guard:** Running **DB Init** against a non-empty database is blocked by default. Forced re-initialization requires explicit confirmation (`REINIT-DATABASE`) and is rejected with HTTP `409 Conflict` if any simulation is currently queued or running.

### 6. Mobile Wrapper App Distribution (Android)

Alongside the browser PWA, an optional **Capacitor Android wrapper** (`com.phedron.orderhub`, `frontend/android/`) supports managed mobile devices with hardware-backed biometric unlock for Keycloak offline sessions.

- **Key difference from browser PWA:** Uses Chrome Custom Tabs for OIDC PKCE login with deep-link callback (`com.phedron.orderhub://oauth2redirect`), stores rotated offline refresh tokens solely inside an encrypted hardware-backed vault (excluded from Android cloud backups), and disables cleartext HTTP traffic in release builds.

> **Warning - Non-Public Distribution:** Do **not** publish the wrapper app to the open Google Play **Production** track while access is restricted to authorized personnel. Upload signed `.aab` bundles exclusively to **Internal Testing**, **Closed Testing** (strict tester email / Google Group allowlist), or **Managed Google Play Private App** distribution.

**Build & CI Workflow:**
- Local build:
  ```sh
  cd frontend
  npm run cap:sync
  export PHEDRON_KEYSTORE_PATH=/secure/path/upload.jks
  export PHEDRON_KEYSTORE_PASSWORD='<keystore-password>'
  export PHEDRON_KEY_ALIAS='<key-alias>'
  export PHEDRON_KEY_PASSWORD='<key-password>'
  cd android && ./gradlew bundleRelease
  ```
- CI build: Trigger `.github/workflows/build-android.yml` manually or via an `android-v*` tag with `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and `ANDROID_KEY_PASSWORD` stored as repository secrets. Note that Google Play requires the very first `.aab` upload for a new app to be completed manually in Play Console before API-based uploads can be automated.

---

## Part II - Operational Configuration Guideline

### 7. Runtime Configuration & Variables Reference

All runtime behavior is controlled via environment variables (see `.env.example` for the complete template).

#### Core Platform & Networking

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `APP_ENV` | `production` | Runtime profile (`production`, `staging`, `test`, `dev`). |
| `API_BASE_URL` | `https://localhost:8443` | Public API base URL injected into the frontend at startup. |
| `CORS_ORIGINS` | `https://<app-host>,https://localhost,capacitor://localhost` | Explicit comma-separated origin allowlist. Wildcard `*` is rejected. |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8443` / `8080` | Host port mappings exposed by Compose. |
| `TRUSTED_PROXY_CIDRS` | *(empty)* | Comma-separated proxy/LB CIDRs trusted for real client IP extraction. Leave empty in direct lab mode. |
| `REAL_IP_HEADERS` | `CF-Connecting-IP,X-Forwarded-For` | Header precedence when the peer matches `TRUSTED_PROXY_CIDRS`. |

#### Database & Internal Data Gateway

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `oms_sim` / *(secret)* / `order_simulator` | PostgreSQL container credentials and database name. |
| `POSTGRES_DSN` / `POSTGRES_DSN_FILE` | *(secret)* / *(empty)* | Connection string for the data gateway (supports file/secret-store resolution). |
| `POSTGRES_POOL_MIN_SIZE` / `POSTGRES_POOL_MAX_SIZE` | `5` / `30` | Connection pool bounds. |
| `DB_GRPC_TARGET` / `DB_GRPC_PORT` | `db-grpc:50051` / `50051` | Internal HTTP/2 gRPC target and listening port. |
| `DB_GRPC_TIMEOUT_SECONDS` | `10.0` | RPC timeout between API and data gateway. |
| `SECRETS_DIR` | `/run/secrets` | Default directory scanned for container secret files. |

#### Identity & Session Lifecycle

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `KEYCLOAK_URL` | `https://<keycloak-host>` | Base URL of Keycloak 26.8. |
| `KEYCLOAK_REALM` | `order-manager` | Target realm name. |
| `KEYCLOAK_CLIENT_ID` | `order-manager-pwa` | Public OIDC PKCE client ID (never configure a `client_secret` in the frontend). |
| `KEYCLOAK_AUDIENCE` | *(optional)* | Explicit JWT `aud` claim requirement. |
| `ORDER_MANAGER_RESOURCE_ID` | `order-manager` | Resource key inspected in Keycloak UserInfo `resource_access`. |
| `ORDER_MANAGER_ROLE` | `operator` | Role required for Order Manager, Catalog, and Run History features. |
| `ADMIN_ROLE` | `pac-admin` | Role granting exclusive access to Admin database operations and queued-job cancellation for all users. |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `900` | Inactivity timeout (seconds) before token revocation (or biometric lock on enrolled Android devices). |
| `NATIVE_REDIRECT_URI` | `com.phedron.orderhub://oauth2redirect` | Deep-link callback URI for the Android wrapper. |
| `KEYCLOAK_OFFLINE_ACCESS` | `true` | Requests optional `offline_access` scope on the Android wrapper only. |

### 8. Secrets Management

Sensitive server-side values (`OMS_CLIENT_SECRET`, `POSTGRES_DSN`, `OMS_CUSTOM_HEADERS`, `OTEL_EXPORTER_OTLP_HEADERS`, `CROWDSEC_LAPI_API_KEY`) support a tiered resolution order:

1. **Direct environment variable** (e.g., `.env` for local labs or Kubernetes `secretKeyRef` injection).
2. **Explicit `*_FILE` path** (when the direct variable is empty).
3. **Container secrets directory** (`SECRETS_DIR`, default `/run/secrets`, plus `/var/run/secrets`), checking exact uppercase, lowercase `snake_case`, and lowercase `kebab-case` filenames.

Required secrets fail fast at startup if unresolved. Secret fields are excluded from diagnostic object representations.

#### Podman Secrets (RHEL)

```bash
# Create (keep the corresponding var empty in .env)
printf '%s' '<secret-value>' | podman secret create oms_client_secret -

# Rotate (Podman secrets are immutable)
podman secret rm oms_client_secret
printf '%s' '<new-secret-value>' | podman secret create oms_client_secret -
podman compose up -d --force-recreate backend
```

#### Kubernetes Secrets

```bash
kubectl create secret generic phedron-secrets \
  --from-literal=OMS_CLIENT_SECRET='<secret-value>'

# Rotate and roll out
kubectl create secret generic phedron-secrets \
  --from-literal=OMS_CLIENT_SECRET='<new-secret-value>' \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deployment/phedron-backend
```

### 9. External OMS Gateway & CloudEvents

All external OMS endpoints, authentication credentials, CloudEvents identifiers, and custom headers are configured exclusively server-side and never exposed to clients.

| Variable | Description |
| :--- | :--- |
| `OMS_API_BASE_URL` | Base HTTPS URL of the target OMS gateway. |
| `OMS_OAUTH_TOKEN_URL` | OAuth2 `client_credentials` token endpoint. |
| `OMS_CLIENT_ID` / `OMS_CLIENT_SECRET` / `OMS_CLIENT_SECRET_FILE` | Service credentials (token proactively refreshed 45 s before expiry). |
| `OMS_OAUTH_SCOPE` | Space-separated OAuth2 scopes. |
| `OMS_CLIENT_NO` / `OMS_BUSINESS_CASE_NO` | Default payload domain identifiers. |
| `OMS_PLANNING_PATH` / `OMS_CONFIRM_PATH` / `OMS_ABORT_PATH` | Relative endpoint paths (defaults: `/orders/plan`, `/orders/confirm`, `/orders/abort`). |
| `OMS_CE_SOURCE` / `OMS_CE_TYPE_PLANNING` / `OMS_CE_TYPE_CONFIRM` / `OMS_CE_TYPE_ABORT` | CloudEvents envelope headers (`ce-id` and `ce-time` are generated automatically per request). |
| `OMS_CUSTOM_HEADERS` / `OMS_CUSTOM_HEADERS_FILE` | Arbitrary outbound HTTP headers (JSON object or semicolon/newline-delimited `Key=Value` pairs). Cannot override `Authorization`, `Content-Length`, or `Host`. |
| `OMS_REQUEST_TIMEOUT_SECONDS` | Request timeout in seconds (default `30.0`). |

**Error Handling & Retries:**
- `400`: Immediately aborts active reservation via `OMS_ABORT_PATH`.
- `401` / `403`: Deduplicated token refresh and up to 3 retries.
- `408` / `5xx`: Exponential-backoff retries (up to 3 attempts).
- Other `4xx`: Fails order cleanly and releases any active reservation.

### 10. Region, Business & Catalog Profiles

The data gateway automatically scans and hot-syncs JSON files mounted under `/etc/phedron/config`:

- **`REGION_PROFILES_DIR`** (`/etc/phedron/config/regions`): One or more `*.json` files defining regional codes, locale, `allowed_cities` with postal-code patterns, `concurrent_shoppers` bounds (`min`/`max`/`default_value`), optional `max_orders` cap, and `default_mode` (`fast`, `normal`, `slow`). Only one simulation job per region profile executes at a time; additional submissions are queued FIFO.
- **`BUSINESS_PROFILES_DIR`** (`/etc/phedron/config/businesses`): Trade/ISIC-classified profiles specifying `channel_type` (`B2B`, `B2C`, `OMNI`), eligible `article_categories`, `average_order_lines`, `outlier_exceed_percentage`, and optional `temperature_contribution` factors (`AMBIENT`, `CHILLED`, `FROZEN`, `CONTROLLED_ROOM`, `DEEP_FROZEN`).
- **`ARTICLES_INGEST_FILE`** (`/etc/phedron/config/articles/articles.json`): Provisioned JSON catalog master file loaded during Admin DB Initialization.

If a simulation requests a higher ratio of existing customers than currently exists in the database, the engine automatically reuses all available customers and generates the remainder synthetically (including from zero existing records).

### 11. Scheduler & Database Maintenance

#### Optional Background Scheduler

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SCHEDULER_ENABLED` | `false` | Enables automated periodic simulation runs. |
| `SCHEDULER_INTERVAL_SECONDS` | `300` | Interval between scheduled runs. |
| `SCHEDULER_AREA_PROFILE_ID` | `1` | Target region profile ID. |
| `SCHEDULER_BUSINESS_PROFILE_CODE` | `ecom_food` | Target business profile code. |
| `SCHEDULER_CONCURRENCY` | `5` | Target concurrency (clamped to region bounds). |

#### Database Reorganization (`DB Reorg`)

Administrators with `pac-admin` can reclaim storage from the **Admin** console by specifying a retention window in days (default **`30`**, range `0–3650`).

- **Removed:** Finished simulation runs (`status` not `queued`/`running`) and customers (with cascaded child addresses) strictly older than `UTC_NOW() - N days`.
- **Preserved:** Master data tables (region profiles, business profiles, catalog articles) are never modified or truncated.
- **Space reclamation:** Runs `VACUUM ANALYZE` on operational tables after commit.

#### Hybrid Collision Handling & Idempotency

Simultaneous simulation start intents targeting the same region profile (`region:<area_profile_id>`) are coordinated by a tiered concurrency control layer with per-request policy selection (`collision_policy`) and client-supplied idempotency keys (`idempotency_key` or `X-Idempotency-Key` header):

- **`queue` (`COLLISION_POLICY_QUEUE`, default):** Holds concurrent triggers sequentially in arrival order up to the lock deadline (`COLLISION_QUEUE_DEADLINE_SECONDS`, returning HTTP `504` / gRPC `DEADLINE_EXCEEDED` on expiry) and enqueues additional intents behind an active regional run in FIFO order.
- **`single_winner` (`COLLISION_POLICY_SINGLE_WINNER`):** Allows only the first call to execute; rejects concurrent triggers immediately with HTTP `409 Conflict` (`X-Collision-Policy: single_winner`, gRPC `ABORTED`/`ALREADY_EXISTS`) or returns the cached run for matching scoped idempotency retries.
- **Tier 1 (In-Memory):** Default zero-dependency coordination for single-replica deployments using a ref-counted keyed mutex registry (cleaned up automatically when `refCount == 0`) and an ephemeral TTL store.
- **Tier 2 (Redis / Valkey / Dragonfly):** Activated automatically when `REDIS_URL` (or `REDIS_URL_FILE` / container secret `/run/secrets/redis_url`) is configured. Uses atomic `SET NX PX`, safe Lua compare-and-delete release, and Pub/Sub unlock wakeups (subscribed before acquisition).

> **Split-brain guard:** When `DEPLOYMENT_REPLICAS > 1` or `COLLISION_REQUIRE_REDIS=true`, startup fails fast if `REDIS_URL` is unset or unreachable. The service never silently falls back to in-memory locking in multi-replica mode.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `REDIS_URL` / `REDIS_URL_FILE` | *(empty)* | Redis, Valkey, or Dragonfly connection URL (`redis://`, `rediss://`, or `unix://`). |
| `DEPLOYMENT_REPLICAS` | `1` | Declared backend replica count; values `> 1` require Redis. |
| `COLLISION_REQUIRE_REDIS` | `false` | Fail fast at startup when Redis is unset or unreachable. |
| `COLLISION_DEFAULT_POLICY` | `queue` | Default policy when requests specify `unspecified` (`queue` or `single_winner`). |
| `COLLISION_LOCK_TTL_SECONDS` | `30.0` | Mandatory safety TTL for distributed and ephemeral locks (`1.0-300.0`). |
| `COLLISION_QUEUE_DEADLINE_SECONDS` | `10.0` | Maximum wait deadline in `queue` mode (`0.5-120.0`). |
| `COLLISION_RESULT_TTL_SECONDS` | `5.0` | Short-lived cached response window for `single_winner` (`0.0-300.0`). |
| `COLLISION_IDEMPOTENCY_TTL_SECONDS` | `300.0` | Deduplication window for scoped `idempotency_key` retries (`0.0-86400.0`). |

### 12. Structured Logging & Optional OpenTelemetry

#### Container NDJSON Logging (Always Enabled)

Independent of OpenTelemetry (`OTEL_ENABLED=false`), application containers emit single-line **NDJSON** with standardized fields:

| Field | Format | Description |
| :--- | :--- | :--- |
| `timestamp` | RFC 3339 UTC | Event timestamp in UTC. |
| `level` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` | Normalized severity. |
| `service` | String | Overridable via `BACKEND_SERVICE_NAME`, `DB_GRPC_SERVICE_NAME`, `FRONTEND_SERVICE_NAME`. |
| `message` | String | Single-line human-readable event message. |

Optional context fields (`logger`, `exception`, `http_method`, `http_path` with query strings stripped, `http_status`, `remote_addr`, nginx latency/bytes) and OpenTelemetry `trace_id`/`span_id` (only when tracing is active) are appended automatically.

**Stream routing:**
- **API & Data Gateway:** `DEBUG`/`INFO` → `stdout`; `WARNING`/`ERROR`/`CRITICAL` → `stderr`.
- **Web Frontend (nginx + entrypoint):** `2xx`/`3xx` (`INFO`) → `/dev/stdout`; `4xx` (`WARNING`) and `5xx` (`ERROR`) → `/dev/stderr`. Native nginx `error_log` writes warnings/errors as text to `/dev/stderr`.
- **PostgreSQL 16:** Writes UTC-timestamped logs directly to `stderr` (`log_timezone=UTC`). Native PostgreSQL `jsonlog` requires `logging_collector=on` and file output rather than `stderr`; enable it only if pairing with a file-tailing log agent.
- **OpenTelemetry Collector (optional):** Configured for JSON telemetry logs.

#### Optional OpenTelemetry Distributed Tracing

Enable end-to-end W3C Trace Context propagation (`OTEL_ENABLED=true`):

```sh
OTEL_ENABLED=true docker compose --profile observability up -d
```

- Browser spans post exclusively to the authenticated same-API proxy (`POST /api/telemetry/v1/traces`) with per-user rate limiting, strict payload/span caps, PII scrubbing, and an offline IndexedDB queue (500 spans / 24 h TTL). Collector URLs and auth headers are never exposed to browsers.
- SQL query spans disable parameter capture (`capture_parameters=False`) to prevent customer PII from entering traces.

### 13. UI Assets & Connectivity Behavior

- **Icon Licensing:** Standard UI icons use `lucide-react` (ISC License); specialized infrastructure icons use locally bundled SVG Repo Modern UI Icons (Public Domain license) with no runtime hotlinking.
- **Disconnected Notice:** On network loss or gateway outages (`502`/`503`/`504`), the PWA displays a localized **Server Disconnected** notice, probes `/health` automatically every 15 seconds while online, and provides a manual **Retry** control.

---

## Part III - Security Guideline

### 14. Security Baseline & Hardening Checklist

Before going live in production, verify each control:

- [ ] **Keycloak 26.8** is deployed and configured as a public PKCE (`S256`) client with explicit redirect URIs (no wildcard redirects).
- [ ] `APP_ENV=production` and `TLS_SKIP_ISSUER_VALIDATION=false` are set.
- [ ] `CORS_ORIGINS` contains only exact production web origins (and `https://localhost,capacitor://localhost` if the Android wrapper is used).
- [ ] `TRUSTED_PROXY_CIDRS` accurately lists your load balancer / reverse proxy subnets (or remains empty for direct exposure).
- [ ] Database (`5432`), internal gRPC (`50051`), and OpenTelemetry Collector endpoints are isolated on internal networks only.
- [ ] Production secrets are stored in Podman/Kubernetes secrets rather than plaintext `.env` files.
- [ ] Only the opaque OIDC subject identifier (`sub`) - or `"n/a"` if absent - is persisted for job ownership/audit (`created_by`); names, emails, and usernames are never stored in the database or security logs.
- [ ] Android wrapper (if enabled) is distributed strictly via non-public Google Play tracks.

### 15. How-To: Configure Keycloak (26.8)

> **Warning:** This guide targets **Keycloak 26.8**. Verify redirect URIs, UserInfo mappers, and offline-session policies carefully if migrating from or evaluating any other release.

1. **Create or select the realm** matching `KEYCLOAK_REALM`.
2. **Create a public OIDC client** matching `KEYCLOAK_CLIENT_ID`:
   - **Client authentication:** `Off` (public client - never embed a `client_secret` in the PWA or Android bundle).
   - **Standard flow:** `Enabled` (Authorization Code Flow).
   - **PKCE Code Challenge Method:** Enforce `S256` under **Advanced**.
   - **Direct access grants / Implicit flow:** `Disabled`.
3. **Configure redirect URIs (no wildcards):**
   - **Valid redirect URIs:**
     - Web PWA: `https://<app-host>/`
     - Android Wrapper (if used): `com.phedron.orderhub://oauth2redirect` (or verified HTTPS App Link `https://<app-host>/oauth2redirect`)
   - **Valid post logout redirect URIs:** Same exact URIs.
   - **Web origins:** `https://<app-host>` (and `https://localhost`, `capacitor://localhost` if using the wrapper).
4. **Configure roles & UserInfo mappers (no ID-token role reliance):**
   - Define roles `operator` (`ORDER_MANAGER_ROLE`) and `pac-admin` (`ADMIN_ROLE`) under the client matching `ORDER_MANAGER_RESOURCE_ID` (or `KEYCLOAK_CLIENT_ID`).
   - Map enterprise user groups to those roles and ensure the **UserInfo** mapper exposes `resource_access.<resource>.roles` (or `roles` / `permissions`) on `/protocol/openid-connect/userinfo`.
   - Include the `sub` claim (and optional opaque `tenant` / `tenant_id` claim if using tenant-scoped CrowdSec bans).
5. **Configure session & optional offline token policies:**
   - Align **SSO Session Idle** with `SESSION_IDLE_TIMEOUT_SECONDS`.
   - For the Android wrapper biometric vault, assign `offline_access` under **Optional Client Scopes** and tune **Offline Session Idle** / **Offline Session Max** under **Realm Settings → Sessions**. Revoking an offline session immediately invalidates biometric unlock on the next token exchange.

### 16. How-To: Exposure Topology (Load Balancer, Reverse Proxy, or Direct Exposure)

The platform is designed primarily to run behind a **load balancer or reverse proxy**. Direct exposure is supported for small labs at the system administrator's discretion.

| Topology | Recommended Use | Key Configuration |
| :--- | :--- | :--- |
| **Load Balancer / Reverse Proxy** *(Recommended)* | Production, staging, multi-user deployments | Terminate public TLS 1.3 at the edge; forward HTTPS to backend (`8443`) and HTTP to frontend (`8080`); set `TRUSTED_PROXY_CIDRS` to exact proxy/LB subnets; enforce rate limits and HSTS at the edge. |
| **Direct Exposure (Lab Only)** | Small isolated labs, developer sandboxes | Leave `TRUSTED_PROXY_CIDRS=` **empty** so `X-Forwarded-For` and `CF-Connecting-IP` are ignored and the direct socket peer IP is always used; keep `TLS_ENABLED=true`; restrict network access via host firewall. |

#### Reverse Proxy Setup Checklist

1. **Preserve headers:** Forward `Host`, `Origin`, `Authorization`, `X-Forwarded-For`, and `X-Forwarded-Proto` (or `CF-Connecting-IP` when fronted by Cloudflare).
2. **Set exact `TRUSTED_PROXY_CIDRS`:**
   ```env
   TRUSTED_PROXY_CIDRS=127.0.0.1/32,10.0.0.0/8,172.16.0.0/12
   REAL_IP_HEADERS=CF-Connecting-IP,X-Forwarded-For
   ```
   > **Note:** When the direct socket peer is inside `TRUSTED_PROXY_CIDRS`, the backend checks `CF-Connecting-IP` first and walks `X-Forwarded-For` **from right to left**, skipping trusted proxy hops so client-prepended spoofed IPs are ignored.
3. **Allowlist exact CORS origins:**
   ```env
   CORS_ORIGINS=https://<app-host>,https://localhost,capacitor://localhost
   ```
4. **Harden edge headers:** Configure `Strict-Transport-Security`, request body size limits (e.g., `2m`), and connection timeouts matching `OMS_REQUEST_TIMEOUT_SECONDS`.
5. **Keep internal ports closed:** Block external routing to PostgreSQL (`5432`), internal gRPC (`50051`), and the OpenTelemetry Collector.

#### Direct Exposure (Small Lab) Checklist

1. Leave `TRUSTED_PROXY_CIDRS=` empty (protects against forged IP headers).
2. Keep `TLS_ENABLED=true` with a valid certificate or trusted lab CA (`./certs/generate-dev-certs.sh`).
3. Bind host firewall rules strictly to the intended lab subnet/VPN.

### 17. How-To: TLS 1.3+, mTLS & Certificate Rotation

The API enforces **TLS 1.3+** by default (`TLS_ALLOW_TLS12=false`).

> **Warning:** `TLS_SKIP_ISSUER_VALIDATION=true` disables outbound certificate verification and is **strictly forbidden** when `APP_ENV=production` (startup aborts immediately).

#### Zero-Restart Server Certificate Rotation

1. Replace `tls.crt` / `tls.key` (or `TLS_EXTRA_CA_BUNDLE`) in the mounted host certificate directory.
2. Within `TLS_RELOAD_INTERVAL_SECONDS` (default `5.0s`) - or immediately on `SIGHUP` (`podman kill -s HUP <backend-container>`) - the backend validates and swaps the SSL context atomically for new handshakes without dropping active requests.

#### Enabling Mutual TLS (mTLS)

- **Reverse Proxy → Backend API:**
  ```env
  TLS_ENABLED=true
  TLS_CA_FILE=/etc/phedron/certs/proxy-client-ca.crt
  TLS_REQUIRE_CLIENT_CERT=true
  ```
- **Backend API → Internal Data Gateway (gRPC):**
  ```env
  DB_GRPC_TLS_ENABLED=true
  DB_GRPC_TLS_CA_FILE=/etc/phedron/certs/internal-ca.crt
  DB_GRPC_TLS_REQUIRE_CLIENT_AUTH=true
  DB_GRPC_TLS_CLIENT_CERT_FILE=/etc/phedron/certs/backend-client.crt
  DB_GRPC_TLS_CLIENT_KEY_FILE=/etc/phedron/certs/backend-client.key
  ```
- **Backend API → CrowdSec LAPI:** Configure `CROWDSEC_LAPI_CERT_FILE`, `CROWDSEC_LAPI_KEY_FILE`, and `CROWDSEC_LAPI_CA_FILE` (see below).

### 18. How-To: Optional CrowdSec Integration

CrowdSec integration is **optional** and **fails open**: if the CrowdSec Local API (LAPI) is unreachable or times out, the application logs a warning and continues serving legitimate traffic without outage. No direct modifications to Keycloak IdP configs are required.

#### Step 1: Configure LAPI Authentication (mTLS Recommended)

```env
CROWDSEC_ENABLED=true
CROWDSEC_LAPI_URL=https://<crowdsec-lapi-host>:8080
CROWDSEC_LAPI_CA_FILE=/etc/phedron/certs/crowdsec-ca.crt
CROWDSEC_LAPI_CERT_FILE=/etc/phedron/certs/phedron-lapi-client.crt
CROWDSEC_LAPI_KEY_FILE=/etc/phedron/certs/phedron-lapi-client.key
# Optional lab fallback if mTLS is not yet provisioned (prefer Podman/K8s secret mount):
CROWDSEC_LAPI_API_KEY=
CROWDSEC_LAPI_API_KEY_FILE=
CROWDSEC_STREAM_INTERVAL_SECONDS=10.0
CROWDSEC_TIMEOUT_SECONDS=2.0
# Keep false for mobile CGNAT safety; identity (sub) and tenant bans remain enforced:
CROWDSEC_ENFORCE_IP_BANS=false
```

> **Warning - Mobile CGNAT Guidance:** Avoid long-lived IP bans for mobile wrapper users behind carrier-grade NAT (CGNAT). Rely on JWT `sub` (`user`/`sub`/`oidc_sub`) and `tenant` scope bans inside the application wrapper, and keep `CROWDSEC_ENFORCE_IP_BANS=false` unless you operate exclusively on controlled static networks.

#### Step 2: Configure CrowdSec Log Acquisition

Optionally write dedicated security JSON events to a file alongside `stdout`:

```env
SECURITY_LOG_FILE=/var/log/phedron/security.ndjson
SECURITY_ENUM_THRESHOLD=10
SECURITY_ENUM_WINDOW_SECONDS=60
```

Add an acquisition entry on the CrowdSec agent:

```yaml
filenames:
  - /var/log/phedron/security.ndjson
labels:
  type: phedron_security
```

Create custom CrowdSec parser/scenarios matching the `event` field (see [Appendix B](#appendix-b-structured-security-event-schema)) to issue `sub`- or `tenant`-scoped decisions on repeated `invalid_jwt`, `permission_denied`, `bad_origin`, `rate_limit_exceeded`, `id_enumeration_suspect`, or `play_integrity_failed` events.

#### Step 3: Verify Fail-Open Behavior & Ban Enforcement

1. Confirm startup logs show CrowdSec stream sync active.
2. Temporarily test a `sub`-scoped decision in CrowdSec LAPI; within one `CROWDSEC_STREAM_INTERVAL_SECONDS` cycle, the backend rejects that user immediately after JWT validation (before calling Keycloak UserInfo) with HTTP `403` and header `X-Auth-Block-Reason: crowdsec_ban`.
3. Stop or isolate the LAPI endpoint and verify legitimate requests continue succeeding while `WARNING` retry entries appear in container logs.

### 19. Application Safeguards & Optional App Attestation

- **Strict Origin Validation:** Every `/api/*` request carrying an `Origin` header not listed in `CORS_ORIGINS` is rejected with HTTP `403` (`X-Auth-Block-Reason: bad_origin`) and logged as `bad_origin`.
- **Global Ban & Re-Auth UX:** On HTTP `401` or security-block HTTP `403` (`crowdsec_ban`, `bad_origin`, `integrity_failed`), the PWA clears in-memory session state, halts background polling, displays a localized blocked or session-expired screen across all 5 languages, and guards automatic browser OIDC redirects (`max 2 attempts / 30 s`) to prevent redirect loops.
- **Role-Based Job Cancellation:** Operators may abort only their own queued jobs; users holding `ADMIN_ROLE` (`pac-admin`) may cancel any queued job. Unauthorized attempts return `403` and emit `permission_denied`.
- **Enumeration Detection:** Repeated `404` responses on customer or simulation lookup endpoints within `SECURITY_ENUM_WINDOW_SECONDS` emit `id_enumeration_suspect`.
- **Optional Google Play Integrity Hook:** Disabled by default (`PLAY_INTEGRITY_ENABLED=false`). When enabled with an internal verifier endpoint (`PLAY_INTEGRITY_VERIFY_URL`), login/session checks and high-risk mutations require `X-Play-Integrity-Token`; failures return HTTP `403` (`X-Auth-Block-Reason: integrity_failed`) and emit `play_integrity_failed` at `ERROR` severity. Client-side token generation requires configuring your Google Play Console Cloud project number in the Android wrapper.

---

## Part IV - Reference & Appendices

### Appendix A: Troubleshooting Matrix

| Symptom | Likely Cause | Action |
| :--- | :--- | :--- |
| Startup fails with missing secret error | Secret var is empty and not mounted under `SECRETS_DIR` or `*_FILE` | Populate `.env` (labs) or verify secret mount under `/run/secrets` (Podman/K8s). |
| Startup fails with `TLS_SKIP_ISSUER_VALIDATION` error | Flag enabled while `APP_ENV=production` | Set `TLS_SKIP_ISSUER_VALIDATION=false` and supply a valid certificate or `TLS_EXTRA_CA_BUNDLE`. |
| Browser shows **Server Disconnected** | Backend unreachable, TLS cert untrusted, or proxy `502`/`503`/`504` | Check `docker compose ps` / `podman compose ps`, probe `/health`, and inspect reverse-proxy logs. |
| Repeated `403 bad_origin` from Android wrapper or PWA | Missing origin in `CORS_ORIGINS` | Add exact origin (`https://<app-host>`, `https://localhost`, `capacitor://localhost`) to `CORS_ORIGINS` and restart backend. |
| All proxied users show the proxy's IP in security logs | `TRUSTED_PROXY_CIDRS` empty or missing proxy subnet | Add the exact reverse-proxy/LB CIDR(s) to `TRUSTED_PROXY_CIDRS`. |
| Users unable to unlock Admin menu or call `/api/admin/*` | Missing `pac-admin` role in Keycloak UserInfo | Verify group-to-role mapping and UserInfo mapper on **Keycloak 26.8**. |
| Android biometric unlock stops working | Device biometrics changed, offline token revoked/expired, or vault cleared | Re-authenticate via SSO; inspect Keycloak Offline Session Idle/Max settings. |
| CrowdSec unreachable warnings in logs | LAPI down, firewall block, or expired mTLS client cert | Traffic continues (fail-open). Verify `CROWDSEC_LAPI_URL`, network policy, and client cert expiry. |

### Appendix B: Structured Security Event Schema

Security-relevant events emit single-line JSON to `stdout` (and optional `SECURITY_LOG_FILE`) with no query strings, bearer tokens, passwords, emails, or names:

```json
{"timestamp":"2026-12-21T00:00:00Z","source_ip":"203.0.113.10","user_id":"<keycloak_sub_or_null>","origin":"capacitor://localhost","event":"crowdsec_identity_banned","route":"POST /api/simulations/start","status":403,"service":"phedron-backend","level":"WARNING"}
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `timestamp` | string (RFC 3339 UTC) | Event timestamp (`YYYY-MM-DDTHH:MM:SSZ`). |
| `source_ip` | string | Trusted client IP derived via `TRUSTED_PROXY_CIDRS` (or socket peer IP). |
| `user_id` | string \| `null` | Opaque Keycloak `sub` identifier, or `null` when unavailable. |
| `origin` | string \| `null` | Sanitized request `Origin` header, or `null` when absent. |
| `event` | string (`snake_case`) | Event identifier (see list below). |
| `route` | string | HTTP method and path without query string. |
| `status` | integer | Resulting HTTP status code. |
| `service` | string | Emitting service name (`phedron-backend`). |
| `level` | string | Log severity (`WARNING`, `ERROR`). |

**Defined event identifiers:** `auth_missing_token`, `invalid_jwt`, `auth_userinfo_rejected`, `permission_denied`, `crowdsec_identity_banned`, `crowdsec_tenant_banned`, `crowdsec_ip_banned`, `bad_origin`, `rate_limit_exceeded`, `id_enumeration_suspect`, `play_integrity_failed`.

### Document Revision History

| Version | Date | Summary |
| :--- | :--- | :--- |
| `1.0.0` | `2026-12-20` | Restructured manual into enterprise Installation, Operational Configuration, Security, and Reference parts; added Keycloak 26.8 compatibility warning, exposure-topology how-tos, mTLS & CrowdSec integration guides, and NDJSON/security event schemas. |
