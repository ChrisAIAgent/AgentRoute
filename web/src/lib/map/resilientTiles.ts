import L from 'leaflet';

const MAX_RETRIES = 2;
const BASE_DELAY_MS = 500;
const STALL_TIMEOUT_MS = 12000;

type TileEntry = {el: HTMLImageElement; coords: L.Coords; current?: boolean; loaded?: number; active?: boolean; retain?: boolean};
type Internal = {
  _tiles: Record<string, TileEntry>;
  _retries: Record<string, number>;
  _retryTimers: Record<string, number>;
  _watchdogs: Record<string, number>;
  _map?: L.Map;
  _tileCoordsToKey(coords: L.Coords): string;
  _setView(center: L.LatLng, zoom: number, noPrune?: boolean, noUpdate?: boolean): void;
  _isValidTile(coords: L.Coords): boolean;
  _retryStalled(key: string, coords: L.Coords): void;
};

const proto = L.TileLayer.prototype as unknown as Record<string, (...args: unknown[]) => unknown>;

/**
 * Raster basemap that keeps the previous zoom's coverage visible while new tiles
 * load, and retries a failed in-view tile up to twice with exponential backoff.
 * Leaflet's default abort-on-zoom plus mark-error-as-loaded removes fallback
 * coverage and leaves permanent gray blocks after interrupted requests.
 */
const ResilientTileLayer = L.TileLayer.extend({
  options: {
    keepBuffer: 4,
    updateWhenZooming: false,
  },

  initialize(this: Internal & L.TileLayer, url: string, options?: L.TileLayerOptions) {
    this._retries = {};
    this._retryTimers = {};
    this._watchdogs = {};
    proto.initialize.call(this, url, options);
  },

  // During the zoom animation only scale the existing levels; request the target
  // zoom at zoomend so the old coverage stays underneath until then.
  _animateZoom(this: Internal & L.TileLayer, event: L.ZoomAnimEvent) {
    this._setView(event.center, event.zoom, true, true);
  },

  _addTile(this: Internal & L.TileLayer, coords: L.Coords, container: HTMLElement) {
    proto._addTile.call(this, coords, container);
    const key = this._tileCoordsToKey(coords);
    window.clearTimeout(this._watchdogs[key]);
    this._watchdogs[key] = window.setTimeout(() => this._retryStalled(key, coords), STALL_TIMEOUT_MS);
  },

  _retryStalled(this: Internal & L.TileLayer, key: string, coords: L.Coords) {
    delete this._watchdogs[key];
    const entry = this._tiles[key];
    if (!entry || entry.loaded || !entry.current || !this._map || !this._isValidTile(coords)) return;
    const attempt = this._retries[key] ?? 0;
    if (attempt >= MAX_RETRIES) {
      delete this._retries[key];
      return proto._tileReady.call(this, coords, new Error('Tile stalled'), entry.el);
    }
    this._retries[key] = attempt + 1;
    const url = this.getTileUrl(coords);
    entry.el.src = url + (url.includes('?') ? '&' : '?') + 'retry=' + (attempt + 1);
    this._watchdogs[key] = window.setTimeout(() => this._retryStalled(key, coords), STALL_TIMEOUT_MS);
  },

  _tileReady(this: Internal & L.TileLayer, coords: L.Coords, err: Error | null, tile: HTMLImageElement) {
    const key = this._tileCoordsToKey(coords);
    window.clearTimeout(this._watchdogs[key]);
    delete this._watchdogs[key];
    const entry = this._tiles[key];
    if (err && entry && entry.current && !entry.loaded && this._isValidTile(coords)) {
      const attempt = this._retries[key] ?? 0;
      if (attempt < MAX_RETRIES) {
        this._retries[key] = attempt + 1;
        window.clearTimeout(this._retryTimers[key]);
        this._retryTimers[key] = window.setTimeout(() => {
          delete this._retryTimers[key];
          const pending = this._tiles[key];
          if (!pending || !pending.current || pending.loaded || !this._map) return;
          const url = this.getTileUrl(coords);
          pending.el.src = url + (url.includes('?') ? '&' : '?') + 'retry=' + (attempt + 1);
          this._watchdogs[key] = window.setTimeout(() => this._retryStalled(key, coords), STALL_TIMEOUT_MS);
        }, BASE_DELAY_MS * 2 ** attempt);
        return;
      }
    }
    return proto._tileReady.call(this, coords, err, tile);
  },

  _removeTile(this: Internal & L.TileLayer, key: string) {
    window.clearTimeout(this._retryTimers[key]);
    window.clearTimeout(this._watchdogs[key]);
    delete this._retryTimers[key];
    delete this._watchdogs[key];
    delete this._retries[key];
    return proto._removeTile.call(this, key);
  },

  onRemove(this: Internal & L.TileLayer, map: L.Map) {
    for (const timer of Object.values(this._retryTimers)) window.clearTimeout(timer);
    for (const timer of Object.values(this._watchdogs)) window.clearTimeout(timer);
    this._retryTimers = {};
    this._watchdogs = {};
    this._retries = {};
    return proto.onRemove.call(this, map);
  },
});

export function resilientTileLayer(url: string, options?: L.TileLayerOptions): L.TileLayer {
  return new (ResilientTileLayer as unknown as new (url: string, options?: L.TileLayerOptions) => L.TileLayer)(url, options);
}