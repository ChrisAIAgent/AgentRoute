"""Replay the private 64 + 8 frozen route cases without writing any Plan."""

import argparse
import gzip
import hashlib
import json
import math
import statistics
from itertools import chain
from pathlib import Path

from app.services.matrix import build_matrix
from app.services.route_analysis import _candidate_orders, proximity_groups, same_address_groups
from app.services.route_pipeline import FixedRoute, optimize
from app.services.road_topology import load_topology


ROOT = Path(__file__).resolve().parents[1] / "Agent Test Runs"
PLAN = ROOT / "20261128-64-route-technical-audit"
HISTORY = ROOT / "daily-data-tac-benchmark"
PROTO = ROOT / "20261127-skeleton-wait-reinsert"
ABLATION = ROOT / "20261127-forward-risk-ablations"
OUT = ROOT / "20261128-single-route-regression"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def plan_cases(use_topology=False):
    inputs = read(PLAN / "inputs.json")
    with gzip.open(PLAN / "osrm-matrix.json.gz", "rt", encoding="utf-8") as stream:
        frozen = json.load(stream)
    assert sha(PLAN/"inputs.json") == frozen["input_sha256"]
    point = {tuple(p): i for i, p in enumerate(frozen["points"])}

    def index(lat, lng):
        return point[round(lat, 6), round(lng, 6)]

    matrix = dict(metres=frozen["distances_m"], travel=[[math.ceil(s/60) for s in row]
                                                        for row in frozen["durations_s"]], ends={})
    visits = {v["id"]: v for v in inputs["visits"]}
    indices = {v["id"]: index(v["lat"], v["lng"]) for v in visits.values()}
    proposals = {r["number"]: r for r in read(HISTORY/"manual-review-01-16-and-refine-17-64.json")["proposals"]}
    manual = {r["number"]: r for r in read(HISTORY/"manual-review-01-16-and-refine-17-64.json")["review"]}
    packs = {
        "v127": read(HISTORY/"followup-direction-closing-17-64.json")["routes"],
        "v142": read(HISTORY/"street-continuity-31-64.json")["proposals"],
        "v155": read(HISTORY/"review-41-64-acadie-first.json")["routes"],
        "v167": read(HISTORY/"review-40-50-v167.json")["routes"],
        "v171": read(HISTORY/"review-51-64-v171.json")["routes"],
    }
    for r in inputs["routes"]:
        name = r["number"]
        driver = r["driver"]
        did = driver["id"]
        indices["depot", did] = index(driver["start_lat"], driver["start_lng"])
        matrix["ends"][did] = index(driver["end_lat"], driver["end_lng"])
        lookup = {visits[vid]["name"]: vid for vid in r["before"]}

        def decode(order):
            if not order:
                return []
            if isinstance(order, dict):
                return [s["visit_id"] for s in order["steps"] if s["visit_id"] is not None]
            if isinstance(order[0], dict):
                order = [s["key"] for s in order]
            return [lookup[v] for v in order] if isinstance(order[0], str) else list(order)

        archives = [("v172", r["after"])]
        if name in proposals:
            older = proposals[name]
            archives.append((f"v{older.get('saved_version', 89)}", decode(older["after_keys"])))
        if name in manual:
            archives.append(("v89", decode(manual[name]["after"])))
        for version, pack in packs.items():
            for older in pack:
                if older["number"] == name:
                    order = older.get("after_ids") or older.get("after")
                    if order:
                        archives.append((f"{version}_archive", decode(order)))
        relevant = {vid: visits[vid] for vid in r["before"]}
        topology = load_topology(inputs["project"], relevant.values()) if use_topology else None
        if use_topology:
            assert topology is not None
        yield name, FixedRoute(driver, relevant, indices, matrix, r["departure"], r["before"],
                               topology=topology, hard_groups=same_address_groups(list(relevant.values()))), archives


