"""Fixed-input single-route candidate union and deterministic safety ranking."""

import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from itertools import groupby, islice

from app.services.scheduler import lay_out_route


RED = 15
YELLOW = 30
MIN_GAIN = 5
WAIT_SKIP = 12
REINSERT_WAIT = 5
DIRECTION_GAIN_METRES = 1_000
STAGES = ("OVERTIME", "AVOIDABLE_LATE", "NEW_RED", "RED_COUNT", "YELLOW_DEFICIT",
          "CORRIDOR_REENTRY", "WORK_TIME", "TOTAL_REENTRY_TIEBREAK", "DISTANCE", "STABLE_TIEBREAK")


def street_key(visit):
    first = unicodedata.normalize("NFKD", (visit.get("address") or "").split(",", 1)[0]).casefold()
    first = "".join(char for char in first if not unicodedata.combining(char))
    match = re.match(r"^\s*\d+\w*\s+(.+)$", first)
    if not match:
        return ""
    name = re.split(r"\s+(?:suite|local|bureau|unit)\b|\s*#", match[1])[0]
    name = re.sub(r"^(?:rue|r\.|avenue|av\.?|boul(?:evard|\.)?|blvd\.?|bd\.?)\s+", "", name)
    name = re.sub(r"\b(?:ouest|west|est|east)\b", lambda m: "o" if m[0] in ("ouest", "west") else "e", name)
    return re.sub(r"[^a-z0-9]", "", name)


def runs(order, groups):
    return [key for key, _ in groupby(groups[vid] for vid in order) if key is not None]


