import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type {Visit} from '../../types';
import {hhmm} from '../time';
import type {BrushMapPreview} from '../routeBrush';
import {mergeSelection,selectPolygon, type GeoPoint} from './geometry';
import {resilientTileLayer} from './resilientTiles';

export interface StopMarker extends GeoPoint {
  id: number;
  label: string;
  color: string;
  name: string;
  preview?: Pick<Visit, 'tw_start' | 'tw_end' | 'load' | 'notes2'>;
  depot?: boolean;
  unassigned?: boolean;
}

export interface RouteLine {
  points: GeoPoint[];
  color: string;
  driverId?: number;
}

export interface MapView {
  center: GeoPoint;
  zoom: number;
}

export interface MapHooks {
  onStopHover?: (id: number | null) => void;
  onPolygon?: (points: GeoPoint[]) => void;
  onPolygonSettled?: (points: GeoPoint[], hits: number[], selected: number[]) => void;
  onDrawingEnd?: () => void;
  onShape?: (vertices: number) => void;
  onView?: (view: MapView) => void;
}

const CLOSE_RADIUS = 14;
const PAN_THRESHOLD = 3;

function sameMarker(a: StopMarker, b: StopMarker): boolean {
  return a.lat === b.lat && a.lng === b.lng && a.label === b.label && a.color === b.color
    && a.name === b.name && a.depot === b.depot && a.unassigned === b.unassigned
    && !!a.preview === !!b.preview && a.preview?.tw_start === b.preview?.tw_start
    && a.preview?.tw_end === b.preview?.tw_end && a.preview?.load === b.preview?.load
    && a.preview?.notes2 === b.preview?.notes2;
}

// Leaflet 1.x registers a per-icon transform listener in Marker.onAdd.
class PaneAnimatedMarker extends L.Marker {
  declare _animateZoom: L.LeafletEventHandlerFn;

  onAdd(map: L.Map): this {
    super.onAdd(map);
    map.off('zoomanim', this._animateZoom, this);
    this.getElement()?.classList.remove('leaflet-zoom-animated');
    return this;
  }
}

export class MapAdapter {
  private map?: L.Map;
  private stopTooltip?: L.Tooltip;
  private tooltipOwner?: L.Marker;
  private draggingMap = false;
  private zoomingMap = false;

  private clearStopTooltip(marker?: L.Marker): void {
    if (!this.tooltipOwner || (marker && marker !== this.tooltipOwner)) return;
    const showHighlight = this.tooltipOwner !== this.markers.get(-1);
    this.stopTooltip?.remove();
    this.tooltipOwner = undefined;
    if (showHighlight) this.hooks.onStopHover?.(null);
  }

  private original?: L.TileLayer;
  private cancelBasemap?: () => void;
  private stopsPane?: HTMLElement;

  private disableStopHits(): void {
    if (this.stopsPane) this.stopsPane.style.pointerEvents = 'none';
  }

  private restoreStopHits(): void {
    if (this.stopsPane) this.stopsPane.style.pointerEvents = '';
  }

  showBasemap(style: 'original' | 'bright' | 'positron' | 'mtl', failed: () => void) {
    this.cancelBasemap?.();
    const map = this.map;
    if (!map || !this.original) return;
    if (style === 'original') {
      this.original.addTo(map);
      return;
    }
    let active = true;
    let layer: L.MaplibreGL | undefined;
    const fallback = () => {
      if (!active) return;
      this.cancelBasemap?.();
      this.original?.addTo(map);
      failed();
    };
    const timer = window.setTimeout(fallback, 60000);
    this.cancelBasemap = () => {
      active = false;
      clearTimeout(timer);
      if (layer && map.hasLayer(layer)) map.removeLayer(layer);
      this.cancelBasemap = undefined;
    };
    void import('./vectorBasemap').then(async ({vectorLayer}) => {
      if (!active) return;
      const next = await vectorLayer(style);
      if (!active) return;
      layer = next;
      layer.addTo(map);
      layer.getContainer().style.visibility = 'hidden';
      const maplibre = layer.getMaplibreMap();
      let loaded = false;
      maplibre.once('load', () => {
        if (!active || !layer) return;
        loaded = true;
        clearTimeout(timer);
        layer.getContainer().style.visibility = '';
        this.original?.remove();
      });
      maplibre.on('error', () => { if (!loaded) fallback(); });
    }).catch(fallback);
  }

