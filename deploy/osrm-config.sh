# Sourced after deploy/.env by the two deployment entry points.
: "${CHRISDISPATCH_OSRM_DATASET:?Set the prepared .osrm file name in deploy/.env}"
: "${CHRISDISPATCH_OSRM_DATA_VERSION:?Set the prepared index version in deploy/.env}"
: "${CHRISDISPATCH_OSRM_PROBE:?Set two local lon,lat probe points in deploy/.env}"
if [[ ! "$CHRISDISPATCH_OSRM_DATASET" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*\.osrm$ ]]; then
  echo 'ERROR: CHRISDISPATCH_OSRM_DATASET must be a .osrm file name without a directory.' >&2
  return 1
fi
export CHRISDISPATCH_OSRM_DATASET CHRISDISPATCH_OSRM_DATA_VERSION CHRISDISPATCH_OSRM_PROBE
export CHRISDISPATCH_OSRM_DATA_DIR="${CHRISDISPATCH_OSRM_DATA_DIR:-./data/osrm}"