class FixedRoute:
    def __init__(self, driver, visits, indices, matrix, departure, baseline, *, topology=None, hard_groups=()):
        self.driver = driver
        self.visits = visits
        self.indices = indices
        self.matrix = matrix
        self.departure = departure
        self.base_order = tuple(baseline)
        self.ids = tuple(sorted(baseline))
        self.depot = indices["depot", driver["id"]]
        self.end = matrix.get("ends", {}).get(driver["id"], self.depot)
        self.travel = matrix.get("vehicle_travel", {}).get(driver["id"], matrix["travel"])
        self.metres = matrix["metres"]
        self.topology = topology
        self.hard_groups = hard_groups
        self.probes = 0
        self.layout_calls = 0
        self.streets = self._group(1250, street=True)
        self.zones = self._group(900, street=False)
        self.direct = {
            vid: self._late(vid, self.schedule((vid,))["steps"][1]["start_min"])
            for vid in self.ids
        }

    def schedule(self, order, timing=False):
        self.layout_calls += 1
        return lay_out_route(self.driver, order, self.visits, self.indices, self.matrix,
                             self.departure, collect_timing=timing)

    def _group(self, distance, *, street, max_minutes=4):
        groups = []
        for vid in self.ids:
            key = (self.topology.way_key(self.visits[vid]) if street and self.topology else
                   street_key(self.visits[vid]) if street else None)
            if street and not key:
                continue
            index = self.indices[vid]
            compatible = []
            for seq, (other_key, group) in enumerate(groups):
                if key != other_key:
                    continue
                members = [self.indices[other] for other in group]
                farthest = max(max(self.metres[index][j], self.metres[j][index]) for j in members)
                if farthest > distance:
                    continue
                if not street and any(max(self.travel[index][j], self.travel[j][index]) > max_minutes for j in members):
                    continue
                if self.topology and any(self.topology.separated(self.visits[vid], self.visits[other]) for other in group):
                    continue
                compatible.append((farthest, seq))
            if compatible:
                groups[min(compatible)[1]][1].append(vid)
            else:
                groups.append((key, [vid]))
        assignment = {vid: None for vid in self.ids}
        for seq, (_, group) in enumerate(groups):
            assignment.update(dict.fromkeys(group, seq))
        return assignment

    def structural_zone_orders(self, *orders):
        zones = self._group(2600, street=False, max_minutes=9)
        return [list(dict.fromkeys(runs(order, zones))) for order in orders]

    def _late(self, vid, start):
        close = self.visits[vid]["tw_end"]
        return max(0, start - close) if close is not None else 0

    def steps(self, order):
        return {s["visit_id"]: s for s in self.schedule(order)["steps"][1:-1]}

    def windows(self, steps):
        slack, avoidable = {}, {}
        for vid, step in steps.items():
            close = self.visits[vid]["tw_end"]
            if close is not None:
                slack[vid] = close - step["start_min"]
                excess = max(0, -slack[vid] - self.direct[vid])
                if excess:
                    avoidable[vid] = excess
        return slack, avoidable

    def measure(self, order, baseline_slack, *, detailed=True):
        layout = self.schedule(order, timing=detailed)
        steps = {s["visit_id"]: s for s in layout["steps"][1:-1]}
        slack, avoidable = self.windows(steps)
        red = {vid: value for vid, value in slack.items() if 0 <= value < RED}
        unavoidable = [
            {"visit_id": vid, "name": self.visits[vid].get("name", str(vid)), "minutes": min(-value, self.direct[vid])}
            for vid, value in slack.items() if value < 0 and self.direct[vid]
        ]
        new_red = [
            {"visit_id": vid, "before": baseline_slack[vid], "after": value, "drop": baseline_slack[vid] - value}
            for vid, value in red.items() if baseline_slack.get(vid, -1) >= RED
        ] if baseline_slack else []
        streets, zones = runs(order, self.streets), runs(order, self.zones)
        # Leaving a zone to serve open stops while the next stop in that zone is
        # still closed is different from driving past a stop already ready for delivery.
        last_in_zone, deferred_reentries = {}, 0
        for zone, segment in groupby(order, key=self.zones.get):
            ids = list(segment)
            if zone in last_in_zone:
                previous = last_in_zone[zone]
                opening = self.visits[ids[0]]["tw_start"]
                leg = self.travel[self.indices[previous]][self.indices[ids[0]]]
                if opening is not None and opening-steps[previous]["finish_min"]-leg > WAIT_SKIP:
                    deferred_reentries += 1
            last_in_zone[zone] = ids[-1]
        capacity = self.driver.get("capacity") or 0
        positions = {vid: i for i, vid in enumerate(order)}
        violations = [members for members in self.hard_groups
                      if max(positions[vid] for vid in members)-min(positions[vid] for vid in members)+1 != len(members)]
        return dict(
            order=list(order), distance_km=layout["distance_m"] / 1000, duration_min=layout["returned_min"]-self.departure,
            returned_min=layout["returned_min"], load=layout["load"], capacity_ok=not capacity or layout["load"] <= capacity,
            late_min=layout["late_min"], late_count=layout["late_count"], overtime_min=layout["overtime_min"],
            timing=layout.get("timing"), slack=slack, avoidable=avoidable, avoidable_late_min=sum(avoidable.values()),
            group_violations=violations,
            avoidable_late_count=len(avoidable), new_red=new_red, new_red_count=len(new_red), red_count=len(red),
            yellow_deficit=sum(max(0, YELLOW-value) for value in slack.values() if value >= 0),
            minimum_close_slack=min(slack.values(), default=None),
            unavoidable=unavoidable, unavoidable_late_min=sum(stop["minutes"] for stop in unavoidable),
            street_reentries=len(streets)-len(set(streets)), zone_reentries=len(zones)-len(set(zones)),
            street_runs=dict(Counter(streets)), precise_streets=self.topology is not None,
            deferred_zone_reentries=deferred_reentries,
            zone_path=list(dict.fromkeys(zones)),
        )

    def anchors(self):
        candidates = list(self.ids)
        from_depot = lambda vid: self.travel[self.depot][self.indices[vid]]
        close = lambda vid: self.visits[vid]["tw_end"] if self.visits[vid]["tw_end"] is not None else math.inf
        far = max(candidates, key=lambda vid: (from_depot(vid), -vid))
        early = min(candidates, key=lambda vid: (close(vid)-self.direct[vid], from_depot(vid), vid))

        def upstream(vid):
            index = self.indices[vid]
            key = self.streets[vid]
            skew = sum(max(0, self.travel[self.indices[w]][index]-self.travel[index][self.indices[w]])
                       for w in candidates if key is not None and self.streets[w] == key)
            return skew, -from_depot(vid), -vid

        return {"original_entry": self.base_order[0], "far_inbound": far, "early_close": early,
                "upstream_corridor": max(candidates, key=upstream)}

    def skeletons(self):
        for kind, anchor in self.anchors().items():
            for by_window in (True, False):
                groups = defaultdict(set)
                for vid in self.ids:
                    groups[self.zones[vid]].add(vid)
                route = []
                minute, current = self.departure, self.depot
                zoned = groups[self.zones[anchor]]
                pending = set(self.ids)
                step = anchor
                while pending:
                    idx = self.indices[step]
                    visit = self.visits[step]
                    minute += self.travel[current][idx]
                    minute = max(minute, visit["tw_start"]) if visit["tw_start"] is not None else minute
                    minute += visit["duration_min"]
                    current = idx
                    route.append(step)
                    pending.remove(step)
                    zoned.remove(step)
                    if not pending:
                        break

                    def next_key(vid):
                        visit = self.visits[vid]
                        leg = self.travel[current][self.indices[vid]]
                        eta = minute + leg
                        start = max(eta, visit["tw_start"]) if visit["tw_start"] is not None else eta
                        late = max(0, self._late(vid, start)-self.direct[vid])
                        return (late if by_window else 0, start-minute if by_window else leg, leg, vid)

                    step = min(zoned or pending, key=next_key)
                    zoned = groups[self.zones[step]]
                yield kind, route

    def opening_wait(self, vid, step):
        opening = self.visits[vid]["tw_start"]
        return max(0, opening-step["arrival_min"]) if opening is not None else 0

    def reinsert(self, order, baseline_slack, probe_cap):
        active, deferred = [order[0]], []
        for vid in order[1:]:
            step = self.steps((*active, vid))[vid]
            if self.opening_wait(vid, step) > WAIT_SKIP:
                deferred.append((vid, active[-1]))
            else:
                active.append(vid)
        rejects = Counter()
        visited = 0
        for vid, anchor in sorted(deferred, key=lambda item: (
            self.visits[item[0]]["tw_end"] if self.visits[item[0]]["tw_end"] is not None else math.inf, item[0]
        )):
            previous = self.steps(active)
            slack_old, late_old = self.windows(previous)
            choices = []
            for position in range(active.index(anchor)+1, len(active)+1):
                if visited >= probe_cap:
                    rejects["PROBE_BUDGET"] += 1
                    break
                visited += 1
                candidate = self.steps((*active[:position], vid, *active[position:]))
                slack, late = self.windows(candidate)
                wait = self.opening_wait(vid, candidate[vid])
                if wait > REINSERT_WAIT:
                    rejects["WAIT_AT_REINSERTION"] += 1
                elif any(value > late_old.get(other, 0) for other, value in late.items()):
                    rejects["ADDS_AVOIDABLE_LATENESS"] += 1
                elif any(0 <= m < RED and max(slack_old.get(other, -1), baseline_slack.get(other, -1)) >= RED
                         for other, m in slack.items()):
                    rejects["ADDS_RED_STOP"] += 1
                else:
                    index = self.indices[vid]
                    left = self.indices[active[position-1]]
                    right = self.indices[active[position]] if position < len(active) else self.end
                    extra = self.travel[left][index]+self.travel[index][right]-self.travel[left][right]
                    choices.append((extra, wait, position))
            active.insert(min(choices)[2] if choices else len(active), vid)
            if not choices:
                rejects["TAIL_FALLBACK_REQUIRES_FINAL_CHECK"] += 1
        self.probes += visited
        return active, rejects


