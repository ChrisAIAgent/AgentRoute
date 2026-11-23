export type ProjectView = 'plan' | 'drivers' | 'stops' | 'upload' | 'export' | 'settings';
export type Route = {project: null; view: 'projects' | 'planning'} | {project: number; view: ProjectView};

const VIEWS: ProjectView[] = ['plan', 'drivers', 'stops', 'upload', 'export', 'settings'];

export const projectList: Route = {project: null, view: 'projects'};

export function parseHash(hash: string): Route {
  if (hash === '#/lab/planning') return {project: null, view: 'planning'};
  const match = /^#\/p\/(\d+)(?:\/([a-z]+))?/.exec(hash);
  if (!match) return projectList;
  const id = Number(match[1]);
  if (!Number.isSafeInteger(id) || id <= 0) return projectList;
  const view = VIEWS.find(v => v === match[2]);
  return {project: id, view: view ?? 'plan'};
}

export function hrefFor(route: Route): string {
  if (route.view === 'planning') return '#/lab/planning';
  return route.project == null ? '#/projects' : `#/p/${route.project}/${route.view}`;
}

export function sameRoute(a: Route, b: Route): boolean {
  return a.project === b.project && a.view === b.view;
}

/** Management views live in the lower half of the workbench; the plan stays mounted behind them. */
export function isManagement(view: ProjectView): boolean {
  return view === 'drivers' || view === 'stops' || view === 'upload';
}
