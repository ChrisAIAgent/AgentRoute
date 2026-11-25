#!/usr/bin/env bash
# ChrisDispatch single-tenant bootstrap — run ON the Ubuntu 22.04 VPS (2C2G), from the uploaded repo.
# Idempotent: safe to re-run. Does NOT preprocess OSRM (the 1.15 GB MLD index must be uploaded first).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "[1/6] 2G swap (OOM buffer for OSRM + solver peaks on 2G RAM)..."
if ! swapon --show=NAME --noheadings | grep -q '^/swapfile$'; then
  if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    chmod 600 /swapfile
    mkswap /swapfile
  fi
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
free -h | awk '/Swap/{print "  swap:", $2}'

echo "[2/6] Docker engine + compose plugin (Aliyun mirror — download.docker.com is reset from CN VPS)..."
if ! command -v docker >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl gnupg
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://mirrors.aliyun.com/docker-ce/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
docker compose version

echo "[3/6] OSRM pre-built index check (never preprocess on 2G)..."
if [ ! -f data/osrm/quebec.osrm.mldgr ]; then
  echo "ERROR: data/osrm/quebec.osrm.mldgr missing." >&2
  echo "Upload the pre-built MLD index from the dev machine first (deploy/push.sh does this)." >&2
  echo "Running osrm-extract/partition/customize on 2G will OOM — do not attempt it here." >&2
  exit 1
fi
echo "  index present: $(du -sh data/osrm | cut -f1)"

echo "[4/6] Edge credential (bcrypt hash via Caddy) + self-signed TLS cert..."
if [ ! -f deploy/.env ]; then
  echo "ERROR: deploy/.env missing. Copy deploy/.env.example to deploy/.env and set AUTH_PASS." >&2
  exit 1
fi
set -a; . deploy/.env; set +a
: "${AUTH_USER:?AUTH_USER not set in deploy/.env}"
: "${AUTH_PASS:?AUTH_PASS not set in deploy/.env}"
if [ "$AUTH_PASS" = "change-me-to-a-strong-password" ]; then
  echo "ERROR: change the default AUTH_PASS in deploy/.env before exposing publicly." >&2
  exit 1
fi
AUTH_HASH=$(docker run --rm caddy:2 caddy hash-password --plaintext "$AUTH_PASS")
export AUTH_USER AUTH_HASH DOMAIN
echo "  user: $AUTH_USER  domain: ${DOMAIN:-<IP-only, self-signed TLS>}"

# A bare `:443` Caddy site with `tls internal` has no subjects -> issues no leaf cert -> handshake fails.
# Generate a static self-signed cert (SAN covers the public IP + localhost) so any host works with -k.
command -v openssl >/dev/null 2>&1 || { export DEBIAN_FRONTEND=noninteractive; apt-get install -y -qq openssl; }
mkdir -p deploy/certs
if [ ! -f deploy/certs/cert.pem ] || [ ! -f deploy/certs/key.pem ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -keyout deploy/certs/key.pem -out deploy/certs/cert.pem -days 3650 \
    -subj "/CN=chrisdispatch" \
    -addext "subjectAltName=IP:${PUBLIC_IP:-120.55.117.18},IP:127.0.0.1,DNS:localhost" 2>/dev/null
  chmod 600 deploy/certs/key.pem
  echo "  generated self-signed cert (SAN: IP:${PUBLIC_IP:-120.55.117.18}, IP:127.0.0.1, DNS:localhost)"
else
  echo "  reusing existing self-signed cert"
fi

echo "[5/6] Verify pre-loaded images + start stack (Docker Hub is blocked here — no build/pull)..."
mkdir -p data
for img in chrisdispatch-app:latest osrm/osrm-backend:latest caddy:2; do
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    echo "ERROR: image $img not loaded. Run deploy/push.sh from the dev machine to import images." >&2
    exit 1
  fi
done
docker compose up -d --no-build
docker compose ps

echo "[6/6] Health check (app + solver)..."
for i in $(seq 1 30); do
  if curl -fsS -k -u "$AUTH_USER:$AUTH_PASS" https://localhost/api/health 2>/dev/null; then
    echo ""
    echo "APP_HEALTHY — public URL: https://${DOMAIN:-120.55.117.18}/  (user: $AUTH_USER)"
    echo "OSRM internal: http://osrm:5000 (verify road routes from the UI next)."
    exit 0
  fi
  sleep 2
done
echo "ERROR: app did not become healthy. Logs:" >&2
docker compose logs --tail 40 app >&2
exit 1