def block_moves(order):
    size = len(order)
    for span in (2, 3, 1):
        for offset in (3, -1, 1, -2, 2, -3):
            for start in range(size-span+1):
                destination = start+offset
                if 0 <= destination <= size-span:
                    remainder = order[:start]+order[start+span:]
                    yield remainder[:destination]+order[start:start+span]+remainder[destination:]


def rank(row):
    continuity = (row["street_reentries"], row["zone_reentries"]-row["deferred_zone_reentries"])
    if "direction_gain_m" in row:
        continuity += (-row["direction_gain_m"],)
    return (row["overtime_min"], (row["avoidable_late_count"], row["avoidable_late_min"]), len(row["new_red"]),
            row["red_count"], row["yellow_deficit"], continuity,
            row["duration_min"], row["zone_reentries"], row["distance_km"], tuple(row["order"]))


def disqualifier(row, base):
    if not row["capacity_ok"]:
        return "CAPACITY"
    if row["overtime_min"] > base["overtime_min"]:
        return "ADDS_OVERTIME"
    if rank(row)[1] > rank(base)[1]:
        return "ADDS_AVOIDABLE_LATENESS"
    if row["new_red"]:
        return "ADDS_RED_STOP"
    if any(group not in base["group_violations"] for group in row["group_violations"]):
        return "BREAKS_ADDRESS_GROUP"
    if base["duration_min"]-row["duration_min"] < MIN_GAIN:
        splits = any(count > 1 and count > base["street_runs"].get(key, 0)
                     for key, count in row["street_runs"].items())
        if (row["precise_streets"] and splits) or (
            row["street_reentries"] > base["street_reentries"] and rank(row)[:5] >= rank(base)[:5]
        ):
            return "BREAKS_CORRIDOR"
    if row["order"] == base["order"]:
        return None
    safer = rank(row)[:4] < rank(base)[:4] or base["yellow_deficit"]-row["yellow_deficit"] >= 10
    coherent = rank(row)[5] < rank(base)[5] or len(row["group_violations"]) < len(base["group_violations"])
    if not safer and not coherent and base["duration_min"]-row["duration_min"] < MIN_GAIN:
        return "KEEP_ORIGINAL_NEGLIGIBLE_GAIN"
    return None


