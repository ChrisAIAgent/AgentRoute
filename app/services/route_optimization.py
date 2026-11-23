"""Deterministic local VRPTW insertion and fixed-membership TSP search."""
from itertools import islice

from app.schemas import SolveWeights
from app.services.matrix import build_matrix
from app.services.scheduler import lay_out_route, shift_end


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


class LocalRoutes:
    def __init__(self, snapshot, departures, options):
        self.visits = {v['id']: v for v in snapshot['visits']}
        self.drivers = {d['id']: d for d in snapshot['drivers']}
        self.departures = departures
        self.indices = {vid: i for i, vid in enumerate(self.visits)}
        self.indices.update({('depot', did): len(self.visits)+i for i, did in enumerate(self.drivers)})
        self.matrix = build_matrix(snapshot)
        self.weights = SolveWeights.model_validate(options.get('weights', {}))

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
                ((self.cost(did, route, latest), route) for route in reversals(legacy)),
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
