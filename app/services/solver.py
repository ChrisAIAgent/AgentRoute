"""OR-Tools 9.15; model and search operate only in integer minutes."""
import time
import json

import ortools
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app.errors import AppError
from app.services.matrix import build_matrix, coordinate_ok
from app.services.driver_locations import require_driver_locations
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
        travel=matrix.get('vehicle_travel',{}).get(d['id'],matrix['travel'])
        endpoint=matrix.get('ends',{}).get(d['id'],count+i)
        arrival=d['shift_start']+travel[count+i][index]
        start=max(arrival,visit['tw_start'] or 0)
        if start+visit['duration_min']+travel[index][endpoint] > shift_end(d):
            continue
        shift_possible=True
        if mode!='hard' or visit['tw_end'] is None or start<=visit['tw_end']:
            return None,None
    return ('time_window','在班次内可往返，但无法在硬时间窗内服务') if shift_possible else ('shift','班次内无法完成往返与服务')


def dropped_reason(visit, routes, snapshot, matrix, options):
    """Explain the cheapest feasible insertion using the solver's objective units."""
    if not coordinate_ok(visit['lat'],visit['lng']):
        return 'no_route',{'lat':visit['lat'],'lng':visit['lng'],'geocode_state':visit.get('geocode_state'),'message':'坐标无效，无法计算路线'}
    visits={v['id']:v for v in snapshot['visits']}
    indices={v['id']:i for i,v in enumerate(snapshot['visits'])}
    count=len(visits); weights=options['weights']
    free=[]; candidates=[]; shift_candidates=[]; earliest=[]; requirements=[]; available=[]
    def evaluate(ids,d,depot):
        travel_matrix=matrix.get('vehicle_travel',{}).get(d['id'],matrix['travel'])
        endpoint=matrix.get('ends',{}).get(d['id'],depot)
        finish=d['shift_start'];previous=depot;metres=travel=late=0;arrivals=[]
        for vid in ids:
            v=visits[vid];index=indices[vid]
            arrival=finish+travel_matrix[previous][index]
            start=max(arrival,v['tw_start'] or 0)
            arrivals.append((vid,arrival,start))
            late+=max(0,start-v['tw_end']) if v['tw_end'] is not None else 0
            metres+=matrix['metres'][previous][index];travel+=travel_matrix[previous][index]
            finish=start+v['duration_min'];previous=index
        metres+=matrix['metres'][previous][endpoint];travel+=travel_matrix[previous][endpoint]
        returned=finish+travel_matrix[previous][endpoint]
        cost=metres/1000*weights['distance']+travel*weights['time']+late*weights['late']+(weights['vehicles'] if ids else 0)
        return returned,metres,cost,arrivals
    for i,d in enumerate(snapshot['drivers']):
        ids=[vid for vid,_ in routes[d['id']]['visits']]
        remaining=d['capacity']-sum(visits[x]['load'] for x in ids) if d['capacity'] else float('inf')
        free.append(remaining)
        if remaining<visit['load']:continue
        base=evaluate(ids,d,count+i)
        available.append(max(0,shift_end(d)-base[0]))
        for position in range(len(ids)+1):
            current=evaluate(ids[:position]+[visit['id']]+ids[position:],d,count+i)
            requirements.append(max(0,current[0]-base[0]))
            if current[0]>shift_end(d):continue
            shift_candidates.append(current)
            starts={vid:start for vid,arrival,start in current[3]}
            earliest.append(next(arrival for vid,arrival,start in current[3] if vid==visit['id']))
            if options['tw_mode']=='hard' and any(visits[vid]['tw_end'] is not None and start>visits[vid]['tw_end'] for vid,start in starts.items()):continue
            candidates.append({'extra_km':(current[1]-base[1])/1000,'extra_cost':current[2]-base[2],'best_driver_id':d['id']})
    if free and max(free)<visit['load']:
        return 'capacity',{'load':visit['load'],'max_free_capacity':max(free)}
    if not shift_candidates:
        return 'shift',{'required_minutes':min(requirements) if requirements else visit['duration_min'],'max_free_minutes':max(available,default=0)}
    if not candidates:
        return 'time_window',{'earliest_arrival':min(earliest,default=None),'tw_end':visit['tw_end'],'message':'插入会违反本点或后续停点的硬时间窗'}
    best=min(candidates,key=lambda c:(c['extra_cost'],c['best_driver_id']))
    if best['extra_cost']>weights['unserved']:
        return 'distance',best
    return 'no_route',{'lat':visit['lat'],'lng':visit['lng'],'geocode_state':visit.get('geocode_state'),**best,'message':'存在可行插入，但当前启发式未选入，需人工复核'}