  private markers = new Map<number, L.Marker>();
  private renderedStops = new Map<number, StopMarker>();
  private renderedDense = false;
  private hovered: number | null = null;
  private selected = new Set<number>();
  private markerFrame = 0;
  private routeRenderer = L.svg();
  private routes: L.Polyline[] = [];
  private roadLine?: L.Polyline;
  private overlayLines: L.Polyline[] = [];
  private stops: StopMarker[] = [];
  private resize?: ResizeObserver;
  private closed = false;
  private selectionAtDrawStart=new Set<number>();
  private drawing?: L.Polygon;
  private outline?: L.Polyline;
  private vertices: L.CircleMarker[] = [];
  private points: GeoPoint[] = [];
  private mode: 'replace' | 'union' | 'subtract' = 'replace';
  private enabled = false;
  private drawingTool: 'polygon' | 'rectangle' | 'ellipse' = 'polygon';
  private pristine = true;
  private restoreShape?: () => void;
  private planningRegions?: L.LayerGroup;
  private planningComparison?: L.LayerGroup;
  private cleanup?: () => void;

  constructor(private onSelect: (ids: number[], mode: 'replace' | 'union' | 'subtract') => void, private tiles: {url?:string; attribution?:string} = {}, private onStopClick?: (id:number)=>void, private hooks: MapHooks = {}) {}

