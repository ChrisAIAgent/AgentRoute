import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import {selectPolygon, type GeoPoint} from './geometry';

export interface StopMarker extends GeoPoint {
  id: number;
  label: string;
  color: string;
  name: string;
  depot?: boolean;
}

export interface RouteLine {
  points: GeoPoint[];
  color: string;
}

export class MapAdapter {
  private map?: L.Map;
  private markers = new Map<number, L.Marker>();
  private selected = new Set<number>();
  private markerFrame = 0;
  private routeRenderer = L.canvas();
  private routes: L.Polyline[] = [];
  private stops: StopMarker[] = [];
  private resize?: ResizeObserver;
  private drawing?: L.Polygon;
  private vertices: L.CircleMarker[] = [];
  private cancelDrawing?: () => void;
  private enabled = false;
  private cleanup?: () => void;

  constructor(private onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void, private tiles: {url?:string; attribution?:string} = {}, private onStopClick?: (id:number)=>void) {}

  mount(el: HTMLElement, center: GeoPoint, zoom: number): void {
    this.map = L.map(el, {zoomControl: true}).setView([center.lat, center.lng], zoom);
    const env = (import.meta as ImportMeta & {env: Record<string, string>}).env;
    L.tileLayer(this.tiles.url || env.VITE_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: this.tiles.attribution || env.VITE_TILE_ATTRIBUTION || '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(this.map);
    this.resize = new ResizeObserver(() => this.map?.invalidateSize({pan: false}));
    this.resize.observe(el);
    let points: GeoPoint[] = [];
    let last: {x: number; y: number} | null = null;
    let held = false;
    let freehand = false;
    let mode: 'replace' | 'union' | 'subtract' = 'replace';
    const point = (event: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return {x: event.clientX - r.left, y: event.clientY - r.top};
    };
    const clearDrawing = () => {
      points = [];
      last = null;
      held = false;
      freehand = false;
      this.drawing?.remove();
      this.drawing = undefined;
      this.vertices.forEach(vertex => vertex.remove());
      this.vertices = [];
    };
    this.cancelDrawing = clearDrawing;
    const paint = (preview?: GeoPoint) => {
      if (!this.drawing) this.drawing = L.polygon([], {weight: 2, fillOpacity: 0.08, interactive: false}).addTo(this.map!);
      this.drawing.setLatLngs([...points, ...(preview ? [preview] : [])].map(p => [p.lat, p.lng] as L.LatLngTuple));
      if (preview || freehand) return;
      this.vertices.forEach(vertex => vertex.remove());
      this.vertices = points.map(p => L.circleMarker([p.lat, p.lng], {radius: 4, weight: 2, fillColor: '#fff', fillOpacity: 1, interactive: false}).addTo(this.map!));
    };
    const finish = () => {
      const began = performance.now();
      const selected = selectPolygon(this.stops.filter(s => !s.depot), points);
      console.debug('dispatch-lasso', JSON.stringify({
        points: this.stops.length,
        selected: selected.length,
        ids: [...selected].sort((a, b) => a - b),
        vertices: points.length,
        elapsed_ms: performance.now() - began,
      }));
      this.onSelect(selected, points.length < 3 ? 'replace' : mode);
      clearDrawing();
    };
    const down = (event: PointerEvent) => {
      if (!this.enabled || (event.target as Element).closest('.leaflet-control')) return;
      event.preventDefault();
      event.stopPropagation();
      last = point(event);
      if (points.length >= 3) {
        const first = this.map!.latLngToContainerPoint([points[0].lat, points[0].lng]);
        if (Math.hypot(first.x - last.x, first.y - last.y) < 10) {
          finish();
          return;
        }
      }
      if (!points.length) mode = event.altKey ? 'subtract' : event.shiftKey ? 'union' : 'replace';
      const geo = this.map!.containerPointToLatLng([last.x, last.y]);
      points.push({lat: geo.lat, lng: geo.lng});
      if (points.length > 200) points.shift();
      held = true;
      freehand = false;
      paint();
      el.setPointerCapture(event.pointerId);
    };
    const move = (event: PointerEvent) => {
      if (!this.enabled || !points.length) return;
      const p = point(event);
      const geo = this.map!.containerPointToLatLng([p.x, p.y]);
      if (!held) {
        paint({lat: geo.lat, lng: geo.lng});
        return;
      }
      if (last && Math.hypot(p.x - last.x, p.y - last.y) < 3) return;
      last = p;
      freehand = true;
      points.push({lat: geo.lat, lng: geo.lng});
      if (points.length > 200) points.shift();
      paint();
    };
    const up = () => {
      held = false;
      if (freehand) finish();
    };
    const doubleClick = (event: MouseEvent) => {
      if (!this.enabled) return;
      event.preventDefault();
      event.stopPropagation();
      finish();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') clearDrawing();
    };
    el.addEventListener('pointerdown', down, true);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', clearDrawing);
    el.addEventListener('dblclick', doubleClick, true);
    window.addEventListener('keydown', escape);
    this.cleanup = () => {
      el.removeEventListener('pointerdown', down, true);
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', clearDrawing);
      el.removeEventListener('dblclick', doubleClick, true);
      window.removeEventListener('keydown', escape);
    };
  }

  setDrawing(enabled: boolean): void {
    this.enabled = enabled;
    this.markers.forEach(marker => marker.getElement()?.classList.toggle('is-drawing', enabled));
    if (enabled) {
      this.map?.dragging.disable();
      this.map?.doubleClickZoom.disable();
    } else {
      this.cancelDrawing?.();
      this.map?.dragging.enable();
      this.map?.doubleClickZoom.enable();
    }
  }

  setStops(stops: StopMarker[], rendered: () => void): void {
    cancelAnimationFrame(this.markerFrame);
    this.stops = stops;
    this.markers.forEach(marker => marker.remove());
    this.markers.clear();
    let offset = 0;
    const addBatch = () => {
      for (const stop of stops.slice(offset,offset+40)) this.addStop(stop);
      offset += 40;
      if (offset < stops.length) {
        this.markerFrame = requestAnimationFrame(addBatch);
      } else {
        this.markerFrame = requestAnimationFrame(() => {
          this.markerFrame = requestAnimationFrame(rendered);
        });
      }
    };
    this.markerFrame = requestAnimationFrame(addBatch);
  }

  private addStop(stop: StopMarker): void {
    const html = document.createElement('span');
    html.className = stop.depot ? 'map-depot' : `map-stop${stop.label === '–' ? ' unassigned-marker' : ''}`;
    html.textContent = stop.depot ? '⌂' : stop.label;
    html.style.backgroundColor = stop.color;
    const marker = L.marker([stop.lat, stop.lng], {icon: L.divIcon({html, className: 'dispatch-marker', iconSize: [28, 28]})});
    marker.bindTooltip(stop.name);
    marker.on('click', event => {
      if (this.enabled || stop.depot) return;
      const multi = (event.originalEvent as MouseEvent).shiftKey;
      this.onSelect([stop.id], multi ? 'union' : 'replace');
      if (!multi) this.onStopClick?.(stop.id);
    });
    marker.addTo(this.map!);
    const element = marker.getElement();
    element?.setAttribute('data-visit-id', String(stop.id));
    element?.classList.toggle('is-drawing', this.enabled);
    element?.classList.toggle('map-selected', this.selected.has(stop.id));
    this.markers.set(stop.id, marker);
  }

  setRoutes(routes: RouteLine[]): void {
    this.routes.forEach(route => route.remove());
    this.routes = routes.map(route => L.polyline(route.points.map(p => [p.lat, p.lng] as L.LatLngTuple), {
      color: route.color, weight: 1.5, interactive: false, renderer: this.routeRenderer,
    }).addTo(this.map!));
  }

  setSelection(ids: number[]): void {
    this.selected = new Set(ids);
    this.markers.forEach((marker, id) => marker.getElement()?.classList.toggle('map-selected', this.selected.has(id)));
  }

  fit(): void {
    if (this.stops.length) this.map?.fitBounds(L.latLngBounds(this.stops.map(s => [s.lat, s.lng] as L.LatLngTuple)), {padding: [30, 30], maxZoom: 13});
  }

  destroy(): void {
    cancelAnimationFrame(this.markerFrame);
    this.cleanup?.();
    this.resize?.disconnect();
    this.map?.remove();
  }
}
