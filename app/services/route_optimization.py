"""Deterministic local VRPTW insertion and fixed-membership TSP search."""
from itertools import islice
from math import cos, hypot, radians

from app import engine_versions
from app.schemas import SolveWeights
from app.services.matrix import build_matrix, coordinate_ok
from app.services.driver_locations import require_driver_locations
from app.services.route_pipeline import FixedRoute, optimize
from app.services.scheduler import lay_out_route, shift_end


def delivery_progress(visits, order):
    """Project stops along an evident one-way sweep from the original first stop."""
    if len(order) < 3 or any(not coordinate_ok(visits[vid].get("lat"), visits[vid].get("lng"))
                             for vid in order):
        return {}
    start = visits[order[0]]
    metres_per_degree = 111_195
    longitude_scale = metres_per_degree*cos(radians(start["lat"]))
    points = {
        vid: ((visits[vid]["lng"]-start["lng"])*longitude_scale,
              (visits[vid]["lat"]-start["lat"])*metres_per_degree)
        for vid in order
    }
    x, y = max(points.values(), key=lambda point: hypot(*point))
    length = hypot(x, y)
    # A point cloud spread across multiple directions has no reliable sweep axis.
    if length < 2_000 or any(abs(px*y-py*x) > length*length/3 for px, py in points.values()):
        return {}
    progress = {vid: (px*x+py*y)/length for vid, (px, py) in points.items()}
    return progress if min(progress.values()) >= -250 else {}


def reversals(order):
    for left in range(len(order)-1):
        for right in range(left+2, len(order)+1):
            yield order[:left] + order[left:right][::-1] + order[right:]


def relocations(order):
    for width in range(1, min(3, len(order)-1)+1):
        for begin in range(len(order)-width+1):
            block = order[begin:begin+width]
            remaining = order[:begin] + order[begin+width:]
            for gap in range(len(remaining)+1):
                if gap != begin:
                    yield remaining[:gap] + block + remaining[gap:]


def baseline_relocations(order):
    # Visit every part of the route and all block widths before searching
    # longer moves, so the budget does not favor the first few stops.
    size = len(order)
    for distance in range(1, size):
        for width in range(1, min(3, size-1)+1):
            for begin in range(size-width+1):
                end = begin+width
                if begin >= distance:
                    gap = begin-distance
                    yield order[:gap]+order[begin:end]+order[gap:begin]+order[end:]
                if end+distance <= size:
                    gap = end+distance
                    yield order[:begin]+order[end:gap]+order[begin:end]+order[gap:]


def entry_relocations(route, order):
    # Preserve nearby entry choices, then add ready stops close to the depot
    # and the ready stop with the earliest close.
    ready = [
        vid for vid in order
        if route.visits[vid]["tw_start"] is None
        or route.visits[vid]["tw_start"] <= route.departure+route.travel[route.depot][route.indices[vid]]
    ]
    nearby = sorted(ready, key=lambda vid: (route.travel[route.depot][route.indices[vid]], vid))[:2]
    early = sorted(
        (vid for vid in ready if route.visits[vid]["tw_end"] is not None),
        key=lambda vid: (route.visits[vid]["tw_end"], vid),
    )[:1]
    for first in dict.fromkeys((*order[1:3], *nearby, *early)):
        if first == order[0]:
            continue
        tail = tuple(vid for vid in order if vid != first)
        yield (first, *tail)
        for moved in islice(baseline_relocations(tail), 96):
            yield (first, *moved)


def corridor_pickups(route, order):
    steps = route.steps(order)
    for position, (anchor, following) in enumerate(zip(order, order[1:])):
        zone = route.zones[anchor]
        street = route.streets[anchor]
        if zone == route.zones[following] and street == route.streets[following]:
            continue
        a, b = route.indices[anchor], route.indices[following]
        direct = route.travel[a][b]
        nearby = []
        for later in range(position+2, len(order)):
            vid = order[later]
            k = route.indices[vid]
            drive = route.travel[a][k]
            extra = drive+route.travel[k][b]-direct
            same_group = route.zones[vid] == zone or (street is not None and route.streets[vid] == street)
            if drive > 4 or extra > (3 if same_group else 1) or route.metres[a][k] > 1_250:
                continue
            opening = route.visits[vid]["tw_start"]
            if opening is not None and steps[anchor]["finish_min"]+drive < opening:
                continue
            nearby.append((extra, drive, later))
        for _, _, later in sorted(nearby)[:2]:
            yield order[:position+1]+(order[later],)+order[position+1:later]+order[later+1:]


