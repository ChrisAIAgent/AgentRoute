"""Read capability separate from browser accounts and mutation handlers."""
from dataclasses import dataclass
from hmac import compare_digest
import json
import re

from sqlalchemy import and_, select, true

from app.models import Project, Solution


@dataclass(frozen=True)
class Scope:
    name: str
    cities: frozenset
    projects: frozenset

    def permits(self, project_id, city):
        return ((not self.cities or '*' in self.cities or city in self.cities)
                and (not self.projects or '*' in self.projects or project_id in self.projects))

    def filter(self):
        return and_(true(), *[
            column.in_(values)
            for column, values in ((Project.city_code, self.cities), (Project.id, self.projects))
            if values and '*' not in values
        ])


def configured_scopes(raw):
    data = json.loads(raw or '{}')
    if not isinstance(data, dict):
        raise ValueError('CHRISDISPATCH_READONLY_TOKENS must be an object')
    scopes = {}
    names = set()
    for key, value in data.items():
        if not isinstance(value, dict) or not key or key != key.strip() or len(key) > 512:
            raise ValueError('Invalid shadow read token configuration')
        name, cities, projects = value.get('name'), value.get('cities', []), value.get('projects', [])
        if (not isinstance(name, str) or not name.strip() or name in names
            or not isinstance(cities, list) or not isinstance(projects, list)
            or not all(isinstance(c, str) and re.fullmatch(r'\*|[a-z0-9_-]{2,40}', c) for c in cities)
            or not all(p == '*' or (type(p) is int and 0 < p < 2**63) for p in projects)
            or not (cities or projects)):
            raise ValueError('Invalid or duplicate shadow read scope')
        scopes[key] = Scope(name, frozenset(cities), frozenset(projects))
        names.add(name)
    return scopes


PUBLIC = {'/api/health', '/api/health/road', '/api/engines', '/api/projects', '/api/dashboard-data'}
PROJECT = re.compile(r'/api/projects/([1-9][0-9]{0,18})(?:/(?:settings|visits|drivers|dispatch|solutions|plan-edits|timeline|shots(?:/[a-f0-9]{32})?|export/(?:preview|solution|summary|all|loading-sheet(?:/projects)?)|engine-reviews/[a-f0-9]{64}(?:/road/[1-9][0-9]*/(?:engine|exported))?))?')
SOLUTION = re.compile(r'/api/solutions/([1-9][0-9]{0,18})(?:/(?:road-routes|drivers/[1-9][0-9]*/road-route))?')


def match_token(scopes, supplied):
    return next((scope for key, scope in scopes.items() if compare_digest(key.encode(), supplied.encode())), None)


def allowed(request, path, scope):
    if path in PUBLIC:
        return True
    project, solution = PROJECT.fullmatch(path), SOLUTION.fullmatch(path)
    if not (project or solution):
        return False
    if int((project or solution)[1]) >= 2**63:
        return False
    with request.app.state.sessions() as db:
        query = select(Project.id, Project.city_code)
        if solution:
            check = query.join(Solution, Solution.project_id == Project.id).where(Solution.id == int(solution[1]))
        else:
            check = query.where(Project.id == int(project[1]))
        row = db.execute(check).one_or_none()
        if row is None or not scope.permits(*row):
            return False
        # This export can combine additional projects in one response.
        if project and path.endswith('/export/loading-sheet'):
            values = request.query_params.getlist('project_ids')
            if len(values) > 1:
                return False
            if values and values[0]:
                try:
                    ids = {int(v) for v in values[0].split(',')}
                except ValueError:
                    return False
                if len(ids) > 100 or any(not 0 < pid < 2**63 for pid in ids):
                    return False
                rows = list(db.execute(query.where(Project.id.in_(ids))))
                if len(rows) != len(ids) or not all(scope.permits(*r) for r in rows):
                    return False
    return True
