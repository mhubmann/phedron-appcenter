# Phedron Order Manager & Shopper Simulation Platform

Phedron runs as four OCI containers: PostgreSQL, the `db-grpc` gateway,
the FastAPI backend, and the React PWA frontend. PostgreSQL and both application
services are described in `docker-compose.yml`.

## Container quick start

Prerequisites: Docker Compose or Podman with `podman compose`, OpenSSL, and a
Keycloak realm/client with the PWA and API configuration described in
`admin-manual.md`.

1. Create the local environment file:

   ```sh
   cp .env.example .env
   ```

2. Edit `.env` for your PostgreSQL password, Keycloak realm and client, OMS
   credentials, and optional `OMS_CUSTOM_HEADERS`. `POSTGRES_DSN` must use the
   same database credentials and the Compose service name `postgres`.
3. Generate a local certificate:

   ```sh
   ./certs/generate-dev-certs.sh
   ```

4. Build and start the stack:

   ```sh
   docker compose up --build -d
   ```

   Podman users can replace that command with:

   ```sh
   podman compose up --build -d
   ```

The PWA is available at `https://localhost:8080` and the backend at
`https://localhost:8443`; the host ports can be changed with `FRONTEND_PORT`
and `BACKEND_PORT` in `.env`. Development certificates are self-signed, so the
browser must trust or bypass its warning for this local setup.

Check service health and logs with:

```sh
docker compose ps
docker compose logs -f backend frontend db-grpc
```

Stop the stack with `docker compose down`. To also remove the PostgreSQL volume,
use `docker compose down -v` (this deletes persisted database data).

## Repository layout

- `backend/`: FastAPI application and Pydantic runtime configuration
- `db-grpc/`: async gRPC and `asyncpg` PostgreSQL gateway
- `frontend/`: React PWA and Nginx runtime environment injection
- `db/init.sql`: PostgreSQL schema and initial seed data
- `admin-manual.md`: administrator setup, secrets, TLS, auth, OMS, and profile guide (`en-US`)
- `user_manual.md`: end-user application guide (`en-US`), mirrored across all language packs under `frontend/src/content/user_manual.*.md` and accessible inside the PWA

See `admin-manual.md` for configuration, secrets, and deployment details, and `user_manual.md` for end-user usage instructions.