class LocalRoutes:
    def __init__(self, snapshot, departures, options, *, matrix=None):
        self.project = snapshot['project']
        self.visits = {v['id']: v for v in snapshot['visits']}
        self.drivers = {d['id']: d for d in snapshot['drivers']}
        self.departures = departures
        self.indices = {vid: i for i, vid in enumerate(self.visits)}
        self.indices.update({('depot', did): len(self.visits)+i for i, did in enumerate(self.drivers)})
        self.matrix = build_matrix(snapshot) if matrix is None else matrix
        self.weights = SolveWeights.model_validate(options.get('weights', {}))
        self.version = engine_versions.LOCAL_ENGINE_VERSION

    def score(self, did, sequence):
        driver = self.drivers[did]
        departure = self.departures.get(did, driver['shift_start'])
        result = lay_out_route(driver, sequence, self.visits, self.indices, self.matrix, departure,
                               collect_steps=False)
        cost = (result['distance_m'] / 1000 * self.weights.distance
                + result['late_min'] * self.weights.late
                + result['overtime_min'] * self.weights.overtime
                + (result['returned_min'] - departure) * self.weights.time)
        return cost, result['returned_min']

    def cost(self, did, sequence, latest=None):
        cost, returned = self.score(did, sequence)
        return cost if latest is None or returned <= latest else float('inf')

    def insertion(self, did, order, vid, latest=None):
        return min((self.cost(did, route, latest), i, route)
                   for i in range(len(order)+1) for route in (order[:i]+[vid]+order[i:],))

    def sort(self, did, order, latest=None):
        if order:
            require_driver_locations([self.drivers[did]], self.project)
        if len(order) < 2:
            return order
        if self.version == engine_versions.LEGACY_LOCAL_ENGINE_VERSION:
            return self.legacy_sort(did, order, latest)
        return self.ranked_search(did, order, latest)["selected"]["order"]

    def ranked_search(self, did, order, latest=None):
        driver = self.drivers[did]
        departure = self.departures.get(did, driver['shift_start'])
        original = tuple(order)
        route = FixedRoute(driver, self.visits, self.indices, self.matrix, departure, original)
        legacy = self.legacy_sort(did, original, latest)
        # Evaluate edits around the starting route even when the cost-based search
        # would discard them before looking at closing slack.
        candidates = [('cost_search', legacy)]
        for candidate in islice(baseline_relocations(original), 1_400):
            candidates.append(('baseline_relocation', candidate))
        candidates.extend(('reverse_tail', original[:split]+original[split:][::-1])
                          for split in range(1, len(original)-1))
        candidates.extend(('entry_relocation', candidate) for candidate in entry_relocations(route, original))
        for seed in dict.fromkeys((original, tuple(legacy))):
            candidates.extend(('corridor_pickup', candidate)
                              for candidate in islice(corridor_pickups(route, seed), 48))
        road_ready = self.matrix.get("source") == "osrm" and not self.matrix.get("fallback_cells")
        return optimize(route, archives=candidates, generate=False,
                        max_candidates=len(candidates)+1, latest=latest,
                        direction_progress=delivery_progress(self.visits, original) if road_ready else None)

    def legacy_sort(self, did, order, latest=None, *, evaluated=None):
        if len(order) < 2:
            return order
        original = tuple(order)
        # Score each full permutation at most once during this request.
        scores = {}

        def score(route):
            if route not in scores:
                scores[route] = self.cost(did, route, latest)
            return scores[route]

        seed = []
        for vid in sorted(order, key=self.priority):
            _, _, seed = self.insertion(did, seed, vid)
        window_seed = tuple(seed)
        legacy = min((original, window_seed), key=lambda route: (score(route), route))
        legacy_cost = score(legacy)
        # Include the previous algorithm's result even on routes that exhaust the new budget.
        for _ in range(2):
            cost, candidate = min(
                ((score(route), route) for route in reversals(legacy)),
                key=lambda result: result[0],
            )
            if cost >= legacy_cost:
                break
            legacy_cost, legacy = cost, candidate
        scores[legacy] = legacy_cost

        start = self.indices[('depot', did)]
        travel = self.matrix.get('vehicle_travel', {}).get(did, self.matrix['travel'])

        def nearest(first=()):
            sequence = list(first)
            remaining = set(original).difference(first)
            previous = self.indices[sequence[-1]] if sequence else start
            while remaining:
                vid = min(remaining, key=lambda vid: (travel[previous][self.indices[vid]], vid))
                sequence.append(vid)
                remaining.remove(vid)
                previous = self.indices[vid]
            return tuple(sequence)

        farthest = min(original, key=lambda vid: (-travel[start][self.indices[vid]], vid))
        seeds = dict.fromkeys((legacy, original, window_seed, nearest(), nearest((farthest,))))
        best = original if score(original) == score(legacy) else legacy
        # Bound candidate visits, including cache hits, to keep both order and latency predictable.
        # For large routes, select the top 3 promising seeds by initial score to avoid
        # wasting search budget on unpromising starting points.
        if len(order) > 35:
            ranked_seeds = sorted(seeds, key=score)[:3]
            budget = 3_600 // len(ranked_seeds)
            seeds = dict.fromkeys(ranked_seeds)
        else:
            budget = (4_400 if len(order) <= 30 else 5_000) // len(seeds)
        for seed in seeds:
            candidate = self._improve(seed, score, budget)
            if score(candidate) < score(best):
                best = candidate
        if evaluated is not None:
            evaluated.update(scores)
        return list(best)

    @staticmethod
    def _improve(seed, score, budget):
        best = seed
        while budget:
            before = best
            for neighborhood in (reversals, relocations):
                if not budget:
                    break
                best_cost = score(best)
                # Reserve part of each round for relocations on large routes.
                limit = (budget+1)//2 if neighborhood is reversals else budget
                for route in islice(neighborhood(best), limit):
                    budget -= 1
                    candidate_cost = score(route)
                    if candidate_cost < best_cost:
                        best, best_cost = route, candidate_cost
                        # Relocations and long routes use first-improvement to converge quickly.
                        if neighborhood is relocations or len(best) > 35:
                            break
            if best == before:
                break
        return best

    def priority(self, vid):
        visit = self.visits[vid]
        deadline = visit['tw_end'] if visit['tw_end'] is not None else float('inf')
        return deadline, -visit['load'], vid

    def assign(self, orders, targets, selected, pending):
        require_driver_locations((self.drivers[did] for did in targets), self.project)
        for did in targets:
            orders[did] = [vid for vid in orders[did] if vid not in selected]
        loads = {did: sum(self.visits[vid]['load'] for vid in orders[did]) for did in targets}
        starting = {did: self.score(did, orders[did]) for did in targets}
        costs = {did: starting[did][0] for did in targets}
        bounds = {did: max(shift_end(self.drivers[did]), starting[did][1]) for did in targets}
        for vid in sorted(selected, key=self.priority):
            load = self.visits[vid]['load']
            candidates = []
            capacity_candidates = []
            for did in targets:
                capacity = self.drivers[did]['capacity']
                if capacity and loads[did] + load > capacity:
                    continue
                capacity_candidates.append(did)
                score, position, sequence = self.insertion(did, orders[did], vid, bounds[did])
                if score == float('inf'):
                    continue
                candidates.append((score - costs[did], did, position, score, sequence))
            if not candidates:
                if capacity_candidates:
                    pending[vid] = dict(visit_id=vid, reason='shift', detail={
                        'driver_ids':capacity_candidates, 'message':'选中车辆的班次内无法加入该停点',
                    })
                else:
                    pending[vid] = dict(visit_id=vid, reason='capacity', detail={
                        'load':load, 'drivers':[{'driver_id':did, 'remaining':self.drivers[did]['capacity']-loads[did]} for did in targets],
                    })
                continue
            _, did, _, score, sequence = min(candidates)
            orders[did], costs[did] = sequence, score
            loads[did] += load
            pending.pop(vid, None)
        return bounds
