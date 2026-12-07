#!/bin/sh
set -eu

OUT_DIR="$(cd "$(dirname "$0")" && pwd)"
DAYS="${1:-365}"
CN="${2:-localhost}"

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
  -sha256 -nodes -days "$DAYS" \
  -keyout "${OUT_DIR}/tls.key" \
  -out "${OUT_DIR}/tls.crt" \
  -subj "/CN=${CN}/O=Phedron Staging" \
  -addext "subjectAltName=DNS:${CN},DNS:backend,IP:127.0.0.1"

chmod 600 "${OUT_DIR}/tls.key"
chmod 644 "${OUT_DIR}/tls.crt"

echo "Generated self-signed TLS certificate in ${OUT_DIR}/tls.crt and ${OUT_DIR}/tls.key"
