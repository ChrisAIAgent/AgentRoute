export interface MapView { lat: number; lng: number; zoom: number }
export interface GanttScroll { top: number; left: number }

export interface Scene {
  view: MapView | null;
  gantt: GanttScroll;
  ratio: number | null;
  solutionId: number | null;
  selected: number[];
  detailId: number | null;
}

export const emptyScene: Scene = {view: null, gantt: {top: 0, left: 0}, ratio: null, solutionId: null, selected: [], detailId: null};

const KEY = 'chrisdispatch.scenes';

export function clampRatio(value: number): number {
  return Math.min(80, Math.max(20, Number.isFinite(value) ? value : 30));
}

export function mergeScene(base: Scene, patch: Partial<Scene>): Scene {
  return {...base, ...patch, gantt: {...base.gantt, ...patch.gantt}};
}

/** A stop deleted on the server loses its selection and its open details; everything else survives. */
export function pruneScene(scene: Scene, alive: Set<number>): Scene {
  const selected = scene.selected.filter(id => alive.has(id));
  const detailId = scene.detailId != null && alive.has(scene.detailId) ? scene.detailId : null;
  if (selected.length === scene.selected.length && detailId === scene.detailId) return scene;
  return {...scene, selected, detailId};
}

function readAll(): Record<string, Scene> {
  try {
    const raw = localStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? parsed as Record<string, Scene> : {};
  } catch {
    return {};
  }
}

export function readScene(projectId: number): Scene {
  const stored = readAll()[String(projectId)];
  if (!stored) return emptyScene;
  return mergeScene(emptyScene, {
    view: stored.view ?? null,
    gantt: {top: Number(stored.gantt?.top) || 0, left: Number(stored.gantt?.left) || 0},
    ratio: stored.ratio == null ? null : clampRatio(Number(stored.ratio)),
    solutionId: stored.solutionId ?? null,
    selected: Array.isArray(stored.selected) ? stored.selected.filter(id => Number.isFinite(id)) : [],
    detailId: stored.detailId ?? null,
  });
}

export function saveScene(projectId: number, patch: Partial<Scene>): Scene {
  const all = readAll();
  const next = mergeScene(readScene(projectId), patch);
  all[String(projectId)] = next;
  localStorage.setItem(KEY, JSON.stringify(all));
  return next;
}
