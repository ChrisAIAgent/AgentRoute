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

export interface MapView {
  center: GeoPoint;
  zoom: number;
}

export interface MapHooks {
  onDrawingEnd?: () => void;
  onShape?: (vertices: number) => void;
  onView?: (view: MapView) => void;
}

const CLOSE_RADIUS = 10;
const PAN_THRESHOLD = 3;

export class MapAdapter {
  private map?: L.Map;
  private markers = new Map<number, L.Marker>();
  private selected = new Set<number>();
  private markerFrame = 0;
  private routeRenderer = L.canvas();
  private routes: L.Polyline[] = [];
  private roadLine?: L.Polyline;
  private stops: StopMarker[] = [];
  private resize?: ResizeObserver;
  private drawing?: L.Polygon;
  private vertices: L.CircleMarker[] = [];
  private points: GeoPoint[] = [];
  private mode: 'replace' | 'union' | 'subtract' = 'replace';
  private enabled = false;
  private pristine = true;
  private cleanup?: () => void;

  constructor(private onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void, private tiles: {url?:string; attribution?:string} = {}, private onStopClick?: (id:number)=>void, private hooks: MapHooks = {}) {}

  mount(el: HTMLElement, center: GeoPoint, zoom: number): void {
    this.map = L.map(el, {zoomControl: true}).setView([center.lat, center.lng], zoom);
    // Road geometry sits above the straight示意 routes (overlayPane 400) but below the pins (markerPane 600),
    // so the dispatcher still clicks stops through the road line.
    const roadPane = this.map.createPane('roadRoute');
    roadPane.style.zIndex = '450';
    roadPane.style.pointerEvents = 'none';
    const env = (import.meta as ImportMeta & {env: Record<string, string>}).env;
    L.tileLayer(this.tiles.url || env.VITE_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: this.tiles.attribution || env.VITE_TILE_ATTRIBUTION || '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(this.map);
    // pan:true keeps the geographic centre; the default top-left anchor would drift the saved
    // scene every time the split, the lasso or the window changes the canvas height.
    this.resize = new ResizeObserver(() => this.map?.invalidateSize({pan: true}));
    this.resize.observe(el);
    this.map.on('moveend', () => {
      const centre = this.map!.getCenter();
      this.hooks.onView?.({center: {lat: centre.lat, lng: centre.lng}, zoom: this.map!.getZoom()});
    });
    // docs/11 §8.1: in draw mode a left-button drag pans the map, a click drops one vertex.
    // Leaflet dragging therefore stays enabled; only the click/drag discrimination lives here.
    let pressing = false;
    let moved = false;
    let origin: {x: number; y: number} | null = null;
    // Closing the polygon exits draw mode asynchronously, so the closing click would otherwise reach
    // the marker underneath with enabled=false and stray-select it (docs/11 §8.3: hits are the polygon's).
    let swallowClick = false;
    const point = (event: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return {x: event.clientX - r.left, y: event.clientY - r.top};
    };
    const geoAt = (p: {x: number; y: number}) => {
      const geo = this.map!.containerPointToLatLng([p.x, p.y]);
      return {lat: geo.lat, lng: geo.lng};
    };
    const paint = (preview?: GeoPoint) => {
      if (!this.drawing) this.drawing = L.polygon([], {weight: 2, fillOpacity: 0.08, interactive: false, className: 'lasso-shape'}).addTo(this.map!);
      this.drawing.setLatLngs([...this.points, ...(preview ? [preview] : [])].map(p => [p.lat, p.lng] as L.LatLngTuple));
      if (preview) return;
      this.vertices.forEach(vertex => vertex.remove());
      this.vertices = this.points.map(p => L.circleMarker([p.lat, p.lng], {radius: 4, weight: 2, fillColor: '#fff', fillOpacity: 1, interactive: false, className: 'lasso-vertex'}).addTo(this.map!));
      this.hooks.onShape?.(this.points.length);
    };
    const finish = () => {
      swallowClick = true;
      const began = performance.now();
      const selected = selectPolygon(this.stops.filter(s => !s.depot), this.points);
      console.debug('dispatch-lasso', JSON.stringify({
        points: this.stops.length,
        selected: selected.length,
        ids: [...selected].sort((a, b) => a - b),
        vertices: this.points.length,
        elapsed_ms: performance.now() - began,
      }));
      this.onSelect(selected, this.points.length < 3 ? 'replace' : this.mode);
      this.clearShape();
      this.hooks.onDrawingEnd?.();
    };
    const down = (event: PointerEvent) => {
      swallowClick = false;
      if (!this.enabled || event.button !== 0 || (event.target as Element).closest('.leaflet-control')) return;
      pressing = true;
      moved = false;
      origin = point(event);
      if (!this.points.length) this.mode = event.altKey ? 'subtract' : event.shiftKey ? 'union' : 'replace';
    };
    const move = (event: PointerEvent) => {
      if (!this.enabled) return;
      const p = point(event);
      if (pressing) {
        if (origin && Math.hypot(p.x - origin.x, p.y - origin.y) > PAN_THRESHOLD) moved = true;
        return;
      }
      if (this.points.length) paint(geoAt(p));
    };
    const up = (event: PointerEvent) => {
      if (!this.enabled || !pressing) return;
      pressing = false;
      const p = point(event);
      if (moved || (origin && Math.hypot(p.x - origin.x, p.y - origin.y) > PAN_THRESHOLD)) return;
      if (this.points.length >= 3) {
        const first = this.map!.latLngToContainerPoint([this.points[0].lat, this.points[0].lng]);
        if (Math.hypot(first.x - p.x, first.y - p.y) < CLOSE_RADIUS) {
          finish();
          return;
        }
      }
      this.points.push(geoAt(p));
      if (this.points.length > 200) this.points.shift();
      paint();
    };
    const cancel = () => {
      pressing = false;
      moved = false;
      origin = null;
    };
    const doubleClick = (event: MouseEvent) => {
      if (!this.enabled) return;
      event.preventDefault();
      event.stopPropagation();
      if (this.points.length >= 3) finish();
    };
    const clickGuard = (event: MouseEvent) => {
      if (!swallowClick) return;
      swallowClick = false;
      event.preventDefault();
      event.stopPropagation();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && this.points.length) this.clearShape();
    };
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', cancel);
    el.addEventListener('pointerleave', cancel);
    el.addEventListener('dblclick', doubleClick, true);
    el.addEventListener('click', clickGuard, true);
    window.addEventListener('keydown', escape);
    // Once the dispatcher steers the view themselves, automatic framing stops.
    const adjusted = () => { this.pristine = false; };
    const control = (event: PointerEvent) => { if ((event.target as Element).closest('.leaflet-control-zoom')) adjusted(); };
    el.addEventListener('wheel', adjusted, {passive: true});
    el.addEventListener('pointerdown', control);
    this.map.on('dragstart', adjusted);
    this.cleanup = () => {
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', cancel);
      el.removeEventListener('pointerleave', cancel);
      el.removeEventListener('dblclick', doubleClick, true);
      el.removeEventListener('click', clickGuard, true);
      window.removeEventListener('keydown', escape);
      el.removeEventListener('wheel', adjusted);
      el.removeEventListener('pointerdown', control);
      this.map?.off('dragstart', adjusted);
    };
  }