  mount(el: HTMLElement, center: GeoPoint, zoom: number): void {
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.map = L.map(el, {
      zoomControl: true, zoomAnimation: !reduceMotion, markerZoomAnimation: !reduceMotion,
      wheelPxPerZoomLevel: 160, wheelDebounceTime: 50,
    }).setView([center.lat, center.lng], zoom);
    // Dense plans share one animated surface. Leaflet reprojects the final icon
    // positions on zoom as usual, preserving hit testing and tooltip anchors.
    const map = this.map;
    const pins = map.createPane('denseStops');
    this.stopsPane = pins;
    pins.style.zIndex = '600';
    pins.style.transformOrigin = '0 0';
    pins.style.willChange = 'transform';
    if (!reduceMotion) {
      pins.classList.add('leaflet-zoom-animated');
      map.on('zoomanim', (event: L.ZoomAnimEvent) => {
        const scale = map.getZoomScale(event.zoom);
        const center = map.latLngToLayerPoint(event.center);
        const target = map.containerPointToLayerPoint(map.getSize().divideBy(2));
        L.DomUtil.setTransform(pins, target.subtract(center.multiplyBy(scale)), scale);
      });
      map.on('zoom zoomend', () => { pins.style.transform = ''; });
    }
    this.map.createPane('lasso').style.zIndex = '625';
    this.map.createPane('brushTrace').style.zIndex = '590';
    const brushOrderPane = this.map.createPane('brushOrder');
    brushOrderPane.style.zIndex = '640';
    brushOrderPane.style.pointerEvents = 'none';
    // Road geometry sits above the straight示意 routes (overlayPane 400) but below the pins (markerPane 600),
    // so the dispatcher still clicks stops through the road line.
    const roadPane = this.map.createPane('roadRoute');
    roadPane.style.zIndex = '450';
    roadPane.style.pointerEvents = 'none';
    const env = (import.meta as ImportMeta & {env: Record<string, string>}).env;
    // Keep the raster layer unmounted until requested or a vector style fails;
    // mounting it first flashes OSM on every project open.
    this.original = resilientTileLayer(this.tiles.url || env.VITE_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: this.tiles.attribution || env.VITE_TILE_ATTRIBUTION || '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    });
    // pan:true keeps the geographic centre; the default top-left anchor would drift the saved
    // scene every time the split, the lasso or the window changes the canvas height.
    this.resize = new ResizeObserver(() => this.map?.invalidateSize({pan: true}));
    this.resize.observe(el);
    this.map.on('dragstart', () => {
      this.draggingMap = true;
      this.clearStopTooltip();
      this.disableStopHits();
    });
    this.map.on('dragend', () => { this.draggingMap = false; this.restoreStopHits(); });
    this.map.on('zoomstart', () => {
      this.zoomingMap = true;
      this.clearStopTooltip();
    });
    this.map.on('zoomend', () => { this.zoomingMap = false; });
    this.map.on('moveend', () => {
      const centre = this.map!.getCenter();
      this.hooks.onView?.({center: {lat: centre.lat, lng: centre.lng}, zoom: this.map!.getZoom()});
    });
    // docs/11 §8.1: in draw mode a left-button drag pans the map, a click drops one vertex.
    // Leaflet dragging therefore stays enabled; only the click/drag discrimination lives here.
    let pressing = false;
    let moved = false;
    let origin: {x: number; y: number} | null = null;
    // Suppress the click beneath the closing vertex or an edited handle.
    let swallowClick = false;
    // Leaflet converts viewport coordinates to unscaled map coordinates.
    const point = (event: PointerEvent) => this.map!.mouseEventToContainerPoint(event);
    const geoAt = (p: {x: number; y: number}) => {
      const geo = this.map!.containerPointToLatLng([p.x, p.y]);
      return {lat: geo.lat, lng: geo.lng};
    };
    const paint = (preview?: GeoPoint) => {
      const coordinates = [...this.points, ...(preview ? [preview] : [])].map(p => [p.lat, p.lng] as L.LatLngTuple);
      if (this.closed) {
        this.outline?.remove();
        this.outline = undefined;
        if (!this.drawing) this.drawing = L.polygon([], {pane: 'lasso', color: '#245966', weight: 3, fillOpacity: 0.15, interactive: false, className: 'lasso-shape'}).addTo(this.map!);
        this.drawing.setLatLngs(coordinates);
      } else {
        if (!this.outline) this.outline = L.polyline([], {pane: 'lasso', color: '#245966', weight: 3, interactive: false, className: 'lasso-outline'}).addTo(this.map!);
        this.outline.setLatLngs(coordinates);
      }
      if (preview) return;
      this.vertices.forEach(vertex => vertex.remove());
      this.vertices = this.points.map((p,i) => L.circleMarker([p.lat, p.lng], {
        pane: 'lasso', radius: i === 0 ? 8 : 4, weight: i === 0 ? 3 : 2, color: '#245966',
        fillColor: i === 0 ? '#a0f2db' : '#fff', fillOpacity: 1, interactive: false,
        className: i === 0 ? 'lasso-vertex lasso-start' : 'lasso-vertex',
      }).addTo(this.map!));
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
      this.closed = true;
      paint();
      handles();
      this.hooks.onPolygon?.(this.points);
      this.hooks.onPolygonSettled?.(this.points, selected, [...mergeSelection(this.selectionAtDrawStart, selected, this.mode)]);
    };
    let editing: number | null = null;
    let initial: GeoPoint[] = [];
    let start: GeoPoint;
    const handles = () => {
      this.vertices.forEach(v=>v.remove());
      this.vertices=[];
      this.points.forEach((p,i)=>{
        const next=this.points[(i+1)%this.points.length];
        for(const [location,mid] of [[p,false],[{lat:(p.lat+next.lat)/2,lng:(p.lng+next.lng)/2},true]] as const){
          const marker=L.circleMarker(location,{pane:'lasso',radius:mid?4:6,color:'#245966',fillColor:'#fff',fillOpacity:1,className:'lasso-handle'}).addTo(this.map!);
          const element=marker.getElement();
          element?.setAttribute('data-index',String(i));
          element?.setAttribute('data-mid',String(mid));
          this.vertices.push(marker);
        }
      });
    };
    const editDown = (event:PointerEvent) => {
      if(!this.enabled||!this.closed)return;
      const target=event.target as Element;
      if(!target.closest('.lasso-handle'))return;
      const index=target.getAttribute('data-index');
      if(index===null)return;
      editing=Number(index);
      start=geoAt(point(event));
      if(target.getAttribute('data-mid')==='true')this.points.splice(editing+1,0,start);
      initial=this.points.map(p=>({...p}));
      this.map!.dragging.disable();
      el.setPointerCapture(event.pointerId);
      event.stopImmediatePropagation();
      event.preventDefault();
    };
    this.restoreShape=()=>{paint();handles();};
    let editFrame=0;
    const refreshEdit=()=>{
      editFrame=0;
      this.drawing?.setLatLngs(this.points.map(p=>[p.lat,p.lng] as L.LatLngTuple));
      handles();
      const hits=selectPolygon(this.stops.filter(s=>!s.depot),this.points);
      this.onSelect([...mergeSelection(this.selectionAtDrawStart,hits,this.mode)],'replace');
      this.hooks.onPolygon?.(this.points);
    };
    const editMove=(event:PointerEvent)=>{
      if(editing===null)return;
      const here=geoAt(point(event));
      this.points=initial.map((p,i)=>editing===i?here:p);
      if(!editFrame)editFrame=requestAnimationFrame(refreshEdit);
    };
    const editUp=()=>{
      if(editing===null)return;
      if(editFrame){cancelAnimationFrame(editFrame);refreshEdit();}
      if(this.hooks.onPolygonSettled){
        const hits=selectPolygon(this.stops.filter(s=>!s.depot),this.points);
        this.hooks.onPolygonSettled(this.points,hits,[...mergeSelection(this.selectionAtDrawStart,hits,this.mode)]);
      }
      editing=null;
      this.map?.dragging.enable();
      swallowClick=true;
    };
    const down = (event: PointerEvent) => {
      swallowClick = false;
      if (this.closed || !this.enabled || event.button !== 0 || (event.target as Element).closest('.leaflet-control')) return;
      if (!this.points.length && (event.target as Element).closest('.planning-region, .lab-region-tooltip')) return;
      pressing = true;
      moved = false;
      origin = point(event);
      if (!this.points.length){
        this.selectionAtDrawStart=new Set(this.selected);
        this.mode=event.altKey?'subtract':event.shiftKey?'union':'replace';
      }
    };
    const move = (event: PointerEvent) => {
      if (this.closed || !this.enabled) return;
      const p = point(event);
      if (pressing) {
        if (origin && Math.hypot(p.x - origin.x, p.y - origin.y) > PAN_THRESHOLD) moved = true;
        return;
      }
      if (this.drawingTool !== 'polygon' && this.points.length === 1) {
        const first = this.map!.latLngToContainerPoint([this.points[0].lat, this.points[0].lng]);
        const coordinates = shapePoints(first, p).map(v => [v.lat, v.lng] as L.LatLngTuple);
        if (!this.drawing) this.drawing = L.polygon([], {pane:'lasso', color:'#245966', weight:3, fillOpacity:0.15, interactive:false, className:'lasso-shape'}).addTo(this.map!);
        this.drawing.setLatLngs(coordinates);
        return;
      }
      if (this.points.length) paint(geoAt(p));
    };
    const up = (event: PointerEvent) => {
      if (!this.enabled || !pressing) return;
      pressing = false;
      const p = point(event);
      if (moved || (origin && Math.hypot(p.x - origin.x, p.y - origin.y) > PAN_THRESHOLD)) return;
      if (this.drawingTool !== 'polygon') {
        if (!this.points.length) {
          this.points = [geoAt(p)];
          paint();
        } else {
          const first = this.map!.latLngToContainerPoint([this.points[0].lat, this.points[0].lng]);
          if (Math.abs(p.x-first.x) <= PAN_THRESHOLD || Math.abs(p.y-first.y) <= PAN_THRESHOLD) return;
          this.points = shapePoints(first, p);
          finish();
        }
        return;
      }
      if (this.points.length >= 3) {
        const first = this.map!.latLngToContainerPoint([this.points[0].lat, this.points[0].lng]);
        if (Math.hypot(first.x - p.x, first.y - p.y) < CLOSE_RADIUS) {
          finish();
          return;
        }
      }
      if (this.points.length >= 200) return;
      this.points.push(geoAt(p));
      paint();
    };
    const cancel = () => {
      pressing = false;
      moved = false;
      origin = null;
    };
    const shapePoints = (a: {x:number;y:number}, b: {x:number;y:number}): GeoPoint[] => {
      if (this.drawingTool === 'rectangle') return [a, {x:b.x,y:a.y}, b, {x:a.x,y:b.y}].map(geoAt);
      const center = {x:(a.x+b.x)/2, y:(a.y+b.y)/2};
      return Array.from({length:48}, (_, i) => {
        const angle = 2 * Math.PI * i / 48;
        return geoAt({x:center.x + (b.x-a.x)/2 * Math.cos(angle), y:center.y + (b.y-a.y)/2 * Math.sin(angle)});
      });
    };
    const doubleClick = (event: MouseEvent) => {
      if (!this.enabled) return;
      event.preventDefault();
      event.stopPropagation();
      if (!this.closed && this.points.length >= 3) finish();
    };
    const clickGuard = (event: MouseEvent) => {
      if (!swallowClick) return;
      swallowClick = false;
      event.preventDefault();
      event.stopPropagation();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !this.enabled || event.defaultPrevented) return;
      this.clearShape();
      this.onSelect([], 'replace');
      this.hooks.onDrawingEnd?.();
    };
    el.addEventListener('pointerdown', editDown, true);
    el.addEventListener('pointermove', editMove, true);
    el.addEventListener('pointerup', editUp, true);
    el.addEventListener('pointercancel', editUp, true);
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
    const stopHitDown = (event: PointerEvent) => {
      if (event.button === 0 && !(event.target as Element).closest('[data-visit-id]')) this.disableStopHits();
    };
    const stopHitUp = () => this.restoreStopHits();
    el.addEventListener('pointerdown', stopHitDown, true);
    window.addEventListener('pointerup', stopHitUp, true);
    window.addEventListener('pointercancel', stopHitUp, true);
    this.map.on('dragstart', adjusted);
    this.cleanup = () => {
      cancelAnimationFrame(editFrame);
        el.removeEventListener('pointerdown', editDown, true);
      el.removeEventListener('pointermove', editMove, true);
      el.removeEventListener('pointerup', editUp, true);
      el.removeEventListener('pointercancel', editUp, true);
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
      el.removeEventListener('pointerdown', stopHitDown, true);
      window.removeEventListener('pointerup', stopHitUp, true);
      window.removeEventListener('pointercancel', stopHitUp, true);
      this.restoreStopHits();
      this.map?.off('dragstart', adjusted);
    };
  }

