#!/bin/sh
set -eu

escape_js() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

escape_json() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\r\n'
}

sanitize_service_name() {
  val=$(printf '%s' "$1" | tr -cd 'A-Za-z0-9._-')
  if [ -z "$val" ]; then
    printf '%s' "phedron-frontend"
  else
    printf '%s' "$val"
  fi
}

SERVICE_NAME_RAW="${SERVICE_NAME:-${OTEL_SERVICE_NAME:-phedron-frontend}}"
SERVICE_NAME_SAFE=$(sanitize_service_name "$SERVICE_NAME_RAW")

log_json() {
  level="$1"
  msg="$2"
  ts=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
  msg_esc=$(escape_json "$msg")
  line=$(printf '{"timestamp":"%s","level":"%s","service":"%s","message":"%s"}' "$ts" "$level" "$SERVICE_NAME_SAFE" "$msg_esc")
  if [ "$level" = "WARNING" ] || [ "$level" = "ERROR" ] || [ "$level" = "CRITICAL" ]; then
    printf '%s\n' "$line" >&2
  else
    printf '%s\n' "$line"
  fi
}

# Sync configured service name into nginx NDJSON access log format when writable.
NGINX_CONF="/etc/nginx/conf.d/default.conf"
if [ -w "$NGINX_CONF" ] && [ "$SERVICE_NAME_SAFE" != "phedron-frontend" ]; then
  sed -i "s/\"service\":\"phedron-frontend\"/\"service\":\"${SERVICE_NAME_SAFE}\"/" "$NGINX_CONF"
fi

KEYCLOAK_URL_ESC=$(escape_js "${KEYCLOAK_URL:-}")
KEYCLOAK_REALM_ESC=$(escape_js "${KEYCLOAK_REALM:-}")
KEYCLOAK_CLIENT_ID_ESC=$(escape_js "${KEYCLOAK_CLIENT_ID:-}")
ORDER_MANAGER_RESOURCE_ID_ESC=$(escape_js "${ORDER_MANAGER_RESOURCE_ID:-order-manager}")
ORDER_MANAGER_ROLE_ESC=$(escape_js "${ORDER_MANAGER_ROLE:-operator}")
ADMIN_ROLE_ESC=$(escape_js "${ADMIN_ROLE:-pac-admin}")
SESSION_IDLE_TIMEOUT_SECONDS_ESC=$(escape_js "${SESSION_IDLE_TIMEOUT_SECONDS:-900}")
API_BASE_URL_ESC=$(escape_js "${API_BASE_URL:-}")
NATIVE_REDIRECT_URI_ESC=$(escape_js "${NATIVE_REDIRECT_URI:-com.phedron.orderhub://oauth2redirect}")
KEYCLOAK_OFFLINE_ACCESS_ESC=$(escape_js "${KEYCLOAK_OFFLINE_ACCESS:-}")
OTEL_ENABLED_ESC=$(escape_js "${OTEL_ENABLED:-false}")
OTEL_SERVICE_NAME_ESC=$(escape_js "${OTEL_SERVICE_NAME:-$SERVICE_NAME_SAFE}")
OTEL_SAMPLE_RATE_ESC=$(escape_js "${OTEL_SAMPLE_RATE:-1.0}")

cat <<EOF > /usr/share/nginx/html/env-config.js
window.__ENV__ = {
  KEYCLOAK_URL: "${KEYCLOAK_URL_ESC}",
  KEYCLOAK_REALM: "${KEYCLOAK_REALM_ESC}",
  KEYCLOAK_CLIENT_ID: "${KEYCLOAK_CLIENT_ID_ESC}",
  ORDER_MANAGER_RESOURCE_ID: "${ORDER_MANAGER_RESOURCE_ID_ESC}",
  ORDER_MANAGER_ROLE: "${ORDER_MANAGER_ROLE_ESC}",
  ADMIN_ROLE: "${ADMIN_ROLE_ESC}",
  SESSION_IDLE_TIMEOUT_SECONDS: "${SESSION_IDLE_TIMEOUT_SECONDS_ESC}",
  API_BASE_URL: "${API_BASE_URL_ESC}",
  NATIVE_REDIRECT_URI: "${NATIVE_REDIRECT_URI_ESC}",
  KEYCLOAK_OFFLINE_ACCESS: "${KEYCLOAK_OFFLINE_ACCESS_ESC}",
  OTEL_ENABLED: "${OTEL_ENABLED_ESC}",
  OTEL_SERVICE_NAME: "${OTEL_SERVICE_NAME_ESC}",
  OTEL_SAMPLE_RATE: "${OTEL_SAMPLE_RATE_ESC}"
};
EOF

log_json "INFO" "Injected runtime env-config.js and starting nginx (port=8080)"

exec "$@"