def direction_backtrack(order, progress):
    peak = backtrack = 0
    for vid in order:
        peak = max(peak, progress[vid])
        backtrack = max(backtrack, peak-progress[vid])
    return round(backtrack)


def optimize(route, *, archives=(), local_orders=(), generate=True, max_candidates=128, latest=None,
             direction_progress=None):
    began = time.perf_counter()
    layout_start, probe_start = route.layout_calls, route.probes
    origin = route.measure(route.base_order, {}, detailed=False)
    union = {}
    diagnostics = defaultdict(Counter)
    stop = {}
    probe_rejects = Counter()
    expected = set(route.ids)

    def add(label, order):
        order = tuple(order)
        counts = diagnostics[label]
        counts["produced"] += 1
        if len(order) != len(expected) or set(order) != expected:
            counts["INVALID_MEMBERSHIP"] += 1
        elif order in union:
            union[order].add(label)
            counts["DUPLICATE"] += 1
        else:
            union[order] = {label}
            counts["unique"] += 1

    def collect(label, orders, cap):
        iterator = iter(orders)
        for order in islice(iterator, max(0, cap)):
            add(label, order)
        stop[label] = "COUNT_LIMIT" if next(iterator, None) is not None else "EXHAUSTED"

    add("baseline", route.base_order)
    for label, order in archives:
        add(label, order)
    stop["archives"] = "EXHAUSTED"
    if generate:
        seeds = [route.base_order]
        for label, order in route.skeletons():
            add(label, order)
            seeds.append(tuple(order))
            updated, rejected = route.reinsert(order, origin["slack"], 96)
            probe_rejects.update(rejected)
            add("wait_reinsert", updated)
        stop["skeletons"] = "EXHAUSTED"
        updated, rejected = route.reinsert(route.base_order, origin["slack"], 96)
        probe_rejects.update(rejected)
        add("wait_reinsert", updated)
        stop["wait_reinsert"] = "PROBE_LIMIT_REACHED" if probe_rejects["PROBE_BUDGET"] else "EXHAUSTED"
        # First probe small changes around archived risks. These orders go through
        # the same final evaluator as all other generators.
        targeted = tuple(union)
        for order in targeted:
            if len(union) >= max_candidates-40:
                break
            steps = route.steps(order)
            slack, _ = route.windows(steps)
            red_at = [i for i, vid in enumerate(order) if 0 <= slack.get(vid, -1) < RED
                      and origin["slack"].get(vid, -1) >= RED]
            wait_at = [i for i, vid in enumerate(order) if route.opening_wait(vid, steps[vid]) >= REINSERT_WAIT]
            for position in red_at[:3]:
                for span in (2, 3):
                    start = max(0, min(position, len(order)-span))
                    if start:
                        add("risk_block_move", order[:start-1]+order[start:start+span]+order[start-1:start]+order[start+span:])
            for position in wait_at[:3]:
                if position+1 < len(order):
                    add("wait_reinsert", order[:position]+(order[position+1],order[position])+order[position+2:])
                # Open stops further down the route can fill an otherwise idle block.
                for span in (2, 3):
                    tail = order[position+1:position+1+span]
                    if len(tail) == span:
                        add("wait_reinsert", order[:position]+tail+(order[position],)+order[position+1+span:])
                    start = max(0, position-span//2)
                    middle, end = start+span, start+2*span
                    if end <= len(order):
                        add("wait_reinsert", order[:start]+order[middle:end]+order[start:middle]+order[end:])
        stop["targeted_moves"] = "COUNT_LIMIT" if len(union) >= max_candidates-40 else "EXHAUSTED"
        newest = next(reversed(union))
        # Alternate seeds within the budget, so early offsets on one skeleton cannot consume the queue.
        families = [iter(block_moves(seed)) for seed in dict.fromkeys((*seeds, newest))]
        def moves():
            while families:
                for family in families[:]:
                    order = next(family, None)
                    if order is None:
                        families.remove(family)
                    else:
                        yield order
        collect("block_move", moves(), min(72, max_candidates-len(union)-24))
        collect("local", local_orders, max_candidates-len(union))

    rows = []
    for index, (order, labels) in enumerate(union.items()):
        row = origin if index == 0 else route.measure(order, origin["slack"], detailed=False)
        row.update(candidate_id="current" if index == 0 else f"c{index+1}", sources=sorted(labels))
        if direction_progress:
            # This signal compares sweeps with the same entry. An alternate entry
            # remains eligible under the existing safety and efficiency criteria.
            same_entry = order[0] == route.base_order[0]
            backtrack = direction_backtrack(order, direction_progress) if same_entry else None
            row["direction_backtrack_m"] = backtrack
            gain = origin["direction_backtrack_m"]-backtrack if same_entry else 0
            added_road_metres = (row["distance_km"]-origin["distance_km"])*1_000
            # Projected progress can help resolve near ties, but it cannot
            # justify a road detour larger than the backtrack it removes.
            affordable = (row["duration_min"]-origin["duration_min"] <= MIN_GAIN
                          and added_road_metres <= gain)
            no_extra_risk = rank(row)[:5] <= rank(origin)[:5]
            row["direction_gain_m"] = gain if gain >= DIRECTION_GAIN_METRES and affordable and no_extra_risk else 0
        rows.append(row)
    reasons = {
        row["candidate_id"]: ("RETURN_BOUND" if latest is not None and row["returned_min"] > latest
                              else disqualifier(row, origin))
        for row in rows[1:]
    }
    winner = min([origin, *(row for row in rows[1:] if not reasons[row["candidate_id"]])], key=rank)
    for row in (origin,) if winner is origin else (origin, winner):
        row["timing"] = route.schedule(row["order"], timing=True)["timing"]
    log = []
    for row in rows:
        code = reasons.get(row["candidate_id"])
        if not code:
            code = "SELECTED" if row is winner else next(
                (f"RANK_{label}" for label, a, b in zip(STAGES, rank(row), rank(winner)) if a != b), "RANK_STABLE_TIEBREAK"
            )
            if code == "RANK_CORRIDOR_REENTRY" and rank(row)[5][:2] == rank(winner)[5][:2]:
                code = "RANK_DELIVERY_DIRECTION"
        log.append(dict(candidate_id=row["candidate_id"], sources=row["sources"], code=code,
                        new_red=row["new_red"], rank=list(rank(row)[:-1])))
    return dict(baseline=origin, selected=winner, rows=rows, decision="KEEP_ORIGINAL" if winner is origin else "RECOMMEND_CANDIDATE",
                solve_ms=max(0.001, round((time.perf_counter()-began)*1000, 3)),
                diagnostics=dict(generators={key: dict(value) for key, value in diagnostics.items()},
                                 stops=stop, candidate_count=len(rows), generation_budget=max_candidates,
                                 evaluation_count=route.layout_calls-layout_start,
                                 direct_floor_evaluations=len(route.direct),
                                 insertion_probes=route.probes-probe_start,
                                 insertion_rejections=dict(probe_rejects), verdicts=log))