  editPolygon(points: GeoPoint[]): void {
    this.clearShape();
    this.setDrawing(true);
    if (!points.length) return;
    this.points = [...points];
    this.closed = true;
    this.restoreShape?.();
  }

  showRegions(regions: {points: GeoPoint[]; number: number; label: string; editing: boolean}[], onSelect?: (number: number) => void): void {
    if (!this.map) return;
    this.planningRegions?.remove();
    this.planningRegions = L.layerGroup().addTo(this.map);
    for (const region of regions) {
      if (region.points.length < 3) continue;
      const label = document.createElement('span');
      const number = document.createElement('strong');
      number.className = 'lab-region-number';
      number.textContent = String(region.number);
      label.append(number, document.createTextNode(region.label));
      const open = (event: L.LeafletMouseEvent) => {
        L.DomEvent.stopPropagation(event);
        if (!this.points.length && !this.closed) onSelect?.(region.number);
      };
      const polygon = L.polygon(region.points.map(p => [p.lat, p.lng]), {
        color:'#3980ad', weight:2, interactive:!region.editing, className:'planning-region', stroke:!region.editing, fill:!region.editing,
      }).on('click', open).bindTooltip(label, {
        permanent:true, direction:'center', className:'lab-region-tooltip', interactive:!region.editing,
      }).addTo(this.planningRegions);
      polygon.getTooltip()?.on('click', open);
    }
  }

