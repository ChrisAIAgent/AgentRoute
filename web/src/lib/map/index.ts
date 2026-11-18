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
  private routes: L.Polyline[] = [];
  private stops: StopMarker[] = [];
  private resize?: ResizeObserver;
  private drawing?: L.Polygon;
  private enabled = false;
  private cleanup?: () => void;

  constructor(private onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void) {}

  mount(el: HTMLElement, center: GeoPoint, zoom: number): void {
    this.map = L.map(el, {zoomControl: true}).setView([center.lat, center.lng], zoom);
    const env = (import.meta as ImportMeta & {env: Record<string, string>}).env;
    L.tileLayer(env.VITE_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: env.VITE_TILE_ATTRIBUTION || '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(this.map);
    this.resize = new ResizeObserver(() => this.map?.invalidateSize({pan: false}));
    this.resize.observe(el);
    let points: GeoPoint[] = [];
    let last: {x: number; y: number} | null = null;
    let mode: 'replace' | 'union' | 'subtract' = 'replace';
    const point = (event: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return {x: event.clientX - r.left, y: event.clientY - r.top};
    };
    const down = (event: PointerEvent) => {
      if (!this.enabled || (event.target as Element).closest('.leaflet-marker-icon,.leaflet-control')) return;
      event.preventDefault();
      event.stopPropagation();
      points = [];
      last = point(event);
      const geo = this.map!.containerPointToLatLng([last.x, last.y]);
      points.push({lat: geo.lat, lng: geo.lng});
      mode = event.altKey ? 'subtract' : event.shiftKey ? 'union' : 'replace';
      el.setPointerCapture(event.pointerId);
    };
    const move = (event: PointerEvent) => {
      if (!last) return;
      const p = point(event);
      if (Math.hypot(p.x - last.x, p.y - last.y) < 3) return;
      last = p;
      const geo = this.map!.containerPointToLatLng([p.x, p.y]);
      points.push({lat: geo.lat, lng: geo.lng});
      if (points.length > 200) points.shift();
      if (!this.drawing) this.drawing = L.polygon([], {weight: 2, fillOpacity: 0.08}).addTo(this.map!);
      this.drawing.setLatLngs(points.map(p => [p.lat, p.lng] as L.LatLngTuple));
    };
    const up = () => {
      if (!last) return;
      last = null;
      const began = performance.now();
      const selected = selectPolygon(this.stops.filter(s => !s.depot), points);
      console.debug('dispatch-lasso', JSON.stringify({points: this.stops.length, selected: selected.length, elapsed_ms: performance.now() - began}));
      this.onSelect(selected, points.length < 3 ? 'replace' : mode);
      this.drawing?.remove();
      this.drawing = undefined;
    };
    el.addEventListener('pointerdown', down, true);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    this.cleanup = () => {
      el.removeEventListener('pointerdown', down, true);
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
    };
  }

  setDrawing(enabled: boolean): void {
    this.enabled = enabled;
    if (enabled) this.map?.dragging.disable();
    else this.map?.dragging.enable();
  }

  setStops(stops: StopMarker[]): void {
    this.stops = stops;
    this.markers.forEach(marker => marker.remove());
    this.markers.clear();
    for (const stop of stops) {
      const html = document.createElement('span');
      html.className = stop.depot ? 'map-depot' : `map-stop${stop.label === '–' ? ' unassigned-marker' : ''}`;
      html.textContent = stop.depot ? '⌂' : stop.label;
      html.style.backgroundColor = stop.color;
      const marker = L.marker([stop.lat, stop.lng], {icon: L.divIcon({html, className: 'dispatch-marker', iconSize: [28, 28]})});
      marker.bindTooltip(stop.name);
      marker.on('click', event => this.onSelect([stop.id], (event.originalEvent as MouseEvent).shiftKey ? 'union' : 'replace'));
      marker.addTo(this.map!);
      this.markers.set(stop.id, marker);
    }
  }

  setRoutes(routes: RouteLine[]): void {
    this.routes.forEach(route => route.remove());
    this.routes = routes.map(route => L.polyline(route.points.map(p => [p.lat, p.lng] as L.LatLngTuple), {color: route.color, weight: 1.5, interactive: false}).addTo(this.map!));
  }

  setSelection(ids: number[]): void {
    const selected = new Set(ids);
    this.markers.forEach((marker, id) => marker.getElement()?.classList.toggle('map-selected', selected.has(id)));
  }

  fit(): void {
    if (this.stops.length) this.map?.fitBounds(L.latLngBounds(this.stops.map(s => [s.lat, s.lng] as L.LatLngTuple)), {padding: [30, 30], maxZoom: 13});
  }

  destroy(): void {
    this.cleanup?.();
    this.resize?.disconnect();
    this.map?.remove();
  }
}
