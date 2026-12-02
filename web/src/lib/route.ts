export type ProjectView = 'plan' | 'drivers' | 'stops' | 'upload' | 'export' | 'settings';
export type ImportKind = 'visits' | 'drivers';
type ProjectRoute = {project: number; view: Exclude<ProjectView, 'upload' | 'export'>}
  | {project: number; view: 'export'; reviewId?: string}
  | {project: number; view: 'upload'; uploadKind?: ImportKind};
export type Route = {project: null; view: 'provinces'}
  | {project: null; view: 'city'; city: string}
  | {project: null; view: 'city-settings'; city: string; returnTo?: ProjectRoute}
  | {project: null; view: 'planning' | 'quick-planning'}
  | ProjectRoute;

const VIEWS: ProjectView[] = ['plan', 'drivers', 'stops', 'upload', 'export', 'settings'];

export const provincesRoute: Route = {project: null, view: 'provinces'};

export function cityRoute(city: string): Route {
  return {project: null, view: 'city', city};
}

export function citySettingsRoute(city: string, returnTo?: ProjectRoute): Route {
  return {project: null, view: 'city-settings', city, ...(returnTo ? {returnTo} : {})};
}

export function settingsHistoryState(route: Route) {
  return route.view === 'city-settings' && route.returnTo ? {settingsReturn: hrefFor(route.returnTo)} : null;
}

export function parseHash(hash: string, settingsReturn?: unknown): Route {
  if (hash === '#/lab/planning') return {project: null, view: 'planning'};
  if (hash === '#/lab/quick-planning') return {project: null, view: 'quick-planning'};
  const city = /^#\/c\/([a-z0-9_-]{2,40})(\/settings)?$/.exec(hash);
  if (city) {
    if (!city[2]) return cityRoute(city[1]);
    const origin = typeof settingsReturn === 'string' ? parseHash(settingsReturn) : null;
    return citySettingsRoute(city[1], origin?.project != null && origin.view !== 'settings' ? origin : undefined);
  }
  const match = /^#\/p\/(\d+)(?:\/([a-z]+))?(?:\/([a-z]+))?/.exec(hash);
  if (!match) return provincesRoute;
  const id = Number(match[1]);
  if (!Number.isSafeInteger(id) || id <= 0) return provincesRoute;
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
  if (route.view === 'provinces') return '#/';
  if (route.view === 'city') return `#/c/${route.city}`;
  if (route.view === 'city-settings') return `#/c/${route.city}/settings`;
  if (route.view === 'planning') return '#/lab/planning';
  if (route.view === 'quick-planning') return '#/lab/quick-planning';
  if (route.view === 'export' && route.reviewId) return `#/p/${route.project}/export/review/${route.reviewId}`;
  if (route.view === 'upload' && route.uploadKind) {
    return `#/p/${route.project}/upload/${route.uploadKind === 'visits' ? 'stops' : 'drivers'}`;
  }
  return route.project == null ? '#/' : `#/p/${route.project}/${route.view}`;
}

export function sameRoute(a: Route, b: Route): boolean {
  if (a.project !== b.project || a.view !== b.view) return false;
  if (a.view === 'city-settings' && b.view === 'city-settings') {
    return a.city === b.city && (a.returnTo && b.returnTo ? sameRoute(a.returnTo,b.returnTo) : a.returnTo === b.returnTo);
  }
  if ('city' in a && 'city' in b) return a.city === b.city;
  if (a.view === 'upload' && b.view === 'upload') return a.uploadKind === b.uploadKind;
  if (a.view === 'export' && b.view === 'export') return a.reviewId === b.reviewId;
  return true;
}

/** Management views live in the lower half of the workbench; the plan stays mounted behind them. */
export function isManagement(view: ProjectView): boolean {
  return view === 'drivers' || view === 'stops' || view === 'upload';
}