  showComparisonRegions(regions: {points: GeoPoint[]; number: number}[]): void {
    this.planningComparison?.remove();
    this.planningComparison = undefined;
    if (!this.map || !regions.length) return;
    this.planningComparison = L.layerGroup().addTo(this.map);
    for (const region of regions) {
      if (region.points.length < 3) continue;
      const label = document.createElement('span');
      const number = document.createElement('strong');
      number.className = 'lab-region-number';
      number.textContent = String(region.number);
      label.append(number, document.createTextNode('快速草稿'));
      L.polygon(region.points.map(point => [point.lat, point.lng]), {
        color: '#F16466', weight: 3, dashArray: '8 6', fill: false, interactive: false,
      }).bindTooltip(label, {permanent: true, direction: 'center', className: 'lab-region-tooltip lab-comparison-tooltip'})
        .addTo(this.planningComparison);
    }
  }

  clearComparisonRegions(): void {
    this.planningComparison?.remove();
    this.planningComparison = undefined;
  }

  clearShape(): void {
    this.closed=false;
    this.points = [];
    this.drawing?.remove();
    this.drawing = undefined;
    this.outline?.remove();
    this.outline = undefined;
    this.vertices.forEach(vertex => vertex.remove());
    this.vertices = [];
    this.hooks.onShape?.(0);
  }

