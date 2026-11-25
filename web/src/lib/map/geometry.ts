export interface GeoPoint {
  lat: number;
  lng: number;
}

export function inside(point: GeoPoint, polygon: GeoPoint[]): boolean {
  let hit = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const a = polygon[j];
    const b = polygon[i];
    const cross = (point.lng - a.lng) * (b.lat - a.lat) - (point.lat - a.lat) * (b.lng - a.lng);
    if (Math.abs(cross) < 1e-10 && point.lng >= Math.min(a.lng, b.lng) && point.lng <= Math.max(a.lng, b.lng)
      && point.lat >= Math.min(a.lat, b.lat) && point.lat <= Math.max(a.lat, b.lat)) return true;
    if ((a.lat > point.lat) !== (b.lat > point.lat)
      && point.lng < (b.lng - a.lng) * (point.lat - a.lat) / (b.lat - a.lat) + a.lng) hit = !hit;
  }
  return polygon.length >= 3 && hit;
}

export function selectPolygon(stops: (GeoPoint & {id: number})[], polygon: GeoPoint[]): number[] {
  return stops.filter(stop => inside(stop, polygon)).map(stop => stop.id);
}

export function mergeSelection(previous: Set<number>, ids: number[], mode: 'replace' | 'union' | 'subtract'): Set<number> {
  if (mode === 'replace') return new Set(ids);
  const next = new Set(previous);
  for (const id of ids) {
    if (mode === 'subtract') next.delete(id);
    else next.add(id);
  }
  return next;
}
