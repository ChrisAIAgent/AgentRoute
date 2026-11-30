#!/usr/bin/env bash
# Self-host OSRM (MLD) for ChrisDispatch road routes. Localhost only.
# Usage: bash scripts/osrm-setup.sh > data/osrm/setup.log 2>&1
# Prepares the named extract once and starts osrm-routed on 127.0.0.1:5000.
# Existing MTL developer installations retain the Quebec defaults.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
DATA_DIR="${CHRISDISPATCH_OSRM_DATA_DIR:-data/osrm}"
DATASET="${CHRISDISPATCH_OSRM_DATASET:-quebec.osrm}"
PBF_URL="${CHRISDISPATCH_OSRM_PBF_URL:-}"
PROBE="${CHRISDISPATCH_OSRM_PROBE:-}"
if [ "$DATASET" = quebec.osrm ]; then
  PBF_URL="${PBF_URL:-https://download.geofabrik.de/north-america/canada/quebec-latest.osm.pbf}"
  PROBE="${PROBE:--73.51757,45.40021;-73.5673,45.5017}"
fi
if [[ ! "$DATASET" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*\.osrm$ ]] ||
   [[ ! "$PROBE" =~ ^-?[0-9]+(\.[0-9]+)?,-?[0-9]+(\.[0-9]+)?\;-?[0-9]+(\.[0-9]+)?,-?[0-9]+(\.[0-9]+)?$ ]]; then
  echo 'Set a .osrm filename and two local lon,lat probe points.' >&2
  exit 1
fi
mkdir -p "$DATA_DIR"
# git-bash otherwise rewrites container paths (/opt/..., /data/...) to C:/Program Files/Git/...
export MSYS_NO_PATHCONV=1
DATA_HOST=$(cd "$DATA_DIR" && pwd)
if command -v cygpath >/dev/null; then DATA_HOST=$(cygpath -m "$DATA_HOST"); fi
PBF="${DATASET%.osrm}.osm.pbf"
NAME="chrisdispatch-osrm"
say(){ echo "[$(date +%H:%M:%S)] $*"; }

say "waiting for docker daemon..."
for i in $(seq 1 90); do
  if docker info >/dev/null 2>&1; then say "docker ready"; break; fi
  sleep 4
done
docker info >/dev/null 2>&1 || { say "ERROR docker daemon not ready"; exit 1; }

docker image inspect osrm/osrm-backend:latest >/dev/null 2>&1 || docker pull osrm/osrm-backend:latest

if [ ! -s "$DATA_DIR/$DATASET" ] || [ ! -s "$DATA_DIR/$DATASET.mldgr" ]; then
  if [ ! -s "$DATA_DIR/$PBF" ]; then
    : "${PBF_URL:?Set CHRISDISPATCH_OSRM_PBF_URL or provide the matching .osm.pbf file}"
    say "downloading $PBF (resumable)..."
    curl --fail -L --http1.1 -C - --retry 5 --retry-delay 5 --retry-all-errors --connect-timeout 30 -m 3600 \
      -o "$DATA_DIR/$PBF.partial" "$PBF_URL"
    mv -- "$DATA_DIR/$PBF.partial" "$DATA_DIR/$PBF"
  fi
  # The latest osrm-backend image ships profiles at /opt/car.lua (not /opt/profiles/car.lua).
  say "osrm-extract (car profile)..."
  docker run --rm -v "$DATA_HOST:/data" osrm/osrm-backend osrm-extract -p /opt/car.lua "/data/$PBF"
  say "osrm-partition (MLD)..."
  docker run --rm -v "$DATA_HOST:/data" osrm/osrm-backend osrm-partition "/data/$DATASET"
  say "osrm-customize (MLD)..."
  docker run --rm -v "$DATA_HOST:/data" osrm/osrm-backend osrm-customize "/data/$DATASET"
fi

docker rm -f "$NAME" >/dev/null 2>&1 || true
say "starting osrm-routed on 127.0.0.1:5000..."
docker run -d --name "$NAME" -p 127.0.0.1:5000:5000 -v "$DATA_HOST:/data:ro" osrm/osrm-backend osrm-routed --algorithm mld "/data/$DATASET"

say "health check..."
for i in $(seq 1 30); do
  if curl -fsS -m 8 -o /dev/null "http://127.0.0.1:5000/route/v1/driving/$PROBE?overview=false&radiuses=5000;5000"; then
    say "OSRM READY ($DATASET)"; exit 0
  fi
  sleep 3
done
say "ERROR OSRM not healthy"; docker logs --tail 30 "$NAME"; exit 1