  setDrawingTool(tool: 'polygon' | 'rectangle' | 'ellipse'): void {
    this.drawingTool = tool;
  }

  setDrawing(enabled: boolean): void {
    this.enabled = enabled;
    this.markers.forEach(marker => marker.getElement()?.classList.toggle('is-drawing', enabled));
    // §8.2 keeps the drawn shape when switching to the hand tool; ChrisDispatch also keeps it
    // when switching back, so a mode round-trip never loses vertices.
    if (enabled) this.map?.doubleClickZoom.disable();
    else this.map?.doubleClickZoom.enable();
    this.map?.getContainer().classList.toggle('draw-mode', enabled);
    if (!enabled && this.outline) this.outline.setLatLngs(this.points.map(p => [p.lat, p.lng] as L.LatLngTuple));
  }

  pausePanning(): () => void {
    const dragging = this.map?.dragging;
    const wasEnabled = dragging?.enabled();
    dragging?.disable();
    return () => { if (wasEnabled) dragging?.enable(); };
  }

  zoomAtPointer(event: WheelEvent): void {
    this.map?.getContainer().dispatchEvent(new WheelEvent('wheel', {
      clientX: event.clientX, clientY: event.clientY,
      deltaX: event.deltaX, deltaY: event.deltaY, deltaZ: event.deltaZ, deltaMode: event.deltaMode,
      ctrlKey: event.ctrlKey, bubbles: true, cancelable: true,
    }));
  }

  brushZoomLevel(): number | undefined {
    return this.zoomingMap ? undefined : this.map?.getZoom();
  }

  panByPointer(dx: number, dy: number): void {
    const map = this.map;
    if (!map) return;
    const el = map.getContainer();
    const bounds = el.getBoundingClientRect();
    map.panBy([-dx * el.clientWidth / bounds.width, -dy * el.clientHeight / bounds.height], {animate: false});
  }

  brushPoint(event: MouseEvent): GeoPoint | undefined {
    return this.map?.mouseEventToLatLng(event);
  }

  private brushTrace?: L.Polyline;
  private brushOrderLayer?: L.LayerGroup;
  private brushPreview: BrushMapPreview | null = null;
  private brushRemoved = new Set<number>();

  showBrushTrace(lines: GeoPoint[][]): void {
    if (!lines.length) {
      this.brushTrace?.remove();
      this.brushTrace = undefined;
    } else if (this.map) {
      this.brushTrace ??= L.polyline([], {pane:'brushTrace', color:'#c53140', weight:12, opacity:0.8, interactive:false}).addTo(this.map);
      this.brushTrace.setLatLngs(lines.map(line => line.map(p => [p.lat, p.lng] as L.LatLngTuple)));
    }
  }

