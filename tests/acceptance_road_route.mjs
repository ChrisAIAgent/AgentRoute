// Usage: node tests/acceptance_road_route.mjs BASE DEBUG_PORT OUT MODE [PID]
// MODE = online (OSRM reachable) | offline (OSRM_URL empty / dead). PID defaults to 9 (real Montreal).
// A-stage acceptance: RR-01 cross-river road polyline + bridge screenshot, RR-02 switch two cars,
// RR-03 cross-car drag -> road refetch on the new version -> Undo restores, RR-04 offline degradation,
// RR-05 the fixed solution's solution+summary CSV are byte-identical before/after the road layer.
// Tiles are allowed here (unlike the Gate5 perf harness) so a human can recognise the bridge.
import assert from 'node:assert/strict';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';

const [base, debugPort, out, mode, pidArg] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && out && ['online', 'offline'].includes(mode), 'args: BASE DEBUG_PORT OUT online|offline [PID]');
const pid = Number(pidArg || 9);
await mkdir(out, {recursive: true});

const tabs = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
const requests = new Map(); let sequence = 0;
// Capture the PAGE's own road-route fetches (Node-side readApi is a separate client, invisible here),
// so RR-03 can prove the request fires only after the drop saves, never during the drag preview.
const roadHits = [];
socket.onmessage = ({data}) => { const m = JSON.parse(data);
  if (m.method === 'Network.requestWillBeSent') {
    const hit = (m.params?.request?.url || '').match(/\/solutions\/(\d+)\/drivers\/(\d+)\/road-route/);
    if (hit) roadHits.push({sid: +hit[1], did: +hit[2], t: Date.now()});
    return;
  }
  requests.get(m.id)?.(m); };
function cdp(method, params = {}) {
  return new Promise((ok, fail) => { const id = ++sequence;
    requests.set(id, m => { requests.delete(id); m.error ? fail(Error(JSON.stringify(m.error))) : ok(m.result); });
    socket.send(JSON.stringify({id, method, params})); });
}
await cdp('Network.enable');
async function browser(expression) {
  const v = await cdp('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (v.exceptionDetails) throw Error(v.exceptionDetails.exception?.description ?? expression);
  return v.result.value;
}
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
async function wait(fn, label, limit = 30000) {
  const end = performance.now() + limit; let last;
  while (performance.now() < end) { last = await fn(); if (last) return last; await sleep(90); }
  throw Error(`Timed out: ${label} (last=${JSON.stringify(last)})`);
}
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(20000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function sendApi(path, method, body, version) {
  const headers = {'content-type': 'application/json'}; if (version != null) headers['If-Match'] = String(version);
  const r = await fetch(base + '/api' + path, {method, headers, body: body == null ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(30000)});
  if (!r.ok) throw Error(`API ${method} ${path} -> ${r.status}: ${await r.text()}`); return r.json();
}
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
const mouse = (type, x, y, buttons = 0, clickCount = 1) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, clickCount});
async function click(x, y) { await mouse('mousePressed', x, y, 1); await sleep(30); await mouse('mouseReleased', x, y, 0); await sleep(200); }
const approach = async (from, to) => {
  await mouse('mousePressed', from.x, from.y, 1);
  await mouse('mouseMoved', from.x + 6, from.y + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', from.x + (to.x - from.x) * i / 8, from.y + (to.y - from.y) * i / 8, 1); await sleep(25); }
  await sleep(160);
};
async function drag(from, to) { await approach(from, to); await mouse('mouseReleased', to.x, to.y, 0); await sleep(500); }
const escape = async () => {
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await sleep(250);
};
async function coldLink(hash) {
  await cdp('Page.navigate', {url: 'about:blank'});
  await wait(() => browser("location.href==='about:blank'"), 'blank document');
  await cdp('Page.navigate', {url: base + '/' + hash});
  await wait(() => browser(`location.hash===${JSON.stringify(hash)}`), 'address ' + hash);
}
async function reload() {
  const hash = await browser('location.hash');
  await cdp('Page.reload', {ignoreCache: true});
  await wait(() => browser(`location.hash===${JSON.stringify(hash)}&&!!document.querySelector('.navigation')`), 'reload ' + hash);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'blocks after reload');
  await sleep(500);
}
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const orderOf = (plan, driverId) => visitIds(plan.drivers.find(d => d.id === driverId));
async function currentSolution() { const p = await readApi(`/projects/${pid}`); return readApi(`/solutions/${p.current_solution}`); }
async function showRows(ids) {
  await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');const rows=[...document.querySelectorAll('.gantt-row')];
    const want=new Set(${JSON.stringify(ids)});
    const idx=rows.map((r,i)=>want.has(+r.dataset.driverId)?i:-1).filter(i=>i>=0);
    gs.scrollTop=Math.max(0,Math.min(...idx)*45);})()`);
  await sleep(300);
  return browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    return ${JSON.stringify(ids)}.map(id=>{const r=document.querySelector('.gantt-row[data-driver-id="'+id+'"] .gantt-track');
      if(!r)return {id,visible:false};const b=r.getBoundingClientRect();
      return {id,visible:b.top>=gs.top+27&&b.bottom<=gs.bottom+1,top:b.top,bottom:b.bottom,left:b.left,width:b.width};});})()`);
}
const blockBox = (visitId, fraction = 0.5) => browser(`(()=>{const b=document.querySelector('.gantt-block[data-visit-id="${visitId}"]');if(!b)return null;
  const r=b.getBoundingClientRect(),gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
  if(r.top<gs.top+27||r.bottom>gs.bottom+1||r.left<gs.left+190)return null;
  const x=r.left+r.width*${fraction},y=r.top+r.height/2,hit=document.elementFromPoint(x,y);
  const sole=[...b.closest('.gantt-track').querySelectorAll('.gantt-block')].filter(o=>{const q=o.getBoundingClientRect();
    return x>=q.left&&x<=q.right&&y>=q.top&&y<=q.bottom;}).length;
  return {x,y,width:Math.round(r.width),left:Math.round(r.left),sole,exposed:hit===b||b.contains(hit)};})()`);