def _solve_core(snapshot, options, progress=lambda phase:None):
    began=time.monotonic()
    deadline=began+options['time_limit_s']
    drivers,visits=snapshot['drivers'],snapshot['visits']
    if not drivers:
        raise AppError(422,'E_INFEASIBLE','没有司机，请先导入司机',{'constraints':[{'reason':'no_route','detail':'无司机趟次'}]})
    require_driver_locations(drivers, snapshot['project'])
    matrix=build_matrix(snapshot)
    progress('matrix_ready')
    valid,unserved=[],[]
    for i,v in enumerate(visits):
        reason,detail=individual_reason(v,i,drivers,matrix,len(visits),options['tw_mode'])
        if reason:
            if reason=='capacity':detail={'load':v['load'],'max_free_capacity':max((d['capacity'] for d in drivers),default=0),'message':detail}
            elif reason=='shift':
                needed = []
                for j, driver in enumerate(drivers):
                    start = len(visits) + j
                    end = matrix['ends'][driver['id']]
                    travel = matrix['vehicle_travel'].get(driver['id'], matrix['travel'])
                    arrival = driver['shift_start'] + travel[start][i]
                    needed.append(max(arrival, v['tw_start'] or 0) + v['duration_min'] + travel[i][end] - driver['shift_start'])
                detail={'required_minutes':min(needed),'max_free_minutes':max(shift_end(d)-d['shift_start'] for d in drivers),'message':detail}
            elif reason=='time_window':detail={'earliest_arrival':min(d['shift_start']+matrix['travel'][len(visits)+j][i] for j,d in enumerate(drivers)),'tw_end':v['tw_end'],'message':detail}
            else:detail={'lat':v['lat'],'lng':v['lng'],'geocode_state':v.get('geocode_state'),'message':detail}
            unserved.append({'visit_id':v['id'],'reason':reason,'detail':detail,
                             'window':[v['tw_start'],v['tw_end']]})
        else:
            valid.append(i)
    if unserved and not options['allow_unserved']:
        raise AppError(422,'E_INFEASIBLE','必须全服务，但存在不可行停点',{'constraints':unserved})
    # Each driver's own depot is a distinct node even if coordinates coincide.
    nodes=valid+list(range(len(visits),len(visits)+len(drivers)))
    starts=list(range(len(valid),len(valid)+len(drivers)))
    if len(matrix['metres']) > len(visits)+len(drivers):
        nodes += list(range(len(visits)+len(drivers),len(matrix['metres'])))
    ends=[nodes.index(matrix['ends'][d['id']]) for d in drivers]
    manager=pywrapcp.RoutingIndexManager(len(nodes),len(drivers),starts,ends)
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
    if matrix['vehicle_travel']:
        callbacks=[]
        for driver in drivers:
            travel=matrix['vehicle_travel'].get(driver['id'],matrix['travel'])
            def vehicle_transit(a,b,travel=travel):
                ia,ib=nodes[manager.IndexToNode(a)],nodes[manager.IndexToNode(b)]
                return travel[ia][ib]+(visits[ia]['duration_min'] if ia<len(visits) else 0)
            callbacks.append(routing.RegisterTransitCallback(vehicle_transit))
        routing.AddDimensionWithVehicleTransits(callbacks,horizon,horizon,False,'Time')
    else:
        routing.AddDimension(transit_id,horizon,horizon,False,'Time')
    time_dim=routing.GetDimensionOrDie('Time')
    demands=[visits[n]['load'] if n<len(visits) else 0 for n in nodes]
    demand_id=routing.RegisterUnaryTransitCallback(lambda a:demands[manager.IndexToNode(a)])
    unlimited=sum(v['load'] for v in visits)
    routing.AddDimensionWithVehicleCapacity(demand_id,0,[d['capacity'] or unlimited for d in drivers],True,'Capacity')
    break_intervals={}
    settings=snapshot['project'].get('settings',{})
    settings=json.loads(settings) if isinstance(settings,str) else settings
    mean_work=settings.get('_balance_mean',(sum(v['duration_min'] for v in visits)+sum(min((value for j,value in enumerate(row[:len(visits)]) if j!=i),default=0) for i,row in enumerate(matrix['travel'][:len(visits)])))/max(1,len(drivers)))
    for i,d in enumerate(drivers):
        rests=d.get('breaks',[])
        rests=json.loads(rests) if isinstance(rests,str) else rests
        intervals=[]
        for number,rest in enumerate(rests or []):
            duration=rest.get('duration_min') or rest['end']-rest['start']
            interval=routing.solver().FixedDurationIntervalVar(rest['start'],rest['end']-duration,duration,False,f"rest_{d['id']}_{number}")
            intervals.append(interval)
            routing.AddIntervalToAssignment(interval)
        if intervals:
            service_times=[visits[nodes[manager.IndexToNode(index)]]['duration_min'] if nodes[manager.IndexToNode(index)]<len(visits) else 0 for index in range(routing.Size())]
            time_dim.SetBreakIntervalsOfVehicle(intervals,i,service_times)
            break_intervals[d['id']]=intervals
        if settings.get('auto_balance'):
            time_dim.SetSoftSpanUpperBoundForVehicle(pywrapcp.BoundCost(round(mean_work*1.15),round(weights['time']*COST_SCALE)),i)
        time_dim.CumulVar(routing.Start(i)).SetRange(d['shift_start'],shift_end(d))
        time_dim.CumulVar(routing.End(i)).SetRange(d['shift_start'],shift_end(d))
        if settings.get('fixed_departure') or settings.get('strict_start'):
            time_dim.CumulVar(routing.Start(i)).SetValue(d['shift_start'])
        if options.get('relax_shift'):
            time_dim.SetCumulVarSoftUpperBound(routing.End(i),d.get('_original_shift_end',shift_end(d)),round(weights['overtime']*COST_SCALE))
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
    for driver in drivers:
        if driver['id'] in break_intervals:
            driver['_scheduled_breaks']=[{'start':assignment.StartValue(interval),'end':assignment.EndValue(interval)} for interval in break_intervals[driver['id']]]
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

def solve(snapshot, options, progress=lambda phase:None):
    from app.services.optimization import needs_extended, solve_extended
    return solve_extended(snapshot,options,progress,_solve_core) if needs_extended(snapshot,options) else _solve_core(snapshot,options,progress)