  showBrushPreview(preview: BrushMapPreview | null): void {
    this.brushPreview = preview;
    const removed = new Set(preview?.removed.map(({id}) => id));
    for (const id of this.brushRemoved) {
      if (!removed.has(id)) this.markers.get(id)?.getElement()?.classList.remove('route-brush-removed');
    }
    this.brushRemoved = removed;
    for (const id of removed) this.markers.get(id)?.getElement()?.classList.add('route-brush-removed');
    this.brushOrderLayer?.clearLayers();
    if (!this.map || !preview?.rows.length) return;
    const stops = new Map(this.stops.map(stop => [stop.id, stop]));
    const layer = this.brushOrderLayer ??= L.layerGroup().addTo(this.map);
    for (const {id, position, transferred} of preview.rows) {
      const stop = stops.get(id);
      if (!stop) continue;
      L.marker([stop.lat, stop.lng], {
        pane: 'brushOrder', interactive: false, keyboard: false,
        icon: L.divIcon({
          className: 'route-brush-order',
          html: `<span class="route-brush-order-label">新 ${position}</span>${transferred ? '<span class="route-brush-transfer-symbol" role="img" aria-label="跨车移入">+</span>' : ''}`,
          iconSize: [52, 24],
          iconAnchor: [-17, 45],
        }),
      }).addTo(layer);
    }
  }

