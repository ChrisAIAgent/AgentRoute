import { maplibreGL } from '@maplibre/maplibre-gl-leaflet';
import { setWorkerUrl, type StyleSpecification } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';

setWorkerUrl(workerUrl);

const styles = 'https://tiles.openfreemap.org/styles/';
let mtlStyle: Promise<StyleSpecification> | undefined;

async function loadMtlStyle(): Promise<StyleSpecification> {
  const response = await fetch(styles + 'bright');
  if (!response.ok) throw new Error('无法加载 MTL 圈选底图样式');
  const style: StyleSpecification = await response.json();
  const land = new Map([['park', '#c6e1b6'], ['landcover', '#d0e5c1'], ['landuse', '#e9ece9']]);
  for (const layer of style.layers) {
    const source = 'source-layer' in layer ? layer['source-layer'] ?? '' : '';
    const id = layer.id;
    if (layer.type === 'background') (layer.paint ??= {})['background-color'] = '#f4f4f1';
    if (layer.type === 'fill') {
      const color = source === 'water' ? '#8acee0' : land.get(source);
      if (color) (layer.paint ??= {})['fill-color'] = color;
      if (source === 'building') layer.minzoom = Math.max(layer.minzoom ?? 0, 17);
    }
    if (layer.type === 'symbol') {
      if (source === 'poi') (layer.layout ??= {}).visibility = 'none';
      if (id === 'highway-name-minor') layer.minzoom = 14.5;
    }
    if (layer.type !== 'line') continue;
    if (source === 'waterway') (layer.paint ??= {})['line-color'] = '#79bfd1';
    if (source !== 'transportation' || !/^(highway|bridge|tunnel)-/.test(id) || /railway|path/.test(id)) continue;
    const major = /motorway|trunk/.test(id);
    (layer.paint ??= {})['line-color'] = id.endsWith('-casing')
      ? (major ? '#637e93' : '#adbcc4')
      : (major ? '#91a8b9' : /primary|secondary/.test(id) ? '#c3ced4' : '#e9edef');
    if (/-(minor|service-track)(-|$)/.test(id)) layer.minzoom = Math.max(layer.minzoom ?? 0, 13);
  }
  return style;
}

export async function vectorLayer(style: 'bright' | 'positron' | 'mtl') {
  if (style === 'mtl') {
    mtlStyle ??= loadMtlStyle().catch(error => {
      mtlStyle = undefined;
      throw error;
    });
  }
  return maplibreGL({
    style: style === 'mtl' ? await mtlStyle : styles + style,
    attributionControl: {customAttribution: '<a href="https://openfreemap.org/">OpenFreeMap</a> · OpenMapTiles · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'},
  });
}