def holdout_cases(refresh, use_topology=False):
    source = PROTO/"冻结路线与回插诊断.json"
    raw = read(source)
    ablation = read(ABLATION/"冻结候选与诊断.json")
    matrix_path = OUT/"11.27-matrices.json.gz"
    if refresh:
        matrices = {}
        for name, case in raw.items():
            matrix = build_matrix(case["snapshot"])
            assert matrix["source"] == "osrm" and not matrix["fallback_cells"], name
            matrices[name] = {k:v for k,v in matrix.items() if k in ("travel", "metres", "ends", "vehicle_travel")}
        with gzip.open(matrix_path, "wt", encoding="utf-8") as stream:
            json.dump({"source_sha256":sha(source), "matrices":matrices}, stream)
    with gzip.open(matrix_path, "rt", encoding="utf-8") as stream:
        frozen = json.load(stream)
    assert frozen["source_sha256"] == sha(source)
    for name, case in raw.items():
        snap = case["snapshot"]
        driver, = snap["drivers"]
        matrix = frozen["matrices"][name]
        for k in ("ends", "vehicle_travel"):
            matrix[k] = {int(v): data for v, data in matrix[k].items()}
        visits = {v["id"]: v for v in snap["visits"]}
        indices = {vid: i for i, vid in enumerate(visits)}
        indices["depot", driver["id"]] = len(visits)
        trace = case["route"]
        baseline = trace["baseline"]
        archives = [(f"11.27_{kind}", trace[kind]["order"]) for kind in ("control", "selected")]
        for index, alternative in enumerate(trace["traces"], 1):
            for phase in ("before", "after"):
                archives.append((f"11.27_skeleton_{index}_{phase}", alternative[phase]["order"]))
        archives.extend((f"11.27_ablation_{i}", order)
                        for i, order in enumerate(ablation[name]["route"]["base_orders"]))
        topology = load_topology(snap["project"], visits.values()) if use_topology else None
        if use_topology:
            assert topology is not None
        route = FixedRoute(driver, visits, indices, matrix, case["departure"], baseline["order"],
                           topology=topology, hard_groups=same_address_groups(list(visits.values())))
        replayed = route.measure(route.base_order, {})
        assert replayed["duration_min"] == baseline["elapsed"], name
        yield name, route, archives


def local_proposals(route):
    visits = list(route.visits.values())
    return _candidate_orders(list(route.base_order), route.visits, route.indices, route.matrix, route.departure,
                             (route.driver["id"], route.depot), same_address_groups(visits), proximity_groups(visits))


def compact(result):
    wanted = ("candidate_id", "sources", "order", "duration_min", "distance_km", "avoidable_late_min",
              "overtime_min", "new_red", "minimum_close_slack", "street_reentries", "zone_reentries",
              "unavoidable", "slack", "red_count", "yellow_deficit")
    result = {**result, "rows": [{k: row[k] for k in wanted} for row in result["rows"]]}
    for phase in ("baseline", "selected"):
        row = result[phase]
        result[phase] = {**{k: row[k] for k in wanted}, "wait_min": row["timing"]["wait_min"]}
    return result


