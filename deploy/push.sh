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
. deploy/osrm-config.sh
if [ "${AUTH_PASS:-}" = "change-me-to-a-strong-password" ] || [ -z "${AUTH_PASS:-}" ]; then
  echo "ERROR: set a strong AUTH_PASS in deploy/.env first." >&2
  exit 1
fi
if [[ ! "$CHRISDISPATCH_OSRM_DATA_DIR" =~ ^(\./)?[a-zA-Z0-9._-]+(/[a-zA-Z0-9._-]+)*$ ]] ||
   [[ "/$CHRISDISPATCH_OSRM_DATA_DIR/" == */../* ]]; then
  echo 'ERROR: push.sh requires a project-relative OSRM data directory without parent traversal.' >&2
  exit 1
fi
if [ ! -s "$CHRISDISPATCH_OSRM_DATA_DIR/$CHRISDISPATCH_OSRM_DATASET" ] ||
   [ ! -s "$CHRISDISPATCH_OSRM_DATA_DIR/$CHRISDISPATCH_OSRM_DATASET.mldgr" ]; then
  echo "ERROR: missing prepared MLD index for $CHRISDISPATCH_OSRM_DATASET in $CHRISDISPATCH_OSRM_DATA_DIR." >&2
  exit 1
fi
knowledge_city=${CHRISDISPATCH_CITY_KNOWLEDGE:-}
if [ -n "$knowledge_city" ]; then
  if [[ ! "$knowledge_city" =~ ^[a-z0-9_-]{2,40}$ ]] ||
     [ ! -f "agent/cities/$knowledge_city/分单知识库.md" ]; then
    echo 'ERROR: the configured private city knowledge file is missing or invalid.' >&2
    exit 1
  fi
fi
index_files=("$CHRISDISPATCH_OSRM_DATASET")
for file in "$CHRISDISPATCH_OSRM_DATA_DIR"/"$CHRISDISPATCH_OSRM_DATASET".*; do
  [ -f "$file" ] && index_files+=("${file##*/}")
done
checksums=$(cd "$CHRISDISPATCH_OSRM_DATA_DIR" && sha256sum -- "${index_files[@]}")
remote_index_dir="cd $REMOTE_DIR && cd '$CHRISDISPATCH_OSRM_DATA_DIR'"

echo "[1/5] Build web/dist from the current frontend source..."
npm run build --prefix web
[ -f web/dist/index.html ] || { echo "ERROR: web/dist build failed." >&2; exit 1; }

echo "[2/5] Upload source + pre-built frontend -> $SSH_TARGET:$REMOTE_DIR ..."
tar cf - --exclude='__pycache__' --exclude='*.pyc' \
  app migrations web/dist alembic.ini scripts/portable-requirements.txt \
  Dockerfile .dockerignore docker-compose.yml Caddyfile deploy \
  | ssh_run "mkdir -p $REMOTE_DIR && tar xf - -C $REMOTE_DIR"

if [ -n "$knowledge_city" ]; then
  tar cf - "agent/cities/$knowledge_city/分单知识库.md" | ssh_run "tar xf - -C $REMOTE_DIR"
fi

echo "[3/5] Provision OSRM index $CHRISDISPATCH_OSRM_DATASET ($CHRISDISPATCH_OSRM_DATA_VERSION)..."
if ssh_run "$remote_index_dir && test -f '$CHRISDISPATCH_OSRM_DATASET.mldgr'"; then
  if ! printf '%s\n' "$checksums" | ssh_run "$remote_index_dir && sha256sum --check --status"; then
    echo 'ERROR: the existing OSRM index differs. Choose a new data directory for the new version.' >&2
    exit 1
  fi
  echo '  matching index already on VPS'
else
  stage=$(ssh_run "cd $REMOTE_DIR && mkdir -p '$CHRISDISPATCH_OSRM_DATA_DIR' && cd '$CHRISDISPATCH_OSRM_DATA_DIR' && mktemp -d .upload.XXXXXXXX")
  [[ "$stage" =~ ^\.upload\.[a-zA-Z0-9]{8}$ ]]
  tar cf - -C "$CHRISDISPATCH_OSRM_DATA_DIR" -- "${index_files[@]}" |
    ssh_run "$remote_index_dir && tar xf - -C '$stage'"
  printf '%s\n' "$checksums" | ssh_run "$remote_index_dir && cd '$stage' && sha256sum --check --status"
  marker="$stage/$CHRISDISPATCH_OSRM_DATASET.mldgr"
  # Promote verified files and publish the readiness file last.
  ssh_run "$remote_index_dir && test ! -e '$CHRISDISPATCH_OSRM_DATASET.mldgr' &&
    for file in '$stage'/*; do [ \"\$file\" = '$marker' ] || mv -- \"\$file\" . || exit 1; done &&
    mv -- '$marker' . && rmdir -- '$stage'"
fi

echo "[4/5] Build app image locally + import images (Docker Hub is blocked on the VPS)..."
docker build --provenance=false --sbom=false -t chrisdispatch-app:latest .
docker save chrisdispatch-app:latest osrm/osrm-backend:latest caddy:2 \
  | gzip | ssh_run "gunzip | docker load"
ssh_run "docker image inspect chrisdispatch-app:latest osrm/osrm-backend:latest caddy:2 --format '  loaded {{.RepoTags}} {{.Os}}/{{.Architecture}}'"

echo "[5/5] Run bootstrap on the VPS (swap + docker + auth + compose up + health)..."
ssh_run "cd $REMOTE_DIR && bash deploy/bootstrap.sh"

echo "DONE. Public URL: https://${DOMAIN:-120.55.117.18}/  (login user: ${AUTH_USER})"
