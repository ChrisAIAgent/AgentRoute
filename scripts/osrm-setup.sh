#!/usr/bin/env bash
# Self-host OSRM (MLD) for ChrisDispatch road routes. Localhost only.
# Usage: bash scripts/osrm-setup.sh > data/osrm/setup.log 2>&1
# Requires Docker Desktop running. Downloads the Quebec extract once, preprocesses once,
# then (re)starts osrm-routed on 127.0.0.1:5000. Safe to re-run: skips download/preprocess when present.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
DATA_DIR="$ROOT/data/osrm"
# git-bash otherwise rewrites container paths (/opt/..., /data/...) to C:/Program Files/Git/...
export MSYS_NO_PATHCONV=1
DATA_WIN=$(cygpath -m "$DATA_DIR")
PBF="quebec.osm.pbf"
NAME="chrisdispatch-osrm"
mkdir -p "$DATA_DIR"
say(){ echo "[$(date +%H:%M:%S)] $*"; }

say "waiting for docker daemon..."
for i in $(seq 1 90); do
  if docker info >/dev/null 2>&1; then say "docker ready"; break; fi
  sleep 4
done
docker info >/dev/null 2>&1 || { say "ERROR docker daemon not ready"; exit 1; }

say "pulling osrm/osrm-backend..."
docker pull osrm/osrm-backend:latest || { say "ERROR pull failed"; exit 1; }

if [ ! -f "$DATA_DIR/$PBF" ] || [ "$(stat -c %s "$DATA_DIR/$PBF" 2>/dev/null || echo 0)" -lt 500000000 ]; then
  say "downloading Quebec extract (resume + HTTP/1.1 to survive TLS drops)..."
  for attempt in $(seq 1 12); do
    curl -L --http1.1 -C - --retry 5 --retry-delay 5 --retry-all-errors --connect-timeout 30 -m 3600 \
      -o "$DATA_DIR/$PBF" "https://download.geofabrik.de/north-america/canada/quebec-latest.osm.pbf" && break
    say "download attempt $attempt dropped; resuming from $(du -h "$DATA_DIR/$PBF" 2>/dev/null | cut -f1)..."
    sleep 5
  done
fi
SIZE=$(stat -c %s "$DATA_DIR/$PBF" 2>/dev/null || echo 0)
if [ "$SIZE" -lt 500000000 ]; then say "ERROR download incomplete ($SIZE bytes)"; exit 1; fi
say "extract size: $(du -h "$DATA_DIR/$PBF" | cut -f1)"

if [ ! -f "$DATA_DIR/quebec.osrm" ]; then
  # The latest osrm-backend image ships profiles at /opt/car.lua (not /opt/profiles/car.lua).
  say "osrm-extract (car profile)..."
  docker run --rm -t -v "$DATA_WIN:/data" osrm/osrm-backend osrm-extract -p /opt/car.lua "/data/$PBF" || { say "ERROR extract failed"; exit 1; }
  say "osrm-partition (MLD)..."
  docker run --rm -t -v "$DATA_WIN:/data" osrm/osrm-backend osrm-partition /data/quebec.osrm || { say "ERROR partition failed"; exit 1; }
  say "osrm-customize (MLD)..."
  docker run --rm -t -v "$DATA_WIN:/data" osrm/osrm-backend osrm-customize /data/quebec.osrm || { say "ERROR customize failed"; exit 1; }
fi

docker rm -f "$NAME" >/dev/null 2>&1
say "starting osrm-routed on 127.0.0.1:5000..."
docker run -d --name "$NAME" -p 127.0.0.1:5000:5000 -v "$DATA_WIN:/data" osrm/osrm-backend osrm-routed --algorithm mld /data/quebec.osrm || { say "ERROR run failed"; exit 1; }

say "health check..."
for i in $(seq 1 30); do
  code=$(curl -s -m 8 -o /tmp/osrm_health.json -w "%{http_code}" "http://127.0.0.1:5000/route/v1/driving/-73.51757,45.40021;-73.5673,45.5017?overview=false" 2>/dev/null)
  if [ "$code" = "200" ]; then say "OSRM READY (HTTP 200)"; head -c 300 /tmp/osrm_health.json; echo; exit 0; fi
  sleep 3
done
say "ERROR OSRM not healthy"; docker logs --tail 30 "$NAME"; exit 1