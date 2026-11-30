"""Uncached check of an instance's configured OSRM coverage."""

import math

from app.config import OSRM_DATASET, OSRM_DATA_VERSION, OSRM_MAX_SNAP_M, OSRM_PROBE, OSRM_PROFILE, OSRM_URL
from app.services.road_matrix import _get


def probe_coordinates(value):
    first, second = value.split(";")
    points = []
    for text in (first, second):
        lng, lat = map(float, text.split(","))
        if not (-180 <= lng <= 180 and -90 <= lat <= 90):
            raise ValueError("Coordinates are outside the valid longitude/latitude ranges")
        points.append(f"{lng:.6f},{lat:.6f}")
    if points[0] == points[1]:
        raise ValueError("Choose two distinct probe points")
    return ";".join(points)


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _matrix_shape_valid(matrix):
    return (isinstance(matrix, list) and len(matrix) == 2
            and all(isinstance(row, list) and len(row) == 2 for row in matrix))


def road_status():
    result = {"status": "unavailable", "dataset": OSRM_DATASET or None, "version": OSRM_DATA_VERSION or None}
    if not all((OSRM_URL, OSRM_DATASET, OSRM_DATA_VERSION, OSRM_PROBE)):
        return {**result, "reason": "road_probe_not_configured"}
    try:
        coordinates = probe_coordinates(OSRM_PROBE)
    except (ValueError, OverflowError):
        return {**result, "reason": "invalid_road_probe"}
    try:
        # Use the same endpoint as the solver and bypass its matrix cache.
        data = _get(f"{OSRM_URL}/table/v1/{OSRM_PROFILE}/{coordinates}?annotations=distance,duration")
    except OSError:
        return {**result, "reason": "osrm_unreachable"}
    except ValueError:
        return {**result, "reason": "invalid_road_matrix"}

    invalid_matrix = {**result, "reason": "invalid_road_matrix"}
    if not isinstance(data, dict) or "code" not in data:
        return invalid_matrix
    if data["code"] != "Ok":
        return {**result, "reason": "osrm_error", "code": data["code"], "message": data.get("message")}

    sources, destinations = data.get("sources"), data.get("destinations")
    if not isinstance(sources, list) or not isinstance(destinations, list) or len(sources) != 2 or len(destinations) != 2:
        return invalid_matrix
    waypoints = [*sources, *destinations]
    if any(not isinstance(point, dict) or "distance" not in point for point in waypoints):
        return invalid_matrix
    if any(not _finite_number(point["distance"]) or point["distance"] < 0 for point in waypoints):
        return invalid_matrix
    if any(point["distance"] > OSRM_MAX_SNAP_M for point in waypoints):
        return {**result, "reason": "probe_snap_too_far"}

    matrices = (data.get("distances"), data.get("durations"))
    if any(not _matrix_shape_valid(matrix) for matrix in matrices):
        return invalid_matrix
    if not all(
        _finite_number(matrix[i][j]) and matrix[i][j] > 0
        for matrix in matrices for i, j in ((0, 1), (1, 0))
    ):
        return {**result, "reason": "probe_matrix_unusable"}
    return {**result, "status": "ok", "osm_data_timestamp": data.get("data_version")}


if __name__ == "__main__":
    import json

    status = road_status()
    print(json.dumps(status))
    raise SystemExit(status["status"] != "ok")
