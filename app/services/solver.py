"""OR-Tools 9.15; model and search operate only in integer minutes."""
import time

import ortools
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app.errors import AppError
from app.services.matrix import build_matrix, coordinate_ok
from app.services.scheduler import build_plan, shift_end

COST_SCALE = 1000  # Numerical representation only: km costs become metre costs.


def individual_reason(visit, index, drivers, matrix, count, mode):
    if not coordinate_ok(visit['lat'],visit['lng']):
        return 'no_route','停点坐标缺失、为零或不合法'
    capacity_drivers=[(i,d) for i,d in enumerate(drivers) if not d['capacity'] or visit['load']<=d['capacity']]
    if not capacity_drivers:
        return 'capacity','停点货量超过所有趟次容量'
    shift_possible=False
    for i,d in capacity_drivers:
        arrival=d['shift_start']+matrix['travel'][count+i][index]
        start=max(arrival,visit['tw_start'] or 0)
        if start+visit['duration_min']+matrix['travel'][index][count+i] > shift_end(d):
            continue
        shift_possible=True
        if mode!='hard' or visit['tw_end'] is None or start<=visit['tw_end']:
            return None,None
    return ('time_window','在班次内可往返，但无法在硬时间窗内服务') if shift_possible else ('shift','班次内无法完成往返与服务')


def dropped_reason(visit, routes, snapshot, matrix, options):
    """Diagnose insertion into final routes; never call soft lateness a hard-window failure."""
    count=len(snapshot['visits'])
    indices={v['id']:i for i,v in enumerate(snapshot['visits'])}
    visits={v['id']:v for v in snapshot['visits']}
    capacity_fit,shift_fit=False,False
    for i,d in enumerate(snapshot['drivers']):
        ordered=[vid for vid,_ in routes[d['id']]['visits']]
        if d['capacity'] and sum(visits[vid]['load'] for vid in ordered)+visit['load']>d['capacity']:
            continue
        capacity_fit=True
        for position in range(len(ordered)+1):
            finish,previous,window_ok=d['shift_start'],count+i,True
            for vid in ordered[:position]+[visit['id']]+ordered[position:]:
                v=visits[vid]; index=indices[vid]
                start=max(finish+matrix['travel'][previous][index],v['tw_start'] or 0)
                if v['tw_end'] is not None and start>v['tw_end']:
                    window_ok=False
                finish,previous=start+v['duration_min'],index
            if finish+matrix['travel'][previous][count+i]<=shift_end(d):
                shift_fit=True
                if options['tw_mode']=='soft' or window_ok:
                    return 'no_route','在当前搜索与目标权重下未选入路线，可人工复核'
    if not capacity_fit:
        return 'capacity','最终各趟次剩余容量不足'
    if not shift_fit:
        return 'shift','插入最终路线会超过班次结束时间'
    return 'time_window','插入最终路线会违反硬时间窗'


