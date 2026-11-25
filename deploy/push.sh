#!/usr/bin/env bash
# ChrisDispatch deployment push — run FROM the dev machine (git-bash). Packages source + pre-built
# web/dist + the pre-built OSRM MLD index + container images, uploads over SSH, then runs bootstrap.
# Images are imported via docker save/load because Docker Hub is blocked from the CN VPS.
#
# Required env:
#   SSH_TARGET=user@120.55.117.18      # SSH login (key auth; sshpass is not installed here)
# Optional env:
#   SSH_KEY=~/.ssh/chrisdispatch_deploy_ed25519   # private key path
#   SSH_PORT=22
#   REMOTE_DIR=~/chrisdispatch         # where the repo lands on the VPS
#
# Prereq: deploy/.env filled in (cp deploy/.env.example deploy/.env; set a strong AUTH_PASS).
set -euo pipefail
cd "$(dirname "$0")/.."

: "${SSH_TARGET:?set SSH_TARGET=user@120.55.117.18}"
REMOTE_DIR="${REMOTE_DIR:-~/chrisdispatch}"
SSH_OPTS=(-p "${SSH_PORT:-22}" -o StrictHostKeyChecking=accept-new)
[ -n "${SSH_KEY:-}" ] && SSH_OPTS+=(-i "$SSH_KEY")
ssh_run() { ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "$@"; }

if [ ! -f deploy/.env ]; then
  echo "ERROR: deploy/.env missing. Run: cp deploy/.env.example deploy/.env  (then set AUTH_PASS)." >&2
  exit 1
fi
set -a; . deploy/.env; set +a
if [ "${AUTH_PASS:-}" = "change-me-to-a-strong-password" ] || [ -z "${AUTH_PASS:-}" ]; then
  echo "ERROR: set a strong AUTH_PASS in deploy/.env first." >&2
  exit 1
fi

echo "[1/5] Ensure web/dist is fresh..."
.venv/Scripts/python.exe scripts/ensure_web_build.py
[ -f web/dist/index.html ] || { echo "ERROR: web/dist build failed." >&2; exit 1; }

echo "[2/5] Upload source + pre-built frontend -> $SSH_TARGET:$REMOTE_DIR ..."
tar cf - --exclude='__pycache__' --exclude='*.pyc' \
  app migrations web/dist alembic.ini scripts/portable-requirements.txt \
  Dockerfile .dockerignore docker-compose.yml Caddyfile deploy \
  | ssh_run "mkdir -p $REMOTE_DIR && tar xf - -C $REMOTE_DIR"

# Provision the private city rules separately from the image and repository.
tar cf - agent/cities/montreal/分单知识库.md | ssh_run "tar xf - -C $REMOTE_DIR"

echo "[3/5] Upload pre-built OSRM MLD index (~1.15 GB; skipped if already present)..."
if ssh_run "test -f $REMOTE_DIR/data/osrm/quebec.osrm.mldgr"; then
  echo "  index already on VPS — skip upload"
else
  ssh_run "mkdir -p $REMOTE_DIR/data/osrm"
  tar cf - data/osrm/quebec.osrm* | ssh_run "tar xf - -C $REMOTE_DIR"
fi
ssh_run "ls $REMOTE_DIR/data/osrm/quebec.osrm.mldgr >/dev/null && echo '  index present:' \$(du -sh $REMOTE_DIR/data/osrm | cut -f1)"

echo "[4/5] Build app image locally + import images (Docker Hub is blocked on the VPS)..."
docker build --provenance=false --sbom=false -t chrisdispatch-app:latest .
docker save chrisdispatch-app:latest osrm/osrm-backend:latest caddy:2 \
  | gzip | ssh_run "gunzip | docker load"
ssh_run "docker image inspect chrisdispatch-app:latest osrm/osrm-backend:latest caddy:2 --format '  loaded {{.RepoTags}} {{.Os}}/{{.Architecture}}'"

echo "[5/5] Run bootstrap on the VPS (swap + docker + auth + compose up + health)..."
ssh_run "cd $REMOTE_DIR && bash deploy/bootstrap.sh"

echo "DONE. Public URL: https://${DOMAIN:-120.55.117.18}/  (basic auth user: ${AUTH_USER})"