  setStops(stops: StopMarker[], rendered: () => void): void {
    cancelAnimationFrame(this.markerFrame);
    this.stops = stops;
    if (this.brushPreview) this.showBrushPreview(this.brushPreview);
    const dense = stops.filter(stop => !stop.depot).length >= 300;
    if (dense !== this.renderedDense) {
      for (const marker of this.markers.values()) marker.remove();
      this.markers.clear();
      this.renderedStops.clear();
      this.renderedDense = dense;
    }
    const pending = stops.filter(stop => !this.markers.has(stop.id) || !sameMarker(this.renderedStops.get(stop.id)!, stop));
    const nextIds = new Set(stops.map(stop => stop.id));
    for (const [id, marker] of this.markers) {
      if (!nextIds.has(id)) {
        marker.remove();
        this.markers.delete(id);
        this.renderedStops.delete(id);
      }
    }
    let offset = 0;
    const addBatch = () => {
      for (const stop of pending.slice(offset, offset + 40)) this.addStop(stop);
      offset += 40;
      if (offset < pending.length) {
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
    this.markers.get(stop.id)?.remove();
    const html = document.createElement('span');
    html.className = stop.depot ? 'map-depot' : `map-stop${stop.unassigned ? ' unassigned-marker' : ''}`;
    html.textContent = stop.depot ? '⌂' : stop.label;
    html.style.backgroundColor = stop.color;
    html.style.setProperty('--pin', stop.color);
    // 落点圆点中心对准经纬度：外框 28×36，锚点 (14,33)，圆形主体沿用优化前的 28px。
    // 外圈只描圆形主体，不缩放，选中/悬停时地理锚点不动。
    const preview = stop.preview;
    const dense = this.renderedDense;
    const Marker = dense ? PaneAnimatedMarker : L.Marker;
    const marker = new Marker([stop.lat, stop.lng], {pane: dense ? 'denseStops' : 'markerPane', icon: L.divIcon({html, className: 'dispatch-marker',
      iconSize: stop.depot ? [28, 28] : [28, 36], iconAnchor: stop.depot ? [14, 14] : [14, 33]})});
    marker.on('mousemove', () => {
      if (!this.map || this.enabled || this.draggingMap || this.zoomingMap || this.tooltipOwner === marker) return;
      this.clearStopTooltip();
      const content = document.createElement('div');
      if (preview) {
        const start = preview.tw_start == null ? '不限' : hhmm(preview.tw_start);
        const end = preview.tw_end == null ? '不限' : hhmm(preview.tw_end);
        const merchant = preview.notes2?.trim().replace(/\s+/g, ' ');
        for (const value of [`${start} – ${end}`, `货量 ${preview.load}`, merchant || '商家未填写']) {
          const row = document.createElement('div');
          row.textContent = value;
          content.append(row);
        }
      } else {
        content.textContent = stop.name;
      }
      const tooltip = this.stopTooltip ??= L.tooltip();
      tooltip.options.className = preview ? 'dispatch-stop-tooltip' : '';
      tooltip.options.offset = L.point(preview ? 16 : 0, preview ? -19 : 0);
      tooltip.getElement()?.classList.toggle('dispatch-stop-tooltip', Boolean(preview));
      this.tooltipOwner = marker;
      tooltip.setLatLng(marker.getLatLng()).setContent(content).addTo(this.map);
      if (!stop.depot) this.hooks.onStopHover?.(stop.id);
    });
    marker.on('mouseout remove', () => this.clearStopTooltip(marker));
    marker.on('click', event => {
      this.clearStopTooltip();
      if (this.enabled || stop.depot) return;
      const original = event.originalEvent as MouseEvent;
      // Ctrl/Cmd 切换选择并保留点击顺序；不触发定位，地图视野保持稳定。
      if (original.ctrlKey || original.metaKey) {
        this.onSelect([stop.id], this.selected.has(stop.id) ? 'subtract' : 'union');
        return;
      }
      const multi = original.shiftKey;
      this.onSelect([stop.id], multi ? 'union' : 'replace');
      if (!multi) this.onStopClick?.(stop.id);
    });
    marker.addTo(this.map!);
    const element = marker.getElement();
    element?.setAttribute('data-visit-id', String(stop.id));
    element?.classList.toggle('is-drawing', this.enabled);
    element?.classList.toggle('map-selected', this.selected.has(stop.id));
    element?.classList.toggle('route-brush-removed', this.brushRemoved.has(stop.id));
    this.markers.set(stop.id, marker);
    this.renderedStops.set(stop.id, stop);
    if (this.hovered === stop.id) {
      element?.classList.add('map-hovered');
      marker.setZIndexOffset(2000);
    }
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

  setHover(id: number | null): void {
    const next = this.enabled ? null : id;
    if (next === this.hovered) return;
    const previous = this.hovered == null ? undefined : this.markers.get(this.hovered);
    previous?.getElement()?.classList.remove('map-hovered');
    previous?.setZIndexOffset(0);
    this.hovered = next;
    const current = next == null ? undefined : this.markers.get(next);
    current?.getElement()?.classList.add('map-hovered');
    current?.setZIndexOffset(2000);
  }

  private candidatePreview?: L.LayerGroup;

  setCandidatePreview(points: GeoPoint[]): void {
    this.candidatePreview?.remove();
    this.candidatePreview = undefined;
    if (!this.map || points.length < 2) return;
    this.candidatePreview = L.layerGroup().addTo(this.map);
    L.polyline(points.map(point => [point.lat, point.lng]), {
      color: '#aa2020', weight: 5, dashArray: '7 5', interactive: false, pane: 'roadRoute',
    }).addTo(this.candidatePreview);
    points.slice(1, -1).forEach((point, index) => {
      L.marker([point.lat, point.lng], {
        interactive: false, keyboard: false, zIndexOffset: 2000,
        icon: L.divIcon({className: 'tac-preview-stop', html: String(index + 1), iconSize: [22, 22], iconAnchor: [11, 11]}),
      }).addTo(this.candidatePreview!);
    });
    this.fitPoints(points);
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

  /** Every driver's OSRM road polyline (default map overlay), each in its own colour. */
  setRoadOverlay(lines: {points: GeoPoint[]; color: string}[]): void {
    this.overlayLines.forEach(line => line.remove());
    this.overlayLines = [];
    if (!this.map) return;
    for (const {points, color} of lines) {
      if (points.length < 2) continue;
      this.overlayLines.push(L.polyline(points.map(p => [p.lat, p.lng] as L.LatLngTuple), {
        color, weight: 3, opacity: 0.85, interactive: false, pane: 'roadRoute',
        lineCap: 'round', lineJoin: 'round', className: 'road-overlay-line',
      }).addTo(this.map));
    }
  }

  clearRoadOverlay(): void {
    this.overlayLines.forEach(line => line.remove());
    this.overlayLines = [];
  }

  fit(): void {
    if (!this.stops.length) return;
    this.map?.invalidateSize({pan: false});
    this.map?.fitBounds(L.latLngBounds(this.stops.map(s => [s.lat, s.lng] as L.LatLngTuple)), {padding: [12, 12], maxZoom: 13, animate: false});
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
    this.clearStopTooltip();
    this.cancelBasemap?.();
    this.setCandidatePreview([]);
    cancelAnimationFrame(this.markerFrame);
    this.cleanup?.();
    this.planningComparison?.remove();
    this.resize?.disconnect();
    this.map?.remove();
  }
}