def solve(snapshot, options, progress=lambda phase:None):
    began=time.monotonic()
    deadline=began+options['time_limit_s']
    drivers,visits=snapshot['drivers'],snapshot['visits']
    if not drivers:
        raise AppError(422,'E_INFEASIBLE','没有司机，请先导入司机',{'constraints':[{'reason':'no_route','detail':'无司机趟次'}]})
    for d in drivers:
        p=snapshot['project']
        if not coordinate_ok(d['start_lat'] if d['start_lat'] is not None else p['depot_lat'],d['start_lng'] if d['start_lng'] is not None else p['depot_lng']):
            raise AppError(422,'E_INFEASIBLE','起点坐标不合法，请修正后重跑',{'constraints':[{'driver_id':d['id'],'reason':'no_route'}]})
    matrix=build_matrix(snapshot)
    progress('matrix_ready')
    valid,unserved=[],[]
    for i,v in enumerate(visits):
        reason,detail=individual_reason(v,i,drivers,matrix,len(visits),options['tw_mode'])
        if reason:
            unserved.append({'visit_id':v['id'],'reason':reason,'detail':detail,
                             'window':[v['tw_start'],v['tw_end']]})
        else:
            valid.append(i)
    if unserved and not options['allow_unserved']:
        raise AppError(422,'E_INFEASIBLE','必须全服务，但存在不可行停点',{'constraints':unserved})
    # Each driver's own depot is a distinct node even if coordinates coincide.
    nodes=valid+list(range(len(visits),len(visits)+len(drivers)))
    starts=list(range(len(valid),len(nodes)))
    manager=pywrapcp.RoutingIndexManager(len(nodes),len(drivers),starts,starts)
    routing=pywrapcp.RoutingModel(manager)
    routing.solver().ReSeed(options['seed'])
    weights=options['weights']

    def transit(a,b):
        ia,ib=nodes[manager.IndexToNode(a)],nodes[manager.IndexToNode(b)]
        duration=visits[ia]['duration_min'] if ia<len(visits) else 0
        return matrix['travel'][ia][ib]+duration

    def cost(a,b):
        ia,ib=nodes[manager.IndexToNode(a)],nodes[manager.IndexToNode(b)]
        return round(matrix['metres'][ia][ib]*weights['distance']+matrix['travel'][ia][ib]*weights['time']*COST_SCALE)

    transit_id=routing.RegisterTransitCallback(transit)
    routing.SetArcCostEvaluatorOfAllVehicles(routing.RegisterTransitCallback(cost))
    horizon=max(shift_end(d) for d in drivers)
    routing.AddDimension(transit_id,horizon,horizon,False,'Time')
    time_dim=routing.GetDimensionOrDie('Time')
    demands=[visits[n]['load'] if n<len(visits) else 0 for n in nodes]
    demand_id=routing.RegisterUnaryTransitCallback(lambda a:demands[manager.IndexToNode(a)])
    unlimited=sum(v['load'] for v in visits)
    routing.AddDimensionWithVehicleCapacity(demand_id,0,[d['capacity'] or unlimited for d in drivers],True,'Capacity')
    for i,d in enumerate(drivers):
        time_dim.CumulVar(routing.Start(i)).SetRange(d['shift_start'],shift_end(d))
        time_dim.CumulVar(routing.End(i)).SetRange(d['shift_start'],shift_end(d))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.Start(i)))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.End(i)))
        routing.SetFixedCostOfVehicle(round(weights['vehicles']*COST_SCALE),i)
    for local,index in enumerate(valid):
        visit=visits[index]; ri=manager.NodeToIndex(local)
        if visit['tw_start'] is not None:
            time_dim.CumulVar(ri).SetMin(visit['tw_start'])
        if visit['tw_end'] is not None:
            if options['tw_mode']=='hard':
                time_dim.CumulVar(ri).SetMax(visit['tw_end'])
            else:
                time_dim.SetCumulVarSoftUpperBound(ri,visit['tw_end'],round(weights['late']*COST_SCALE))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(ri))
        if options['allow_unserved']:
            routing.AddDisjunction([ri],round(weights['unserved']*COST_SCALE))
    params=pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy=routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    # Greedy descent terminates at a local optimum rather than depending on how
    # many metaheuristic iterations fit a wall-clock timeout (ADR-009 replay).
    params.local_search_metaheuristic=routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT
    params.sat_parameters.random_seed=options['seed']
    params.sat_parameters.num_workers=1
    params.solution_limit=1
    params.time_limit.FromMilliseconds(max(1,round(min(options['first_solution_s'],max(0,deadline-time.monotonic()))*1000)))
    assignment=routing.SolveWithParameters(params)
    if assignment is None:
        raise AppError(422,'E_INFEASIBLE','在首解时限内未找到满足约束的方案',
                       {'solver_status':routing.status(),'constraints':[
                           {'kind':'capacity','drivers':[{'driver_id':d['id'],'capacity':d['capacity']} for d in drivers],
                            'loads':[{'visit_id':v['id'],'load':v['load']} for v in visits]},
                           {'kind':'time_window','mode':options['tw_mode'],
                            'visits':[{'visit_id':v['id'],'window':[v['tw_start'],v['tw_end']]} for v in visits]},
                           {'kind':'shift','drivers':[{'driver_id':d['id'],'start_min':d['shift_start'],'end_min':shift_end(d)} for d in drivers]}]})
    progress('first_solution')
    remaining=deadline-time.monotonic()
    if remaining>0:
        params.solution_limit=pywrapcp.DefaultRoutingSearchParameters().solution_limit
        params.time_limit.FromMilliseconds(max(1,int(remaining*1000)))
        improved=routing.SolveFromAssignmentWithParameters(assignment,params)
        if improved is not None:
            assignment=improved
    progress('search_finished')
    routes={}
    for i,d in enumerate(drivers):
        node=routing.Start(i)
        route={'departure':assignment.Value(time_dim.CumulVar(node)),'visits':[]}
        node=assignment.Value(routing.NextVar(node))
        while not routing.IsEnd(node):
            original=nodes[manager.IndexToNode(node)]
            route['visits'].append((visits[original]['id'],assignment.Value(time_dim.CumulVar(node))))
            node=assignment.Value(routing.NextVar(node))
        routes[d['id']]=route
    assigned={vid for route in routes.values() for vid,_ in route['visits']}
    for index in valid:
        visit=visits[index]
        if visit['id'] not in assigned:
            reason,detail=dropped_reason(visit,routes,snapshot,matrix,options)
            unserved.append({'visit_id':visit['id'],'reason':reason,'detail':detail})
    unserved=[{key:item[key] for key in ('visit_id','reason','detail')} for item in unserved]
    return build_plan(snapshot,routes,matrix,unserved,options,round((time.monotonic()-began)*1000),ortools.__version__)