async function pickPair(route, minIndex = 1) {
  for (let k = minIndex; k < route.length; k++) {
    const box = await blockBox(route[k], 0.25);
    if (box && box.exposed && box.sole === 1 && box.width >= 8) return {a: route[k - 1], b: route[k], box, index: k};
  }
  return null;
}
const hoverState = () => browser(`(()=>{const o=document.querySelector('.drag-overlay'),l=document.querySelector('.insert-line');
  const row=document.querySelector('.gantt-row:has(.insert-line)');
  return {overlay:o?o.textContent.replace(/\\s+/g,' ').trim():null,
    line:l?{left:Math.round(l.getBoundingClientRect().left),gap:+l.dataset.gap,count:+l.dataset.count,driverId:+row.dataset.driverId}:null};})()`);
async function openMenu(driverId) {
  await showRows([driverId]);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driverId}"] .driver-menu').click()`);
  await wait(() => browser("!!document.querySelector('.route-menu')"), 'route menu for ' + driverId);
}
async function menuAction(driverId, label) {
  await openMenu(driverId);
  const ok = await browser(`[...document.querySelectorAll('.route-menu button')].some(b=>b.textContent.trim()===${JSON.stringify(label)}&&!b.disabled)`);
  assert(ok, `menu offers enabled ${label} for driver ${driverId}`);
  await browser(`[...document.querySelectorAll('.route-menu button')].find(b=>b.textContent.trim()===${JSON.stringify(label)}).click()`);
  await sleep(400);
}
const roadState = () => browser(`(()=>{const p=document.querySelector('.map-road-panel');
  const line=document.querySelector('.road-route-line');
  const pane=line?line.closest('.leaflet-pane'):null;
  return {present:!!p, header:p?.querySelector('header strong')?.textContent??null,
    rows:p?[...p.querySelectorAll('dl div')].map(d=>({k:d.querySelector('dt')?.textContent,v:d.querySelector('dd')?.textContent})):null,
    text:p?p.textContent.replace(/\\s+/g,' ').trim():null,
    offline:!!p?.querySelector('.road-offline'), error:!!p?.querySelector('.road-error'),
    loading:p?.querySelector('p[role=status]')?.textContent??null,
    lineCount:document.querySelectorAll('.road-route-line').length,
    line:line?{stroke:line.getAttribute('stroke'),paneZ:pane?getComputedStyle(pane).zIndex:null,pointer:pane?getComputedStyle(pane).pointerEvents:null,dLen:(line.getAttribute('d')||'').length}:null};})()`);
