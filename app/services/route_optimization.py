"""Deterministic local VRPTW insertion and fixed-membership TSP search."""
from app.schemas import SolveWeights
from app.services.matrix import build_matrix
from app.services.scheduler import lay_out_route, shift_end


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
        result = lay_out_route(driver, sequence, self.visits, self.indices, self.matrix, departure)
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
        # Compare against the existing order; inserting a seed never worsens it.
        seed = []
        for vid in sorted(order, key=self.priority):
            _, _, seed = self.insertion(did, seed, vid)
        best_cost, best = min((self.cost(did, order, latest), order), (self.cost(did, seed, latest), seed))
        # Fixed pass count, no wall-clock cutoff or random tie-breaking.
        for _ in range(2):
            candidate_cost, candidate = best_cost, best
            for i in range(len(best)-1):
                for j in range(i+1, len(best)):
                    route = best[:i] + best[i:j+1][::-1] + best[j+1:]
                    score = self.cost(did, route, latest)
                    if score < candidate_cost:
                        candidate_cost, candidate = score, route
            if candidate_cost >= best_cost:
                break
            best_cost, best = candidate_cost, candidate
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
