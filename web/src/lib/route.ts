export type ProjectView = 'plan' | 'drivers' | 'stops' | 'upload' | 'export' | 'settings';
export type ImportKind = 'visits' | 'drivers';
export type Route = {project: null; view: 'projects' | 'planning' | 'quick-planning'}
  | {project: number; view: Exclude<ProjectView, 'upload' | 'export'>}
  | {project: number; view: 'export'; reviewId?: string}
  | {project: number; view: 'upload'; uploadKind?: ImportKind};

const VIEWS: ProjectView[] = ['plan', 'drivers', 'stops', 'upload', 'export', 'settings'];

export const projectList: Route = {project: null, view: 'projects'};

export function parseHash(hash: string): Route {
  if (hash === '#/lab/planning') return {project: null, view: 'planning'};
  if (hash === '#/lab/quick-planning') return {project: null, view: 'quick-planning'};
  const match = /^#\/p\/(\d+)(?:\/([a-z]+))?(?:\/([a-z]+))?/.exec(hash);
  if (!match) return projectList;
  const id = Number(match[1]);
  if (!Number.isSafeInteger(id) || id <= 0) return projectList;
  const view = VIEWS.find(v => v === match[2]);
  if (view === 'export') {
    const review = /^#\/p\/\d+\/export\/review\/([0-9a-f]{64})$/.exec(hash);
    return review ? {project: id, view, reviewId: review[1]} : {project: id, view};
  }
  if (view === 'upload' && match[3] === 'stops') return {project: id, view, uploadKind: 'visits'};
  if (view === 'upload' && match[3] === 'drivers') return {project: id, view, uploadKind: 'drivers'};
  return {project: id, view: view ?? 'plan'};
}

export function hrefFor(route: Route): string {
  if (route.view === 'planning') return '#/lab/planning';
  if (route.view === 'quick-planning') return '#/lab/quick-planning';
  if (route.view === 'export' && route.reviewId) return `#/p/${route.project}/export/review/${route.reviewId}`;
  if (route.view === 'upload' && route.uploadKind) {
    return `#/p/${route.project}/upload/${route.uploadKind === 'visits' ? 'stops' : 'drivers'}`;
  }
  return route.project == null ? '#/projects' : `#/p/${route.project}/${route.view}`;
}

export function sameRoute(a: Route, b: Route): boolean {
  return a.project === b.project && a.view === b.view
    && (a.view !== 'upload' || (b.view === 'upload' && a.uploadKind === b.uploadKind))
    && (a.view !== 'export' || (b.view === 'export' && a.reviewId === b.reviewId));
}

/** Management views live in the lower half of the workbench; the plan stays mounted behind them. */
export function isManagement(view: ProjectView): boolean {
  return view === 'drivers' || view === 'stops' || view === 'upload';
}