async function openRoad(driverId) {
  await browser("document.querySelector('.stop-details header button')?.click()");
  await sleep(200);
  await menuAction(driverId, '查看道路路线');
}
async function closeRoad() { await browser("document.querySelector('.map-road-panel header button')?.click()"); await sleep(300); }
async function waitRoad(driverId, sid, limit = 30000) {
  return wait(async () => {
    const st = await roadState();
    if (!st.present || st.loading) return null;
    const api = await readApi(`/solutions/${sid}/drivers/${driverId}/road-route`);
    return {st, api};
  }, 'road panel settled for driver ' + driverId, limit);
}
async function undoTo(solutionId) {
  const button = `[...document.querySelectorAll('button:enabled')].find(b=>b.textContent.trim()==='Undo')`;
  for (let i = 0; i < 16; i++) {
    const s = await currentSolution();
    if (s.id === solutionId) return s;
    await wait(() => browser(`!!${button}`), 'Undo button');
    await browser(`${button}.click()`); await sleep(500);
  }
  throw Error('could not undo back to solution ' + solutionId);
}
async function exportCsv(kind, dir) {
  await mkdir(dir, {recursive: true});
  const r = await fetch(`${base}/api/projects/${pid}/export/${kind}`, {signal: AbortSignal.timeout(20000)});
  if (!r.ok) throw Error(`export ${kind} -> ${r.status}: ${await r.text()}`);
  const buf = Buffer.from(await r.arrayBuffer());
  await writeFile(resolve(dir, kind + '.csv'), buf);
  return {bytes: buf.length, sha256: createHash('sha256').update(buf).digest('hex')};
}
const nameOf = (plan, id) => plan.drivers.flatMap(d => d.steps).find(s => s.visit_id === id)?.visit?.name ?? String(id);