def checks(rows, achraf_fast_guard, tao_fallback):
    chosen = lambda name: rows[name]["selected"]
    archive = lambda name, source: next(row for row in rows[name]["rows"] if source in row["sources"])
    verdict = lambda name, candidate: next(v["code"] for v in rows[name]["diagnostics"]["verdicts"]
                                          if v["candidate_id"] == candidate["candidate_id"])
    r17 = chosen("17")
    r37 = chosen("37")
    r47 = chosen("47")
    r46, r51 = chosen("46"), chosen("51")
    achraf = achraf_fast_guard
    anjum = chosen("MTL-Anjum-2")
    red37 = archive("37", "v172")["new_red"]
    return {
        "17_zero_avoidable": r17["avoidable_late_min"] == 0 and r17["duration_min"] <= 318
        and verdict("17", archive("17", "v172")) == "ADDS_AVOIDABLE_LATENESS",
        "37_keep_champlain_safe": not r37["new_red"] and r37["avoidable_late_min"] == 0
        and r37["duration_min"] <= 334 and len(red37) == 2
        and all(r37["slack"][x["visit_id"]] >= 15 for x in red37),
        "47_low_cost_safe": not r47["new_red"] and r47["avoidable_late_min"] <= 29
        and verdict("47", archive("47", "v172")) in ("ADDS_AVOIDABLE_LATENESS", "ADDS_RED_STOP")
        and tao_fallback["decision"] == "KEEP_ORIGINAL" and tao_fallback["selected"]["duration_min"] == 316
        and tao_fallback["selected"]["avoidable_late_min"] == 29
        and any(v["code"] in ("ADDS_AVOIDABLE_LATENESS", "ADDS_RED_STOP") and v["new_red"]
                for v in tao_fallback["diagnostics"]["verdicts"]),
        "46_and_51_wait": r46["duration_min"] <= 216 and r46["wait_min"] <= 33 and not r46["new_red"]
        and r51["wait_min"] == 0 and not r51["new_red"],
        "05_keep_original": chosen("05")["candidate_id"] == "current" and chosen("05")["duration_min"] == 222,
        "03_decline_negative_gain": chosen("03")["street_reentries"] <= rows["03"]["baseline"]["street_reentries"]
        and verdict("03", archive("03", "v172")) in ("BREAKS_CORRIDOR", "KEEP_ORIGINAL_NEGLIGIBLE_GAIN"),
        "achraf_S12_keep_original": achraf["decision"] == "KEEP_ORIGINAL" and any(
            x == {"visit_id":12, "before":72, "after":10, "drop":62}
            for v in achraf["diagnostics"]["verdicts"] if v["code"] == "ADDS_RED_STOP" for x in v["new_red"]),
        "anjum_S12_rescue": anjum["avoidable_late_min"] == 0 and anjum["order"][10] == 12 and anjum["slack"][12] == 37
        and any(s["visit_id"] == 1 and s["minutes"] == 3 for s in anjum["unavoidable"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-osrm", action="store_true")
    parser.add_argument("--topology", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    rows = {}
    achraf_fast_guard = tao_fallback = None
    topology_coverage = []
    for name, route, archives in chain(plan_cases(args.topology), holdout_cases(args.refresh_osrm, args.topology)):
        if route.topology:
            topology_coverage.append((len(route.topology.ways), len(route.ids)))
        result = optimize(route, archives=archives, local_orders=local_proposals(route))
        rows[name] = compact(result)
        if name == "MTL-Achraf-2":
            by_id = next(row for row in result["rows"] if any(x["visit_id"] == 12 and x["after"] == 10 for x in row["new_red"]))
            achraf_fast_guard = compact(optimize(route, archives=(("historical_fast_389", by_id["order"]),), generate=False))
        if name == "47":
            candidates = dict(archives)
            original = FixedRoute(route.driver, route.visits, route.indices, route.matrix,
                                  route.departure, candidates["v115"], topology=route.topology, hard_groups=route.hard_groups)
            tao_fallback = compact(optimize(original, archives=(("v172", candidates["v172"]),), generate=False))
    verdicts = checks(rows, achraf_fast_guard, tao_fallback)
    assert len(rows) == 72
    for result in rows.values():
        assert sorted(result["baseline"]["order"]) == sorted(result["selected"]["order"])
        assert result["solve_ms"] > 0 and result["diagnostics"]["stops"]
    summary = dict(cases=len(rows), assertions=verdicts, elapsed_ms=dict(
        median=statistics.median(r["solve_ms"] for r in rows.values()), max=max(r["solve_ms"] for r in rows.values())),
        inputs=dict(plan_matrix_sha256=sha(PLAN/"osrm-matrix.json.gz"), holdout_matrix_sha256=sha(OUT/"11.27-matrices.json.gz")))
    if args.topology:
        summary["topology_coverage"] = {"oneway_stops":sum(a for a, _ in topology_coverage),
                                         "all_stops":sum(b for _, b in topology_coverage)}
    name = "regression-topology.json" if args.topology else "regression.json"
    save(OUT/name, dict(summary=summary, routes=rows, achraf_fast_guard=achraf_fast_guard, tao_fallback=tao_fallback))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not all(verdicts.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