  clearShape(): void {
    this.points = [];
    this.drawing?.remove();
    this.drawing = undefined;
    this.vertices.forEach(vertex => vertex.remove());
    this.vertices = [];
    this.hooks.onShape?.(0);
  }

  setDrawing(enabled: boolean): void {
    this.enabled = enabled;
    this.markers.forEach(marker => marker.getElement()?.classList.toggle('is-drawing', enabled));
    // §8.2 keeps the drawn shape when switching to the hand tool; ChrisDispatch also keeps it
    // when switching back, so a mode round-trip never loses vertices.
    if (enabled) this.map?.doubleClickZoom.disable();
    else this.map?.doubleClickZoom.enable();
    this.map?.getContainer().classList.toggle('draw-mode', enabled);
    if (!enabled && this.drawing) this.drawing.setLatLngs(this.points.map(p => [p.lat, p.lng] as L.LatLngTuple));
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
    html.style.setProperty('--pin', stop.color);
    // docs/11 §8.3: hits are judged at the pin tip, so the tip anchors the coordinate, not the circle centre.
    const marker = L.marker([stop.lat, stop.lng], {icon: L.divIcon({html, className: 'dispatch-marker',
      iconSize: stop.depot ? [28, 28] : [28, 34], iconAnchor: stop.depot ? [14, 14] : [14, 34]})});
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

  /** One driver's OSRM road polyline, in the driver's colour. Empty points clears the layer. */
  setRoadRoute(points: GeoPoint[], color: string): void {
    this.roadLine?.remove();
    this.roadLine = undefined;
    if (!this.map || points.length < 2) return;
    this.roadLine = L.polyline(points.map(p => [p.lat, p.lng] as L.LatLngTuple), {
      color, weight: 4, opacity: 0.9, interactive: false, pane: 'roadRoute',
      lineCap: 'round', lineJoin: 'round', className: 'road-route-line',
    }).addTo(this.map);
  }

  clearRoadRoute(): void {
    this.roadLine?.remove();
    this.roadLine = undefined;
  }

  fit(): void {
    if (!this.stops.length) return;
    this.map?.invalidateSize({pan: false});
    this.map?.fitBounds(L.latLngBounds(this.stops.map(s => [s.lat, s.lng] as L.LatLngTuple)), {padding: [12, 12], maxZoom: 13});
  }

  /** Reframe only while the dispatcher has not steered the map themselves (e.g. the lasso expands the canvas). */
  fitIfPristine(): void {
    if (this.pristine) this.fit();
  }

  getView(): MapView | null {
    if (!this.map) return null;
    const centre = this.map.getCenter();
    return {center: {lat: centre.lat, lng: centre.lng}, zoom: this.map.getZoom()};
  }

  /** Restoring a saved scene counts as the dispatcher's own framing: automatic fit stays off. */
  restoreView(view: MapView): void {
    this.map?.setView([view.center.lat, view.center.lng], view.zoom, {animate: false});
    this.pristine = false;
  }

  /** Explicit "locate stop" / "view route" only — never called by selection alone. */
  panTo(point: GeoPoint): void {
    if (!this.map) return;
    this.pristine = false;
    this.map.stop();
    const target: L.LatLngTuple = [point.lat, point.lng];
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.map.panTo(target, {animate: !reducedMotion, duration: 0.9});
  }

  fitPoints(points: GeoPoint[]): void {
    if (!this.map || !points.length) return;
    this.pristine = false;
    this.map.invalidateSize({pan: false});
    this.map.fitBounds(L.latLngBounds(points.map(p => [p.lat, p.lng] as L.LatLngTuple)), {padding: [24, 24], maxZoom: 15});
  }

  destroy(): void {
    cancelAnimationFrame(this.markerFrame);
    this.cleanup?.();
    this.resize?.disconnect();
    this.map?.remove();
  }
}