const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
const result = {passed: false, mode, pid, stage: 'init', crossRiver: null, switchCars: null, drag: null, offline: null, csv: null};
try {
  await cdp('Page.enable'); await cdp('Network.enable'); await cdp('Page.bringToFront');
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1280, height: 800, deviceScaleFactor: 1, mobile: false});
  await coldLink(`#/p/${pid}/plan`);
  await browser("localStorage.removeItem('chrisdispatch.scenes');localStorage.setItem('chrisdispatch.hideEmpty','0');true");
  await reload();
  await wait(() => browser("document.querySelectorAll('.map-stop').length>1"), 'markers painted');
  await sleep(1200); // let tiles settle for the screenshot

  const solved = await currentSolution();
  result.project = {id: pid, solutionId: solved.id, version: solved.version_no, drivers: solved.drivers.length};
  // CSV before any road interaction (the fixed solution under review).
  const beforeDir = resolve(out, 'export-before');
  const csvBefore = {solution: await exportCsv('solution', beforeDir), summary: await exportCsv('summary', beforeDir)};

  // Identify the cross-river driver: most South-Shore stops (lng>-73.50, lat<45.52) with island stops too.
  const scored = solved.drivers.map(d => {
    const vs = d.steps.filter(s => s.visit?.lat != null).map(s => s.visit);
    const south = vs.filter(v => v.lng > -73.50 && v.lat < 45.52).length;
    const north = vs.length - south;
    return {id: d.id, name: d.name, stops: vs.length, south, north, locked: d.locked, placeholder: d.is_placeholder};
  }).filter(d => !d.placeholder);
  const cross = scored.filter(d => d.south >= 3 && d.north >= 1).sort((a, b) => b.south - a.south)[0]
    ?? scored.sort((a, b) => b.stops - a.stops)[0];
  assert(cross && cross.stops >= 3, 'a loaded cross-river driver exists');
  result.stage = 'cross-river';

  // ===== RR-01 open the cross-river road route =====
  await openRoad(cross.id);
  const settled = await waitRoad(cross.id, solved.id);
  const {st, api} = settled;
  assert.equal(api.solution_id, solved.id, 'road result belongs to the current solution');
  assert.equal(api.version_no, solved.version_no, 'road result records the current version');
  assert.deepEqual(api.order, orderOf(solved, cross.id), 'road order matches the saved stop order');
  assert(st.header.includes(cross.name), `panel names the driver: ${st.header}`);
  assert.equal(st.lineCount, mode === 'online' ? 1 : 0, 'one road polyline online, none offline');
  if (mode === 'online') {
    assert.equal(api.status, 'ok', `OSRM returned a route: ${api.status} ${api.reason}`);
    assert.equal(api.source, 'osrm');
    assert(api.geometry && api.geometry.coordinates.length > 10, 'a full road geometry came back');
    assert(api.road_km > 0 && api.base_drive_min > 0, 'road km and base drive minutes are positive');
    assert(st.line && st.line.stroke && st.line.dLen > 100, `the road polyline is rendered: ${JSON.stringify(st.line)}`);
    assert.equal(st.line.paneZ, '450', 'road pane sits above straight routes (400), below pins (600)');
    assert.equal(st.line.pointer, 'none', 'road pane does not swallow stop clicks');
    assert(st.rows.some(r => r.k === '路网预计里程') && st.rows.some(r => r.k === '当前方案里程'), 'panel labels both mileages');
    const roadRow = st.rows.find(r => r.k === '路网预计里程');
    assert.equal(roadRow.v, `${api.road_km.toFixed(2)} km`, 'panel road km matches the API');
    const planRow = st.rows.find(r => r.k === '当前方案里程');
    assert.equal(planRow.v, `${api.plan_distance_km.toFixed(2)} km`, 'panel plan km matches the geometric contract');
    assert(st.text.includes('OSRM'), 'panel states the OSRM source');
    // Fit the whole cross-river route, then zoom into the depot bridge crossing for a recognisable shot.
    await snapshot('01-cross-river-full');
    const depot = await browser(`(()=>{const m=document.querySelector('.map-depot');if(!m)return null;const r=m.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()`);
    if (depot) {
      for (let i = 0; i < 3; i++) { await cdp('Input.dispatchMouseEvent', {type: 'mouseWheel', x: Math.round(depot.x), y: Math.round(depot.y), deltaX: 0, deltaY: -120}); await sleep(280); }
      // Leaflet ignores drags while the wheel-zoom animation settles; without this the pan is dropped.
      await sleep(1500);
      // The timeline map pane is ~180px tall and crops the bridge deck. 圈选 (lasso) mode collapses
      // the gantt and gives the map full height - a real product state - so the whole crossing fits.
      const lasso = () => browser(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>['圈选','停止圈选'].includes(b.textContent.trim()));if(!b)return false;b.click();return true;})()`);
      // The split default now sizes the gantt to six rows, so the normal map pane is taller than the
      // old ~180px. "Restored" must mean back to the pre-lasso split height, not a fixed pixel proxy.
      const preLassoH = await browser(`document.querySelector('.leaflet-container').getBoundingClientRect().height`);
      assert.equal(await lasso(), true, 'lasso toggle present');
      await sleep(600);
      // Raster tiles load async after a zoom/pan; capturing too early yields scaled-up blurry tiles
      // where the bridge is unrecognisable. Wait until every Leaflet tile img has decoded.
      await wait(() => browser(`(()=>{const t=[...document.querySelectorAll('img.leaflet-tile')];return t.length>0&&t.every(i=>i.classList.contains('leaflet-tile-loaded')||(i.complete&&i.naturalWidth>0));})()`), 'bridge tiles decoded', 12000).catch(() => {});
      await sleep(700);
      await snapshot('02-bridge-closeup');
      await lasso();
      await sleep(600);
      const postLassoH = await browser(`document.querySelector('.leaflet-container').getBoundingClientRect().height`);
      assert(Math.abs(postLassoH - preLassoH) <= 2, `gantt restored to the pre-lasso split height after bridge close-up (pre=${preLassoH} post=${postLassoH})`);
      assert.equal(await browser(`document.querySelectorAll('.gantt-row').length > 0`), true, 'gantt rows visible again after lasso off');
    }
    await saveJson('01-cross-river.json', {driver: cross, api: {status: api.status, road_km: api.road_km, base_drive_min: api.base_drive_min, plan_distance_km: api.plan_distance_km, order: api.order, geometryPoints: api.geometry.coordinates.length, depot: api.depot, endpoint: api.endpoint, waypoints: api.waypoints}, panel: st});
    result.crossRiver = {driver: cross.id, name: cross.name, stops: cross.stops, south: cross.south, roadKm: api.road_km, planKm: api.plan_distance_km, baseDriveMin: api.base_drive_min, geometryPoints: api.geometry.coordinates.length, paneZ: st.line.paneZ, bridgeShot: !!depot};
    console.log('CROSS-RIVER OK', JSON.stringify({driver: cross.id, roadKm: api.road_km.toFixed(2), planKm: api.plan_distance_km.toFixed(2), points: api.geometry.coordinates.length}));
  } else {
    // ===== RR-04 offline degradation: no road line, labelled source, straight示意 routes survive =====
    assert.equal(api.status, 'offline', `offline mode degrades: ${api.status}`);
    assert.equal(api.source, 'offline');
    assert.equal(api.geometry, null);
    assert(st.offline, 'panel shows the offline notice');
    assert(st.text.includes('离线') && st.text.includes('站序示意线'), 'offline panel explains the fallback');
    assert.equal(st.lineCount, 0, 'no road polyline when offline');
    assert.equal(await browser("!!document.querySelector('.leaflet-overlay-pane canvas')"), true, 'the straight示意 route canvas still renders');
    assert.equal(await browser("document.querySelectorAll('.map-stop').length>1"), true, 'stops still render offline');
    assert.deepEqual(api.order, orderOf(solved, cross.id), 'offline still reports the saved order');
    await snapshot('04-offline');
    await saveJson('04-offline.json', {driver: cross, api: {status: api.status, source: api.source, reason: api.reason, order: api.order}, panel: st});
    result.offline = {driver: cross.id, status: api.status, reason: api.reason, roadLine: st.lineCount,示意Canvas: true, orderPreserved: true};
    console.log('OFFLINE OK', JSON.stringify({driver: cross.id, reason: api.reason}));
  }
  await closeRoad();
  assert.equal((await roadState()).present, false, 'closing removes the road panel');
  assert.equal(await browser("document.querySelectorAll('.road-route-line').length"), 0, 'closing clears the road polyline');

  // ===== RR-02 switch between two cars: only the current driver's road shows =====
  result.stage = 'switch-cars';
  const unlocked = scored.filter(d => !d.locked && d.stops >= 3 && d.id !== cross.id);
  const carA = unlocked[0], carB = unlocked[1];
  assert(carA && carB, 'two unlocked loaded cars exist to switch between');
  await openRoad(carA.id);
  const a = await waitRoad(carA.id, solved.id);
  assert(a.st.header.includes(carA.name), 'panel names car A');
  assert.deepEqual(a.api.order, orderOf(solved, carA.id), 'car A road order matches');
  const aStroke = a.st.line?.stroke;
  await openRoad(carB.id); // switching driver without closing first
  const b = await waitRoad(carB.id, solved.id);
  assert(b.st.header.includes(carB.name), 'panel switches to car B');
  assert.deepEqual(b.api.order, orderOf(solved, carB.id), 'car B road order matches');
  assert.equal(b.st.lineCount, mode === 'online' ? 1 : 0, 'one road line online, none offline, after switching');
  if (mode === 'online') {
    assert.equal(b.api.status, 'ok');
    assert.notEqual(b.api.road_km, a.api.road_km, 'the two cars have different road mileage');
  }
  await snapshot('03-switch-car-b');
  await saveJson('03-switch.json', {carA: {id: carA.id, name: carA.name, order: a.api.order, roadKm: a.api.road_km, stroke: aStroke}, carB: {id: carB.id, name: carB.name, order: b.api.order, roadKm: b.api.road_km, stroke: b.st.line?.stroke}});
  result.switchCars = {a: carA.id, b: carB.id, aName: carA.name, bName: carB.name, singleLine: true, ordersMatch: true};
  console.log('SWITCH OK', JSON.stringify({a: carA.id, b: carB.id}));

  // ===== RR-03 cross-car drag: road refetches on the new version, Undo restores =====
  result.stage = 'drag';
  // Keep car B's road panel open, then drag one stop from car A into car B.
  const bOrderBefore = orderOf(solved, carB.id);
  const aOrderBefore = orderOf(solved, carA.id);
  const rows = await showRows([carA.id, carB.id]);
  let dragPlan = null;
  if (rows.every(r => r.visible)) {
    const pair = await pickPair(bOrderBefore, 1);
    if (pair) {
      for (const moving of aOrderBefore) {
        const box = await blockBox(moving, 0.5);
        if (box && box.exposed && box.sole === 1) { dragPlan = {moving, pair, box}; break; }
      }
    }
  }
  if (dragPlan) {
    const {moving, pair, box} = dragPlan;
    const expected = [...bOrderBefore.slice(0, pair.index), moving, ...bOrderBefore.slice(pair.index)];
    const hitsBefore = roadHits.length;
    await approach(box, pair.box);
    const preview = await hoverState();
    await snapshot('05-drag-preview');
    assert.equal(preview.line?.driverId, carB.id, 'the insertion line is on car B');
    // During the drag activeId!=null hides the road panel; the straight preview stands in and NO road request fires.
    assert.equal((await roadState()).present, false, 'road panel hidden while dragging (straight preview only)');
    assert.equal(roadHits.length, hitsBefore, 'no road request during the drag preview');
    await mouse('mouseReleased', pair.box.x, pair.box.y, 0); await sleep(600);
    const after = await wait(async () => { const s = await currentSolution(); return s.id !== solved.id ? s : null; }, 'a new version after the drag');
    // No reload: clear() restores activeId=null and the open panel auto-refetches when solution.id changes.
    const newHit = await wait(() => roadHits.slice(hitsBefore).find(h => h.sid === after.id && h.did === carB.id) || null, 'a road request for the new version after the drop saves');
    assert.deepEqual(orderOf(after, carB.id), expected, 'the drag lands A -> X -> B on car B');
    assert.deepEqual(orderOf(after, carA.id), aOrderBefore.filter(id => id !== moving), 'car A lost only X');
    const refetched = await waitRoad(carB.id, after.id);
    assert.equal(refetched.api.solution_id, after.id, 'road refetched to the new solution version');
    assert.deepEqual(refetched.api.order, expected, 'road order matches the dragged stop order');
    assert(refetched.st.header.includes(carB.name), 'panel still names car B after the drag');
    if (mode === 'online') {
      const planRow = refetched.st.rows?.find(r => r.k === '当前方案里程');
      assert.equal(planRow?.v, refetched.api.plan_distance_km.toFixed(2) + ' km', 'panel plan mileage matches the new version');
    }
    await snapshot('06-drag-road-refetched');
    await saveJson('06-drag.json', {moving, from: carA.id, to: carB.id, expected, actual: orderOf(after, carB.id), preview, version: after.version_no, roadOrder: refetched.api.order, roadRequestAfterSave: newHit});
    // Undo restores the original version and the road panel follows it back, again without a reload.
    const hitsBeforeUndo = roadHits.length;
    const restored = await undoTo(solved.id);
    await wait(() => roadHits.slice(hitsBeforeUndo).find(h => h.sid === solved.id && h.did === carB.id) || null, 'a road request back to the original version after Undo');
    assert.deepEqual(orderOf(restored, carB.id), bOrderBefore, 'Undo restores car B order');
    assert.deepEqual(orderOf(restored, carA.id), aOrderBefore, 'Undo restores car A order');
    const undoRoad = await waitRoad(carB.id, restored.id);
    assert.equal(undoRoad.api.solution_id, solved.id, 'road follows Undo back to the original version');
    assert.deepEqual(undoRoad.api.order, bOrderBefore, 'road order restored after Undo');
    result.drag = {moving, from: carA.id, to: carB.id, firstHit: true, refetchedVersion: after.version_no, roadFollowsVersion: true, undoRestored: true, previewOverlay: preview.overlay, requestAfterSave: true, noRequestDuringDrag: true};
    console.log('DRAG OK', JSON.stringify({moving, to: carB.id, version: after.version_no, undo: true}));
  } else {
    // No exposed drag geometry in this viewport: fall back to the same PATCH the drag issues on drop.
    // An external PATCH does not update React state, so reload + re-open the panel to read the new version.
    const moving = aOrderBefore[0];
    const info = await readApi(`/projects/${pid}`);
    await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH', {moves: [{visit_id: moving, driver_id: carB.id, position: 1}], optimize: false}, info.version);
    await reload();
    const afterRead = await currentSolution();
    assert(orderOf(afterRead, carB.id).includes(moving), 'the cross-car move landed');
    await openRoad(carB.id);
    const refetched = await waitRoad(carB.id, afterRead.id);
    assert.equal(refetched.api.solution_id, afterRead.id, 'road refetched to the new version');
    assert(refetched.api.order.includes(moving), 'road order includes the moved stop');
    await undoTo(solved.id);
    await reload();
    await openRoad(carB.id);
    const undoRoad = await waitRoad(carB.id, (await currentSolution()).id);
    assert.deepEqual(undoRoad.api.order, bOrderBefore, 'road order restored after Undo');
    result.drag = {moving, from: carA.id, to: carB.id, via: 'PATCH', refetchedVersion: afterRead.version_no, roadFollowsVersion: true, undoRestored: true};
    console.log('DRAG (PATCH fallback) OK', JSON.stringify({moving, to: carB.id}));
  }
  await closeRoad();

  // ===== RR-05 the fixed solution CSV is byte-identical before/after the road layer =====
  result.stage = 'csv';
  const finalPlan = await undoTo(solved.id);
  await reload();
  assert.equal((await currentSolution()).id, solved.id, 'back on the fixed solution before the after-export');
  const afterDir = resolve(out, 'export-after');
  const csvAfter = {solution: await exportCsv('solution', afterDir), summary: await exportCsv('summary', afterDir)};
  const solBefore = await readFile(resolve(beforeDir, 'solution.csv'));
  const solAfter = await readFile(resolve(afterDir, 'solution.csv'));
  const sumBefore = await readFile(resolve(beforeDir, 'summary.csv'));
  const sumAfter = await readFile(resolve(afterDir, 'summary.csv'));
  assert(solBefore.equals(solAfter), 'solution CSV is byte-identical before/after the road layer');
  assert(sumBefore.equals(sumAfter), 'summary CSV is byte-identical before/after the road layer');
  assert.equal(csvBefore.solution.sha256, csvAfter.solution.sha256);
  assert.equal(csvBefore.summary.sha256, csvAfter.summary.sha256);
  await saveJson('07-csv.json', {before: csvBefore, after: csvAfter, identical: true});
  result.csv = {solution: csvBefore.solution, summary: csvBefore.summary, byteIdentical: true};
  console.log('CSV OK', JSON.stringify({solution: `${csvBefore.solution.bytes}B`, summary: `${csvBefore.summary.bytes}B`, identical: true}));

  result.passed = true; result.stage = 'done';
} catch (failure) {
  result.passed = false;
  result.error = {stage: result.stage, message: String(failure?.message || failure), stack: failure?.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at', result.stage, ':', result.error.message);
} finally {
  await saveJson('result.json', result);
  socket.close();
}
if (!result.passed) process.exitCode = 1;
console.log('RESULT', JSON.stringify({passed: result.passed, mode, stage: result.stage, error: result.error?.message,
  crossRiver: result.crossRiver, switchCars: result.switchCars, drag: result.drag, offline: result.offline, csv: result.csv}));