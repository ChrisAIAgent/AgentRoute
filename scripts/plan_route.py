"""Reusable agent command for "human Assign -> agent route-order" on a live Plan.

Subcommands (existing REST interfaces only; never calls Optimize/optimize-routes/assign-and-optimize):
  read  --pid N --driver NAME            report driver, stop count, load, shift, current order, version
  eval  --pid N --driver NAME [--candidate "order,no,..." ...] [--expect-version V]
                                         OSRM /table simulation of current + candidates (read-only)
  write --pid N --driver NAME --order "order,no,..." --version V
                                         PATCH steps with If-Match, readback invariants

Auth: deploy/.env (AUTH_USER/AUTH_PASS). TLS: pinned server cert, cached in ~/.cache/chrisdispatch/.
OSRM: fetched through the VPS app container (SSH_TARGET/SSH_KEY/APP_CONTAINER env overrides).
Conventions match app/services/matrix.py road mode: travel_min=ceil(OSRM s/60), distance=OSRM m,
depot=project depot when driver start coords absent. ETA: start=max(arrival,tw_start),
late=max(0,arrival-tw_end). Same-address groups (<100 m) must stay adjacent.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = os.getenv("PLAN_BASE", "https://203.0.113.10")
SSH_TARGET = os.getenv("SSH_TARGET", "root@203.0.113.10")
SSH_KEY = os.getenv("SSH_KEY", str(Path.home() / ".ssh/chrisdispatch_deploy_ed25519"))
APP_CONTAINER = os.getenv("APP_CONTAINER", "chrisdispatch-app-1")
CERT = Path.home() / ".cache/chrisdispatch/server-cert.pem"


def client():
    env = {}
    for line in (ROOT / "deploy/.env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    if not CERT.exists():
        CERT.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["ssh", "-i", SSH_KEY, "-o", "StrictHostKeyChecking=accept-new", SSH_TARGET,
                            "cat ~/chrisdispatch/deploy/certs/cert.pem"], capture_output=True, text=True, check=True)
        CERT.write_text(r.stdout, encoding="utf-8")
    return httpx.Client(base_url=BASE, auth=(env["AUTH_USER"], env["AUTH_PASS"]),
                        verify=str(CERT), timeout=180, trust_env=False)


def req(c, method, path, **kw):
    r = c.request(method, "/api" + path, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
    return r.json() if r.status_code != 204 else None


def hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def fetch(c, pid, driver):
    proj = req(c, "GET", f"/projects/{pid}")
    sol = req(c, "GET", f"/solutions/{proj['current_solution']}")
    matches = [d for d in sol["drivers"] if driver in (d.get("name") or "")]
    if len(matches) != 1:
        raise RuntimeError(f"driver '{driver}' matched {len(matches)}: {[d['name'] for d in sol['drivers']]}")
    return proj, sol, matches[0]


def stops_of(d):
    return [s for s in d["steps"] if s["visit_id"] is not None]


def osrm_query(script_body):
    r = subprocess.run(["ssh", "-i", SSH_KEY, SSH_TARGET, f"docker exec -i {APP_CONTAINER} python -"],
                       input=script_body, capture_output=True, text=True, check=True, timeout=120)
    return json.loads(r.stdout)


def fetch_table(points):
    table = osrm_query(
        "import json\n"
        "from app.services.road_matrix import table_matrix\n"
        f"distances,durations=table_matrix({[(lat, lng) for lng, lat in points]!r})\n"
        "print(json.dumps({'code':'Ok','distances':distances,'durations':durations}))\n")
    if any(value is None for field in ("durations", "distances") for row in table[field] for value in row):
        raise RuntimeError("OSRM returned missing road legs; review the stop coordinates before suggesting an order")
    return table


def fetch_route_maxlat(points):
    coords = ";".join(f"{lng},{lat}" for lng, lat in points)
    return osrm_query(
        "import json,urllib.request\n"
        f"r=json.load(urllib.request.urlopen('http://osrm:5000/route/v1/driving/{coords}?overview=full&geometries=geojson&continue_straight=false',timeout=60))\n"
        "g=r['routes'][0]['geometry']['coordinates']\n"
        "print(json.dumps({'code':r['code'],'max_lat':max(p[1] for p in g),'distance':r['routes'][0]['distance']}))\n")


def haversine(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[1], a[0], b[1], b[0]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def same_address_groups(visits):
    ids = [v["id"] for v in visits]
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(visits)):
        for j in range(i + 1, len(visits)):
            if haversine((visits[i]["lng"], visits[i]["lat"]), (visits[j]["lng"], visits[j]["lat"])) < 100:
                parent[find(ids[i])] = find(ids[j])
    groups = {}
    for i in ids:
        groups.setdefault(find(i), []).append(i)
    return [g for g in groups.values() if len(g) > 1]


def simulate(order, visits, idx, tab, shift_start, shift_end, groups, strict_groups=True, *, end_index=0):
    assert sorted(order) == sorted(visits.keys()), "candidate must keep the same visit set"
    if strict_groups:
        for g in groups:
            pos = sorted(order.index(v) for v in g)
            assert pos == list(range(pos[0], pos[0] + len(g))), f"same-address group split: {g}"
    legs = [0] + [idx[v] for v in order] + [end_index]
    dist = sum(tab["distances"][legs[i]][legs[i + 1]] for i in range(len(legs) - 1))
    t, rows, late_total, wait_total = shift_start, [], 0, 0
    for k, vid in enumerate(order):
        i, j = legs[k], legs[k + 1]
        arrival = t + math.ceil(tab["durations"][i][j] / 60)
        v = visits[vid]
        start = max(arrival, v["tw_start"])
        late = max(0, arrival - v["tw_end"])
        late_total += late
        wait_total += start - arrival
        rows.append({"pos": k + 1, "visit_id": vid, "order": v["name"], "arrival": arrival,
                     "tw": [v["tw_start"], v["tw_end"]], "late": late, "wait": start - arrival,
                     "leg_km": round(tab["distances"][i][j] / 1000, 3)})
        t = start + v["duration_min"]
    ret = t + math.ceil(tab["durations"][legs[-2]][end_index] / 60)
    return {"distance_km": round(dist / 1000, 3), "late_total": late_total, "wait_total": wait_total,
            "return_min": ret, "overtime": max(0, ret - shift_end),
            "late_stops": [(r["order"], r["late"]) for r in rows if r["late"]], "rows": rows}


def resolve_order(tokens, visits):
    by_name = {v["name"]: vid for vid, v in visits.items()}
    order = []
    for t in tokens:
        t = t.strip()
        if t.isdigit() and int(t) in visits:
            order.append(int(t))
        elif t in by_name:
            order.append(by_name[t])
        else:
            raise RuntimeError(f"unknown stop token: {t}")
    return order


def suggest_orders(current, visits, idx, tab, groups, departure):
    """Generate a small, deterministic set of complete orders from one road matrix."""
    grouped = {vid: tuple(group) for group in groups for vid in group}
    blocks = list(dict.fromkeys(grouped.get(vid, (vid,)) for vid in current))
    yield [vid for block in blocks for vid in block]
    yield [vid for block in reversed(blocks) for vid in reversed(block)]
    for earliest_deadline in (False, True):
        pending = blocks.copy()
        order = []
        position, minute = 0, departure
        while pending:
            def rank(block):
                first = block[0]
                arrival = minute + math.ceil(tab["durations"][position][idx[first]] / 60)
                deadline = min(visits[vid]["tw_end"] for vid in block)
                distance = tab["distances"][position][idx[first]]
                return (max(0, arrival-deadline), deadline, distance) if earliest_deadline else (
                    max(0, arrival-deadline), distance, deadline)

            chosen = min(pending, key=rank)
            pending.remove(chosen)
            for vid in chosen:
                minute += math.ceil(tab["durations"][position][idx[vid]] / 60)
                minute = max(minute, visits[vid]["tw_start"]) + visits[vid]["duration_min"]
                position = idx[vid]
                order.append(vid)
        yield order


def cmd_read(args):
    t0 = time.monotonic()
    c = client()
    proj, sol, d = fetch(c, args.pid, args.driver)
    stops = stops_of(d)
    print(f"driver={d['name']} id={d['id']} stops={len(stops)} load={d['total_load']}/{d['capacity']} "
          f"shift={hhmm(d['shift_start'])}-{hhmm(d['shift_end'])}")
    print(f"project={proj['id']} '{proj['name']}' version={proj['version']} solution={sol['id']} "
          f"start={d.get('route_start')} end={d.get('route_end')}")
    print(f"metrics: distance_source={sol['metrics']['distance_source']} fallback_cells={sol['metrics']['fallback_cells']} "
          f"degraded={sol['metrics']['degraded']}")
    for s in stops:
        v = s["visit"]
        print(f"  {s['stop_number']:2d} {v['name']} arr {hhmm(s['arrival_min'])} "
              f"tw {hhmm(v['tw_start'])}-{hhmm(v['tw_end'])} load {s['load']} "
              f"({v['lat']:.4f},{v['lng']:.4f}) {v['address'].split(',')[0]}")
    print(f"elapsed={time.monotonic() - t0:.1f}s")


def cmd_eval(args):
    t0 = time.monotonic()
    c = client()
    proj, sol, d = fetch(c, args.pid, args.driver)
    stops = stops_of(d)
    visits = {s["visit_id"]: s["visit"] for s in stops}
    current = [s["visit_id"] for s in stops]
    print(f"live: version={proj['version']} solution={sol['id']} stops={len(stops)}")
    if not stops:
        print("no assigned stops — assign orders in the Plan first; eval needs depot + >=1 stop for OSRM /table")
        return
    if args.expect_version and proj["version"] != args.expect_version:
        print(f"WARNING: version drift: expected {args.expect_version}, live {proj['version']} — review dispatcher edits")
    groups = same_address_groups(list(visits.values()))
    print("same-address groups(<100m):", [[visits[v]["name"] for v in g] for g in groups])
    start, end = d.get('route_start'), d.get('route_end')
    if not start or not end or d.get('route_location_stale'):
        raise SystemExit('司机起终点缺失或过期，请补齐坐标并重新计算方案。')
    points = [tuple(reversed(start)), *((visits[v]["lng"], visits[v]["lat"]) for v in current)]
    end_index = 0
    if end != start:
        end_index = len(points)
        points.append(tuple(reversed(end)))
    idx = {v: i + 1 for i, v in enumerate(current)}
    t1 = time.monotonic()
    tab = fetch_table(points)
    assert tab["code"] == "Ok"
    print(f"osrm /table: {time.monotonic() - t1:.1f}s")
    structural = {}
    for vid, v in visits.items():
        earliest = d["shift_start"] + math.ceil(tab["durations"][0][idx[vid]] / 60)
        if earliest > v["tw_end"]:
            structural[vid] = earliest - v["tw_end"]
    if structural:
        print("structural late (earliest arrival > tw_end, keep in route):",
              {visits[v]["name"]: e for v, e in structural.items()})
    cands = {"current": current}
    for k, raw in enumerate(args.candidate or []):
        cands[f"cand{k + 1}"] = resolve_order(raw.split(","), visits)
    if args.suggest:
        seen = {tuple(order) for order in cands.values()}
        for k, order in enumerate(suggest_orders(current, visits, idx, tab, groups, d["shift_start"]), 1):
            if tuple(order) not in seen:
                cands[f"auto{k}"] = order
                seen.add(tuple(order))
    results = {}
    step_sum = round(sum(s["distance_m"] for s in d["steps"]) / 1000, 3)
    for name, order in cands.items():
        r = simulate(order, visits, idx, tab, d["shift_start"], d["shift_end"], groups,
                     strict_groups=(name != "current"), end_index=end_index)
        results[name] = r
        if name == "current":
            assert abs(r["distance_km"] - step_sum) < 0.002, f"simulator vs readback mismatch: {r['distance_km']} vs {step_sum}"
            print(f"cross-check OK: current simulation == readback legs ({step_sum} km)")
            for g in groups:
                pos = sorted(order.index(v) for v in g)
                if pos != list(range(pos[0], pos[0] + len(g))):
                    print(f"current splits same-address group: {[visits[v]['name'] for v in g]} at positions {[p + 1 for p in pos]}")
        late_desc = [f"{row['order']}:{row['late']}" + ("[struct]" if row["visit_id"] in structural else "")
                     for row in r["rows"] if row["late"]]
        print(f"{name:8s} dist={r['distance_km']:8.3f} late={r['late_total']:3d} wait={r['wait_total']:3d} "
              f"return={hhmm(r['return_min'])} overtime={r['overtime']} late_stops={late_desc}")
        if name.startswith("auto"):
            print(f"{name}_ORDER=" + ",".join(map(str, order)))
    def hard_late(r):
        return sum(row["late"] for row in r["rows"] if row["late"] and row["visit_id"] not in structural)
    feasible = [n for n in results if n != "current" and results[n]["overtime"] == 0 and hard_late(results[n]) == 0]
    if feasible:
        best = min(feasible, key=lambda n: results[n]["distance_km"])
        order = cands[best]
        pts = [points[0]] + [points[idx[v]] for v in order] + [points[end_index]]
        t2 = time.monotonic()
        route = fetch_route_maxlat(pts)
        stop_maxlat = max(p[1] for p in points)
        crossing = route["max_lat"] > stop_maxlat + 0.005
        print(f"BEST={best} dist={results[best]['distance_km']} km; bridge-check: geometry max_lat={route['max_lat']:.6f} "
              f"stops max_lat={stop_maxlat:.6f} -> {'POSSIBLE CROSSING, review' if crossing else 'no crossing beyond stop envelope'} "
              f"({time.monotonic() - t2:.1f}s)")
        for r in results[best]["rows"]:
            print(f"  {r['pos']:2d} {r['order']} arr {hhmm(r['arrival'])} tw {hhmm(r['tw'][0])}-{hhmm(r['tw'][1])} "
                  f"wait {r['wait']} late {r['late']} leg {r['leg_km']}")
        print("BEST_ORDER=" + ",".join(visits[v]["name"] for v in order))
    else:
        print("NO feasible candidate: all have late/overtime — list conflicts for dispatcher")
    print(f"elapsed={time.monotonic() - t0:.1f}s")


def cmd_write(args):
    c = client()
    proj, sol, d = fetch(c, args.pid, args.driver)
    if proj["version"] != args.version:
        print(f"STOP: version drift expected {args.version}, live {proj['version']} — re-read and review before writing")
        sys.exit(2)
    stops = stops_of(d)
    on_driver = {s["visit_id"]: s["visit"] for s in stops}
    pool = {u["visit_id"]: u["visit"] for u in sol["unserved"]}
    visits = {**pool, **on_driver}
    order = resolve_order(args.order.split(","), visits)
    assert len(set(order)) == len(order), "duplicate stop in order"
    assert set(on_driver) <= set(order), "write is additive: existing stops cannot be dropped here"
    other_before = {x["id"]: [s["visit_id"] for s in stops_of(x)] for x in sol["drivers"] if x["id"] != d["id"]}
    for x in sol["drivers"]:
        if x["id"] != d["id"]:
            clash = set(order) & set(other_before[x["id"]])
            assert not clash, f"stops already on driver {x['name']}: {sorted(clash)}"
    unserved_before = sorted(u["visit_id"] for u in sol["unserved"])
    moves = [{"visit_id": v, "driver_id": d["id"], "position": k + 1} for k, v in enumerate(order)]
    r = c.request("PATCH", f"/api/solutions/{sol['id']}/steps", json={"moves": moves},
                  headers={"If-Match": str(args.version)})
    if r.status_code == 409:
        print("STOP: 409 conflict — re-read and review dispatcher edits before continuing")
        print(r.text[:300])
        sys.exit(3)
    r.raise_for_status()
    new_sid = r.json().get("solution_id") or r.json().get("id")
    after = req(c, "GET", f"/solutions/{new_sid}")
    at = [x for x in after["drivers"] if x["id"] == d["id"]][0]
    assert [s["visit_id"] for s in stops_of(at)] == order, "readback order mismatch"
    for x in after["drivers"]:
        if x["id"] != d["id"]:
            assert [s["visit_id"] for s in stops_of(x)] == other_before[x["id"]], f"driver {x['id']} changed"
    assert sorted(u["visit_id"] for u in after["unserved"]) == sorted(set(unserved_before) - set(order)), \
        "unserved must only lose this driver's assigned stops"
    print(f"write OK: solution={new_sid} version={after['project_version']}; order/other-drivers/unserved-delta verified")
    print("metrics:", json.dumps(after["metrics"], ensure_ascii=False))
    for s in stops_of(at):
        v = s["visit"]
        print(f"  {s['stop_number']:2d} {v['name']} arr {hhmm(s['arrival_min'])} late {max(0, s['arrival_min'] - v['tw_end'])}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("read", cmd_read), ("eval", cmd_eval), ("write", cmd_write)):
        sp = sub.add_parser(name)
        sp.add_argument("--pid", type=int, required=True)
        sp.add_argument("--driver", required=True)
        if name == "eval":
            sp.add_argument("--suggest", action="store_true", help="generate and evaluate candidate orders without writing")
            sp.add_argument("--candidate", action="append")
            sp.add_argument("--expect-version", type=int)
        if name == "write":
            sp.add_argument("--order", required=True)
            sp.add_argument("--version", type=int, required=True)
        sp.set_defaults(fn=fn)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
