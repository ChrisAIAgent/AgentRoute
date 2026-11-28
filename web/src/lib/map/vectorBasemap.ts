import { maplibreGL } from '@maplibre/maplibre-gl-leaflet';
import { setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';

setWorkerUrl(workerUrl);

export function vectorLayer(style: 'bright' | 'positron') {
  return maplibreGL({
    style: 'https://tiles.openfreemap.org/styles/' + style,
    attributionControl: {customAttribution: '<a href="https://openfreemap.org/">OpenFreeMap</a> · OpenMapTiles · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'},
  });
}
