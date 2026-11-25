"""Record explicit dispatch choices and match operationally similar suggestions."""
import json
import math
import re

from sqlalchemy import select

from app.models import Project, Solution, TacRouteChoice
from app.services.city_knowledge import project_city


def route_context(project, driver):
    settings = json.loads(project.settings or '{}')
    wave = re.search(r'第[一二三123]车|远线', project.name)
    visits = [step['visit'] for step in driver['steps'] if step.get('visit')]
    points = [(visit['lat'], visit['lng']) for visit in visits
              if visit.get('lat') is not None and visit.get('lng') is not None]
    center = [round(sum(values) / len(points), 2) for values in zip(*points)]
    return {
        'wave': settings.get('wave') or (wave.group() if wave else ''),
        'region': settings.get('region') or '',
        'center': center,
        'stops': sum(step['visit_id'] is not None for step in driver['steps']),
        'departure': driver['steps'][0]['arrival_min'],
        'load': sum(visit.get('load') or 0 for visit in visits),
        'plan_date': project.plan_date,
        'windowed_stops': sum(visit.get('tw_start') is not None or visit.get('tw_end') is not None for visit in visits),
    }


def shown_ids(analysis):
    goals = analysis.get('objective_candidates')
    return list(dict.fromkeys([*(goals.values() if goals else [analysis['best_candidate_id']]),
                               *analysis.get('alternative_candidates', [])]))


def _metrics(candidate):
    fields = ('distance_km', 'duration_min', 'late_min', 'overtime_min',
              'load', 'bank_transitions', 'reversals')
    return {**{field: candidate.get(field) for field in fields},
            'wait_min': candidate.get('timing', {}).get('wait_min')}


def usable_road(analysis):
    road = analysis['measurement']
    return road['source'] == 'osrm' and not road.get('fallback_cells') and not road.get('degraded')


def record_choice(db, run, project, user_key, analysis, context, candidate_id, reason, saved=None):
    baseline = analysis['baseline']
    options = {item['candidate_id']: _metrics(item) for item in analysis['candidates']
               if item['candidate_id'] in {*shown_ids(analysis), candidate_id}}
    payload = {
        'kind': 'apply' if saved else 'keep',
        'candidate_id': candidate_id,
        'reason': reason,
        'context': context,
        'options': options,
        'baseline': _metrics(baseline),
        'baseline_id': baseline['candidate_id'],
        'solution_id': run.solution_id,
        'project_version': run.project_version,
        'knowledge_version': run.knowledge_version,
        'usable_road': usable_road(analysis),
    }
    if saved:
        payload['saved'] = {key: saved[key] for key in ('id', 'version_no', 'fingerprint', 'created_at')}
    db.add(TacRouteChoice(run_id=run.id, project_id=run.project_id, user_key=user_key,
                          city=project_city(project), payload_json=json.dumps(payload, ensure_ascii=False)))
    return {key: payload[key] for key in ('kind', 'candidate_id', 'reason')}


def _similar_context(old, new):
    if old['wave'] != new['wave'] or old['region'] != new['region']:
        return False
    if abs(old['stops'] - new['stops']) > max(3, new['stops'] * .3):
        return False
    if abs(old['windowed_stops'] - new['windowed_stops']) > max(3, new['stops'] * .3):
        return False
    if abs(old['load'] - new['load']) > max(15, new['load'] * .35):
        return False
    if abs(old['departure'] - new['departure']) > 90:
        return False
    if not old['center'] or not new['center']:
        return bool(new['region'])
    lat, lng = new['center']
    return math.hypot((old['center'][0] - lat) * 111,
                      (old['center'][1] - lng) * 111 * math.cos(math.radians(lat))) <= 5


def _match_score(old, old_base, new, new_base):
    score = 0
    for field, minimum in (('duration_min', 5), ('wait_min', 5), ('distance_km', .5), ('bank_transitions', 1)):
        if any(item.get(field) is None for item in (old, old_base, new, new_base)):
            return None
        old_delta = old[field] - old_base[field]
        new_delta = new[field] - new_base[field]
        if field == 'bank_transitions' and old_delta != new_delta:
            return None
        difference = abs(old_delta - new_delta) / max(minimum, abs(old_delta) * .25)
        if difference > 1:
            return None
        score += difference
    return score


def preferred_choice(db, user_key, city, analysis, context):
    if not usable_road(analysis):
        return None
    baseline = _metrics(analysis['baseline'])
    options = {item['candidate_id']: _metrics(item) for item in analysis['candidates']
               if item['candidate_id'] in shown_ids(analysis) and item['order'] != analysis['baseline']['order']}
    recent = db.scalars(select(TacRouteChoice).where(TacRouteChoice.user_key == user_key, TacRouteChoice.city == city)
                        .order_by(TacRouteChoice.created_at.desc(), TacRouteChoice.run_id.desc()).limit(60)).all()
    for row in recent:
        case = json.loads(row.payload_json)
        if not case['usable_road'] or not _similar_context(case['context'], context):
            continue
        if case['kind'] == 'apply':
            saved = case['saved']
            solution = db.get(Solution, saved['id'])
            project = db.get(Project, row.project_id)
            active = db.get(Solution, project.active_solution_id) if project and project.active_solution_id else None
            if (not solution or not active or active.version_no < saved['version_no']
                    or solution.fingerprint != saved['fingerprint'] or solution.created_at != saved['created_at']):
                continue
            reference = [case['options'][case['candidate_id']]]
        else:
            reference = [metrics for key, metrics in case['options'].items() if key != case['baseline_id']]
        matches = [(score, cid) for cid, metrics in options.items() for previous in reference
                   if (score := _match_score(previous, case['baseline'], metrics, baseline)) is not None]
        if matches:
            return {'candidate_id': analysis['baseline']['candidate_id'] if case['kind'] == 'keep' else min(matches)[1],
                    'kind': case['kind'], 'reason': case['reason'], 'plan_date': case['context']['plan_date']}
    return None
