// Usage: node tests/acceptance_daily.mjs BASE DEBUG_PORT LOAD_DIR OUT
// Gate 5 daily dispatch acceptance: fresh draft -> lasso -> Assign (single-vehicle
// reorder, optimize checkbox) -> distribute all stops -> refresh -> export.
// Skips global optimization entirely (never presses Reoptimize, never calls /solve).
// Reuses the CDP paradigm from tests/acceptance_gate5.mjs. Read-only against app/web.
import assert from 'node:assert/strict';
import {mkdir, readFile, readdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const [base, debugPort, load, out] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && load && out, 'args: BASE DEBUG_PORT LOAD_DIR OUT');
await mkdir(out, {recursive: true});

// ---- CDP plumbing (mirrors acceptance_gate5.mjs) ----
const tabs = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
const requests = new Map();
const listeners = new Map();
let sequence = 0;
socket.onmessage = ({data}) => {
  const message = JSON.parse(data);
  requests.get(message.id)?.(message);
  listeners.get(message.method)?.(message.params);
};
function cdp(method, params = {}) {
  return new Promise((ok, fail) => {
    const id = ++sequence;
    requests.set(id, message => {
      requests.delete(id);
      if (message.error) fail(Error(JSON.stringify(message.error)));
      else ok(message.result);
    });
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function browser(expression) {
  const value = await cdp('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (value.exceptionDetails) throw Error(value.exceptionDetails.exception?.description ?? expression);
  return value.result.value;
}
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
async function wait(fn, label, limit = 15000) {
  const end = performance.now() + limit;
  let last;
  while (performance.now() < end) {
    last = await fn();
    if (last) return last;
    await sleep(80);
  }
  throw Error(`Timed out: ${label} (last=${JSON.stringify(last)})`);
}
const button = label => `[...document.querySelectorAll('button:enabled')].find(b=>b.textContent.trim()===${JSON.stringify(label)})`;
async function press(label) {
  await wait(() => browser(`!!${button(label)}`), 'button ' + label);
  await browser(`${button(label)}.click()`);
}
async function snapshot(name) {
  const shot = await cdp('Page.captureScreenshot', {format: 'png'});
  await writeFile(resolve(out, name + '.png'), Buffer.from(shot.data, 'base64'));
}
async function readApi(path) {
  const response = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(10000)});
  if (!response.ok) throw Error(`API ${path} -> ${response.status}: ${await response.text()}`);
  return response.json();
}
async function saveJson(name, data) {
  await writeFile(resolve(out, name), JSON.stringify(data, null, 2));
}
async function upload(kind, path) {
  await press('Upload');
  await wait(() => browser("!!document.querySelector('input[type=file]')"), 'upload input');
  await browser(`(()=>{const field=document.querySelector('.actions select');field.value='${kind}';field.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const {root} = await cdp('DOM.getDocument');
  const {nodeId} = await cdp('DOM.querySelector', {nodeId: root.nodeId, selector: 'input[type=file]'});
  await cdp('DOM.setFileInputFiles', {nodeId, files: [resolve(path)]});
  await press('确认入库');
}
async function create(name, dir, visits, drivers) {
  await cdp('Page.navigate', {url: base});
  await press('Create');
  await browser(`(()=>{const f=document.querySelector('.project-form');f.querySelector('[name=name]').value='${name}';f.querySelector('[name=date]').value='2026-11-17';f.requestSubmit()})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project page');
  await upload('drivers', resolve(dir, 'drivers.xlsx'));
  await wait(() => browser("document.querySelectorAll('tbody>tr').length===" + drivers), 'driver rows');
  await upload('visits', resolve(dir, 'stops.xlsx'));
  await wait(() => browser("!!document.querySelector('input[aria-label=\"Search stops\"]')"), 'stop list after import');
  const project = await wait(async () => (await readApi('/projects')).items.find(p =>
    p.name === name && p.visit_count === visits && p.driver_count === drivers), 'imported counts');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===" + drivers), 'draft timeline');
  return project;
}

// ---- RFC4180 CSV parser (handles quoted commas / embedded CRLF) ----
function parseCSV(text) {
  const rows = []; let row = []; let field = ''; let inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQuotes) {
      if (c === '"') { if (text[i + 1] === '"') { field += '"'; i++; } else inQuotes = false; }
      else field += c;
    } else if (c === '"') inQuotes = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\r') { /* ignore */ }
    else if (c === '\n') { row.push(field); rows.push(row); row = []; field = ''; }
    else field += c;
  }
  if (field.length > 0 || row.length > 0) { row.push(field); rows.push(row); }
  return rows;
}

// ---- solution helpers ----
const visitIds = driver => driver.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const routeSig = driver => driver.steps.map(s => s.visit_id);
// route fields that must be preserved for untouched drivers (row identity id/solution_id naturally changes per version)
const ROUTE_FIELDS = ['visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load', 'duration_min', 'distance_km'];
const routeFields = driver => driver.steps.map(s => Object.fromEntries(ROUTE_FIELDS.map(f => [f, s[f]])));
function partition(plan) {
  const assigned = plan.drivers.flatMap(d => visitIds(d));
  const unserved = plan.unserved.map(u => u.visit_id);
  return {assigned, unserved, all: [...assigned, ...unserved]};
}
const sortedNum = a => [...a].sort((x, y) => x - y);
function otherRoutesUnchanged(before, after, targetId) {
  const bMap = new Map(before.drivers.map(d => [d.id, d]));
  const changed = [];
  for (const d of after.drivers) {
    if (d.id === targetId) continue;
    const b = bMap.get(d.id);
    if (!b || JSON.stringify(routeSig(d)) !== JSON.stringify(routeSig(b))) changed.push(d.id);
  }
  return changed;
}
function fullStepsEqual(before, after, targetId) {
  const bMap = new Map(before.drivers.map(d => [d.id, d]));
  for (const d of after.drivers) {
    if (d.id === targetId) continue;
    const b = bMap.get(d.id);
    if (!b || JSON.stringify(routeFields(d)) !== JSON.stringify(routeFields(b))) return false;
  }
  return true;
}

// ---- map helpers ----
// Use the marker host (.dispatch-marker) rect center: it equals the Leaflet geo anchor
// (iconAnchor = iconSize/2), so screen sorting matches selectPolygon's geo containment.
async function readMarkers() {
  return browser(`(()=>[...document.querySelectorAll('.map-stop')].map(e=>{
    const host=e.closest('[data-visit-id]');const r=host.getBoundingClientRect();
    return {id:+host.dataset.visitId,x:r.x+r.width/2,y:r.y+r.height/2,unserved:e.classList.contains('unassigned-marker')};
  }))()`);
}
async function mapRect() {
  return browser(`(()=>{const r=document.querySelector('.map-canvas').getBoundingClientRect();
    return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};})()`);
}
async function selectedIds() {
  return browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)");
}
async function ensureDrawing() {
  const pressed = await browser("document.querySelector('.map-tools button').getAttribute('aria-pressed')");
  if (pressed !== 'true') await browser("document.querySelector('.map-tools button').click()");
  await wait(() => browser("document.querySelector('.map-tools button').getAttribute('aria-pressed')==='true'"), 'drawing on');
  await settleMap();
}
// Entering draw mode expands the map half and may re-fit an untouched view, so marker
// geometry is only trustworthy once two consecutive reads agree.
async function settleMap(limit = 4000) {
  const end = performance.now() + limit;
  let previous = null;
  while (performance.now() < end) {
    const current = JSON.stringify(await readMarkers());
    if (current === previous) return;
    previous = current;
    await sleep(140);
  }
}
async function clearSelection() {
  await browser(`(()=>{const b=[...document.querySelectorAll('.map-selection-panel button')].find(x=>x.textContent.trim()==='清空选择');if(b)b.click();})()`);
  await sleep(120);
}
async function drawRectangle(x1, y1, x2, y2) {
  const corners = [[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]];
  for (const [x, y] of corners) {
    await cdp('Input.dispatchMouseEvent', {type: 'mousePressed', button: 'left', clickCount: 1, x: Math.round(x), y: Math.round(y), buttons: 1});
    await cdp('Input.dispatchMouseEvent', {type: 'mouseReleased', button: 'left', clickCount: 1, x: Math.round(x), y: Math.round(y), buttons: 0});
    await sleep(45);
  }
  await sleep(220);
}

// Adaptive lasso: select a leftmost chunk of UNSERVED stops, never assigned ones.
// Stops overlap to sub-pixel, so boundaries snap to screen-safe gaps (>=2.5px) and
// the actually-selected set is returned (verified unserved-only). Guarantees progress.
async function selectChunk(targetCount) {
  let xLeftFloor = null;     // raised if an assigned stop leaks into the selection
  let takeAll = false;       // widen to all remaining unserved if a chunk comes back empty
  let lastBox = null, lastSel = [];
  for (let attempt = 0; attempt < 5; attempt++) {
    await ensureDrawing();
    const markers = await readMarkers();
    const rect = await mapRect();
    const unserved = markers.filter(m => m.unserved).sort((a, b) => a.x - b.x || a.id - b.id);
    const assigned = markers.filter(m => !m.unserved);
    if (!unserved.length) return {ids: [], box: lastBox, attempts: attempt};
    const maxAX = assigned.length ? Math.max(...assigned.map(m => m.x)) : null;
    const minUX = unserved[0].x;
    let xLeft = maxAX == null ? rect.left + 2 : (maxAX + minUX) / 2;
    if (xLeftFloor != null) xLeft = Math.max(xLeft, xLeftFloor);
    let cut = Math.min(Math.max(1, targetCount), unserved.length);
    while (cut < unserved.length && unserved[cut].x === unserved[cut - 1].x) cut++;
    if (!takeAll && cut < unserved.length && (unserved[cut].x - unserved[cut - 1].x) < 2.5) {
      let safe = -1;
      for (let k = cut; k < unserved.length; k++) if (unserved[k].x - unserved[k - 1].x >= 2.5) { safe = k; break; }
      cut = safe > 0 ? safe : unserved.length;
    }
    if (takeAll) cut = unserved.length;
    const xRight = cut < unserved.length ? (unserved[cut - 1].x + unserved[cut].x) / 2 : rect.right - 2;
    const allY = markers.map(m => m.y);
    const yTop = Math.max(rect.top + 2, Math.min(...allY) - 25);
    const yBottom = Math.min(rect.bottom - 2, Math.max(...allY) + 25);
    lastBox = {xLeft, yTop, xRight, yBottom, cut, attempt};
    await ensureDrawing();
    await clearSelection();
    await drawRectangle(xLeft, yTop, xRight, yBottom);
    const sel = await wait(async () => { const ids = await selectedIds(); return ids.length ? ids : null; }, 'lasso selection', 5000).catch(() => []);
    lastSel = sel;
    const unservedSet = new Set(unserved.map(m => m.id));
    const leaked = sel.filter(id => !unservedSet.has(id));
    if (sel.length && !leaked.length) return {ids: sel, box: lastBox, attempts: attempt + 1};
    if (leaked.length) {
      const leakX = Math.max(...markers.filter(m => leaked.includes(m.id)).map(m => m.x));
      xLeftFloor = leakX + 2;          // push left edge past the leaked assigned stop
    } else {
      takeAll = true;                   // empty chunk -> grab all remaining unserved
    }
  }
  throw Error(`lasso could not isolate unserved chunk; lastSel=${JSON.stringify(sortedNum(lastSel))} box=${JSON.stringify(lastBox)}`);
}

// ---- gantt drag (cross-car reassignment) ----
const mouse = (type, x, y, buttons = 0) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, clickCount: 1});
async function drag(fromX, fromY, toX, toY) {
  await mouse('mousePressed', fromX, fromY, 1);
  await mouse('mouseMoved', fromX + 6, fromY + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', fromX + (toX - fromX) * i / 8, fromY + (toY - fromY) * i / 8, 1); await sleep(25); }
  await sleep(120); await mouse('mouseReleased', toX, toY, 0); await sleep(300);
}
async function planNow() {
  const p = await readApi(`/projects/${projectId}`);
  return readApi(`/solutions/${p.current_solution}`);
}

// ---- assign via UI (single-vehicle reorder when optimize checked) ----
let projectId, currentSolutionId;
async function assignBatch(targetId, batchIds, prevPlan, meta) {
  // all selected stops must currently be unserved (so no source driver is touched)
  const beforeUnserved = new Set(prevPlan.unserved.map(u => u.visit_id));
  for (const id of batchIds) assert(beforeUnserved.has(id), `stop ${id} not unserved before assign`);
  await browser("document.querySelector('.assign-driver-trigger').click()");
  const choices = await wait(() => browser(`(()=>{
    const list=document.querySelector('.assign-driver-list');
    return list && [...list.querySelectorAll('[role=option]')].map(row=>({
      id:+row.dataset.driverId, name:row.querySelector('.assign-driver-name').textContent,
      load:+row.querySelector('.assign-driver-load').textContent,
      color:getComputedStyle(row.querySelector('.driver-dot')).backgroundColor,
    }));
  })()`), 'driver picker options');
  assert.deepEqual(choices.map(({color, ...driver}) => driver), prevPlan.drivers.map(d => ({id:d.id, name:d.name, load:d.total_load})));
  assert(new Set(choices.map(d => d.color)).size > 1, 'picker uses distinct route colors');
  if (prevPlan.unserved.length === 79) {
    await snapshot('01-driver-picker');
    for (const type of ['keyDown', 'keyUp']) await cdp('Input.dispatchKeyEvent', {type, key:'Escape', code:'Escape', windowsVirtualKeyCode:27});
    await wait(() => browser("!document.querySelector('.assign-driver-list') && !!document.querySelector('.lasso-mode')"), 'Escape closes picker before lasso');
    await browser("document.querySelector('.assign-driver-trigger').click()");
  }
  const point = await browser(`(()=>{
    const row=document.querySelector('.assign-driver-option[data-driver-id="${targetId}"]');
    row.scrollIntoView({block:'nearest'});
    const rect=row.getBoundingClientRect();
    return {x:rect.left+rect.width/2,y:rect.top+rect.height/2};
  })()`);
  await mouse('mousePressed', point.x, point.y, 1);
  await mouse('mouseReleased', point.x, point.y);
  await browser(`(()=>{const cb=document.querySelector('.map-selection-panel input[type=checkbox]');if(cb&&!cb.checked)cb.click();})()`);
  const optimizeChecked = await browser("document.querySelector('.map-selection-panel input[type=checkbox]').checked");
  assert.equal(optimizeChecked, true, 'optimize checkbox must be checked');
  await wait(() => browser(`!!${button('Assign')}`), 'Assign enabled');
  const prevSolutionId = prevPlan.id;
  await press('Assign');
  const after = await wait(async () => {
    const p = await readApi(`/projects/${projectId}`);
    if (p.current_solution !== prevSolutionId) return readApi(`/solutions/${p.current_solution}`);
  }, 'assigned solution', 30000);
  currentSolutionId = after.id;
  await wait(() => browser(`document.querySelectorAll('.map-stop.unassigned-marker').length===${after.unserved.length}`), 'map after assign', 20000);
  await wait(() => browser("!document.querySelector('.lasso-mode,.lasso-shape,.lasso-outline,.map-selected') && !!document.querySelector('.gantt-scroll')"), 'Assign restores timeline and clears selection');
  return {after, optimizeChecked, meta};
}

// ---- main ----
const result = {passed: false, stage: 'init', defects: [], batches: []};
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
const projectName = 'Gate5 Daily ' + stamp;
try {
  await cdp('Page.enable');
  await cdp('Network.enable');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Page.bringToFront');
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1400, height: 980, deviceScaleFactor: 1, mobile: false});
  await cdp('Page.setDownloadBehavior', {behavior: 'allow', downloadPath: resolve(out)});

  result.stage = 'create';
  const project = await create(projectName, load, 79, 11);
  projectId = project.id;
  result.project = {id: project.id, name: projectName};
  console.log('created project', project.id, projectName);

  const info = await readApi(`/projects/${projectId}`);
  currentSolutionId = info.current_solution;
  assert(currentSolutionId, 'draft solution must exist after import');
  const draft = await readApi(`/solutions/${currentSolutionId}`);
  assert.equal(draft.status, 'draft', 'fresh project must be a draft (no /solve)');
  assert.equal(draft.drivers.length, 11);
  assert.equal(draft.unserved.length, 79);
  // ADR-021: 挂单号 is a regular vehicle; the draft fleet is 11 regular drivers, none flagged.
  const realDrivers = draft.drivers;
  const placeholders = draft.drivers.filter(d => d.is_placeholder);
  result.drivers = {total: draft.drivers.length, real: realDrivers.length, placeholder: placeholders.length,
    placeholderNames: placeholders.map(d => d.name)};
  assert.equal(placeholders.length, 0, 'no driver may be auto-flagged placeholder by name');
  assert.equal(realDrivers.length, 11, 'expected 11 regular drivers including MTL-挂单号1');
  assert.equal(partition(draft).assigned.length, 0, 'draft must have zero assigned stops');
  await saveJson('draft-solution.json', draft);
  await wait(() => browser("document.querySelectorAll('.map-stop.unassigned-marker').length===79"), '79 draft markers', 45000);
  // hide leaflet controls so lasso corners are not intercepted (test-only DOM tweak)
  await browser("document.querySelectorAll('.leaflet-control-zoom,.leaflet-control-attribution').forEach(e=>e.style.display='none')");
  await snapshot('01-draft');
  console.log('draft ready: 79 unserved, 11 regular drivers, placeholder=', placeholders.map(d => d.name));

  // distribute 79 stops across the 11 regular drivers via adaptive lasso chunks.
  let prevPlan = draft;
  const universe = sortedNum(partition(draft).all);
  let driverCursor = 0, batchNo = 0;
  while (prevPlan.unserved.length > 0) {
    batchNo++;
    const driversLeft = Math.max(1, realDrivers.length - driverCursor);
    const targetCount = Math.max(1, Math.ceil(prevPlan.unserved.length / driversLeft));
    const {ids: batchIds, box, attempts} = await selectChunk(targetCount);
    assert(batchIds.length > 0, 'lasso must select at least one unserved stop');
    const target = realDrivers[driverCursor % realDrivers.length];
    driverCursor++;
    const {after, optimizeChecked} = await assignBatch(target.id, batchIds, prevPlan, {box, attempts});

    const bp = partition(prevPlan), ap = partition(after);
    assert.deepEqual(sortedNum(ap.all), universe, 'stop universe must be invariant');
    assert.equal(new Set(ap.all).size, ap.all.length, 'no duplicate stops');
    assert.equal(ap.assigned.filter(id => ap.unserved.includes(id)).length, 0, 'assigned/unserved disjoint');
    const changedOthers = otherRoutesUnchanged(prevPlan, after, target.id);
    assert.deepEqual(changedOthers, [], `other driver routes changed: ${changedOthers}`);
    const targetAfter = after.drivers.find(d => d.id === target.id);
    const targetSet = new Set(visitIds(targetAfter));
    for (const id of batchIds) assert(targetSet.has(id), `stop ${id} not assigned to target ${target.id}`);
    assert.equal(ap.unserved.length, bp.unserved.length - batchIds.length, 'unserved must shrink by batch size');
    const fullEqual = fullStepsEqual(prevPlan, after, target.id);
    const targetBefore = prevPlan.drivers.find(d => d.id === target.id);
    const targetOrderChanged = JSON.stringify(visitIds(targetBefore)) !== JSON.stringify(visitIds(targetAfter));

    result.batches.push({batch: batchNo, driverId: target.id, driverName: target.name, count: batchIds.length,
      ids: sortedNum(batchIds), lassoAttempts: attempts, otherRoutesUnchanged: changedOthers.length === 0,
      fullRouteFieldsEqual: fullEqual, targetOrderChanged, unservedAfter: ap.unserved.length,
      assignedAfter: ap.assigned.length, box});
    console.log(`batch ${batchNo}: ${batchIds.length} -> ${target.name} [lasso x${attempts}] othersUnchanged=${changedOthers.length === 0} fullEqual=${fullEqual} unserved=${ap.unserved.length}`);

    if (batchNo === 1) {
      await saveJson('reorder-before.json', prevPlan);
      await saveJson('reorder-after.json', after);
      result.reorder = {
        targetDriver: {id: target.id, name: target.name},
        selectedIds: sortedNum(batchIds),
        stopSetUnchanged: true,
        reassignedToTarget: true,
        otherRoutesUnchanged: changedOthers.length === 0,
        otherRoutesFullFieldsEqual: fullEqual,
        targetInternalOrderChanged: targetOrderChanged,
        targetOrderBefore: visitIds(targetBefore),
        targetOrderAfter: visitIds(targetAfter),
        optimizeChecked,
      };
      await snapshot('02-after-reorder');
    }
    if (!fullEqual) result.defects.push(`batch ${batchNo}: non-target driver route fields drifted (retained_layout)`);
    prevPlan = after;
  }

  result.stage = 'final';
  const finalPlan = prevPlan;
  const fp = partition(finalPlan);
  result.actualAssigned = fp.assigned.length;
  result.unserved = fp.unserved.length;
  result.batchesUsed = batchNo;
  result.driversWithStops = finalPlan.drivers.filter(d => visitIds(d).length > 0).length;
  assert.equal(fp.unserved.length, 0, 'all stops must be assigned');
  assert.equal(fp.assigned.length, 79, 'all 79 stops assigned');
  await saveJson('final-solution.json', finalPlan);
  await snapshot('03-final-all-assigned');
  console.log('all assigned:', fp.assigned.length, 'unserved:', fp.unserved.length, 'driversWithStops:', result.driversWithStops);
  for (const width of [1033, 820]) {
    await cdp('Emulation.setDeviceMetricsOverride', {width, height: 648, deviceScaleFactor: 1, mobile: false});
    await wait(() => browser(`(()=>{
      const gantt=document.querySelector('.gantt-scroll');
      return window.innerWidth===${width} && gantt.clientWidth>0 && Math.abs(gantt.scrollWidth-gantt.clientWidth)<=2;
    })()`), `timeline fits ${width}px`);
    const names = await browser(`[...document.querySelectorAll('.gantt-row')].map(row=>{
      const name=row.querySelector('.driver-name');
      return {id:+row.dataset.driverId,name:name.textContent,load:+row.querySelector('.pill-capacity').textContent,
        clipped:name.scrollWidth>name.clientWidth+1||name.scrollHeight>name.clientHeight+1};
    })`);
    assert.deepEqual(names, finalPlan.drivers.map(d=>({id:d.id,name:d.name,load:d.total_load,clipped:false})));
    await snapshot(`03-loads-${width}`);
  }
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1400, height: 980, deviceScaleFactor: 1, mobile: false});
  await sleep(200);

  // ---- cross-car gantt drag + undo (M6 batch 2 acceptance on the 79-stop sample) ----
  result.stage = 'cross-car';
  await browser("document.querySelector('.map-tools button[aria-pressed=true]')?.click()");
  await wait(() => browser("!document.querySelector('.footer-actions .reoptimize').disabled"), 'idle before cross-car drag', 30000);
  const beforeDrag = await planNow();
  const source = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const found=[];
    for(const b of document.querySelectorAll('.gantt-block[data-visit-id]')){
      const r=b.getBoundingClientRect();
      if(r.top<gs.top+40||r.bottom>gs.bottom-40||r.width<4)continue;
      const x=r.left+r.width/2,y=r.top+r.height/2;const el=document.elementFromPoint(x,y);
      if(el&&el.closest('.gantt-block')===b)found.push({visitId:+b.dataset.visitId,driverId:+b.closest('.gantt-row').dataset.driverId,x,y,w:r.width});
    }
    found.sort((a,b)=>b.w-a.w);return found[0]??null;})()`);
  assert(source, 'a hit-testable gantt block to drag across cars');
  // aim at a row well inside the viewport: dnd-kit auto-scroll near the edges shifts rows mid-drag
  const targetRow = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const rows=[...document.querySelectorAll('.gantt-row')].map(r=>({id:+r.dataset.driverId,t:r.querySelector('.gantt-track').getBoundingClientRect()}))
      .filter(o=>o.id!==${source.driverId}&&o.t.top>gs.top+60&&o.t.bottom<gs.bottom-60);
    const o=rows[Math.floor(rows.length/2)];return o?{driverId:o.id,x:o.t.left+o.t.width*0.6,y:o.t.top+o.t.height/2}:null;})()`);
  assert(targetRow, 'a second visible driver row to drop on');
  await drag(source.x, source.y, targetRow.x, targetRow.y);
  // the landing row is read back from the plan, not assumed: auto-scroll may shift the drop target
  const afterDrag = await wait(async () => { const s = await planNow();
    if (s.id === beforeDrag.id) return null;
    const holder = s.drivers.find(d => visitIds(d).includes(source.visitId));
    return holder && holder.id !== source.driverId ? s : null; }, 'cross-car drag landed', 20000);
  const landedDriver = afterDrag.drivers.find(d => visitIds(d).includes(source.visitId)).id;
  const ad = partition(afterDrag);
  assert.deepEqual(sortedNum(ad.all), universe, 'stop universe invariant across the drag');
  assert.equal(ad.unserved.length, 0, 'drag must not unassign the stop');
  assert(!visitIds(afterDrag.drivers.find(d => d.id === source.driverId)).includes(source.visitId), 'stop left the source route');
  const touched = [source.driverId, landedDriver];
  assert.deepEqual(otherRoutesUnchanged(beforeDrag, afterDrag, source.driverId).filter(id => id !== landedDriver), [], 'only the two involved routes changed');
  const untouchedFull = beforeDrag.drivers.filter(d => !touched.includes(d.id)).every(d => {
    const a = afterDrag.drivers.find(x => x.id === d.id);
    return a && JSON.stringify(routeFields(a)) === JSON.stringify(routeFields(d));
  });
  assert(untouchedFull, 'untouched routes keep every step field');
  await snapshot('03b-cross-car-drag');
  await press('Undo');
  const undone = await wait(async () => { const s = await planNow();
    return visitIds(s.drivers.find(d => d.id === source.driverId)).includes(source.visitId) ? s : null; }, 'undo cross-car drag', 20000);
  assert.deepEqual(undone.drivers.map(routeSig), beforeDrag.drivers.map(routeSig), 'undo restores every route order');
  assert.deepEqual(partition(undone).assigned.sort((a, b) => a - b), sortedNum(fp.assigned), 'undo restores the assigned set');
  currentSolutionId = undone.id;
  await wait(() => browser("document.querySelectorAll('.map-stop:not(.unassigned-marker)').length===79"), 'map back to 79 assigned');
  result.crossCar = {stopId: source.visitId, from: source.driverId, aimedAt: targetRow.driverId, landed: landedDriver,
    moved: true, universeInvariant: true, untouchedRoutesFullFieldsEqual: untouchedFull,
    undoRestoredRoutes: true, assignedAfterUndo: partition(undone).assigned.length};
  console.log('cross-car drag OK:', JSON.stringify(result.crossCar));

  // ---- refresh persistence ----
  result.stage = 'refresh';
  const finalSolutionId = currentSolutionId;
  await cdp('Page.navigate', {url: base});
  await wait(() => browser(`[...document.querySelectorAll('tbody tr')].some(tr=>tr.textContent.includes(${JSON.stringify(projectName)}))`), 'project row after reload');
  await browser(`(()=>{const tr=[...document.querySelectorAll('tbody tr')].find(tr=>tr.textContent.includes(${JSON.stringify(projectName)}));const b=[...tr.querySelectorAll('button')].find(x=>x.textContent.trim()==='打开');b.click();})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project reopened');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===11"), 'timeline after refresh');
  await wait(() => browser(`document.querySelectorAll('.map-stop:not(.unassigned-marker)').length===${fp.assigned.length}`), 'assigned markers after refresh', 20000);
  const reInfo = await readApi(`/projects/${projectId}`);
  assert.equal(reInfo.current_solution, finalSolutionId, 'persisted solution id must be stable across refresh');
  const persisted = await readApi(`/solutions/${reInfo.current_solution}`);
  const pp = partition(persisted);
  assert.equal(pp.unserved.length, 0, 'unserved stays 0 after refresh');
  assert.deepEqual(sortedNum(pp.assigned), sortedNum(fp.assigned), 'assigned set persists across refresh');
  const refreshRoutesStable = persisted.drivers.every(d => {
    const f = finalPlan.drivers.find(x => x.id === d.id);
    return JSON.stringify(routeSig(d)) === JSON.stringify(routeSig(f));
  });
  assert(refreshRoutesStable, 'all routes persist across refresh');
  await saveJson('persisted-solution.json', persisted);
  await snapshot('04-after-refresh');
  result.persistence = {persisted: true, solutionIdStable: true, assignedAfterRefresh: pp.assigned.length,
    unservedAfterRefresh: pp.unserved.length, allRoutesStable: refreshRoutesStable};
  console.log('refresh persistence OK: assigned=', pp.assigned.length);

  // ---- export ----
  result.stage = 'export';
  await press('Download');
  const csvInfo = {};
  for (const kind of ['solution', 'summary']) {
    const selector = `a[download][href$="/export/${kind}"]`;
    await wait(() => browser(`!!document.querySelector('${selector}')`), 'export link ' + kind);
    await browser(`document.querySelector('${selector}').click()`);
    const file = await wait(async () => (await readdir(out)).find(name => name.includes(kind) && name.endsWith('.csv')), 'download ' + kind, 20000);
    const text = await readFile(resolve(out, file), 'utf8');
    const rows = parseCSV(text);
    const header = rows[0];
    const dataRows = rows.length - 1;
    const badWidth = rows.filter(r => r.length !== header.length).length;
    csvInfo[kind] = {file, dataRows, columns: header.length, badWidthRows: badWidth};
    if (kind === 'solution') {
      assert.equal(header.length, 31, 'solution must have 31 columns');
      assert.equal(badWidth, 0, 'every solution row must have 31 fields');
      assert.equal(dataRows, fp.assigned.length + 22, `solution rows must be assigned(${fp.assigned.length})+22`);
    } else {
      assert.equal(header.length, 4, 'summary must have 4 columns');
      assert.equal(badWidth, 0, 'every summary row must have 4 fields');
      assert.equal(dataRows, 11, 'summary must have 11 driver rows');
    }
    console.log(`export ${kind}: ${file} rows=${dataRows} cols=${header.length}`);
  }
  await snapshot('05-export');
  result.solution = csvInfo.solution;
  result.summary = csvInfo.summary;
  result.expectedSolutionRows = fp.assigned.length + 22;

  const preview = await readApi(`/projects/${projectId}/export/preview`);
  assert.equal(preview.formats.solution.total, csvInfo.solution.dataRows, 'preview solution total matches CSV');
  assert.equal(preview.formats.summary.total, csvInfo.summary.dataRows, 'preview summary total matches CSV');
  result.previewTotals = {solution: preview.formats.solution.total, summary: preview.formats.summary.total};

  result.passed = true;
  result.stage = 'done';
} catch (failure) {
  result.passed = false;
  result.error = {stage: result.stage, message: String(failure && failure.message || failure), stack: failure && failure.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at stage', result.stage, ':', result.error.message);
} finally {
  await saveJson('result.json', result);
  socket.close();
}
if (!result.passed) process.exitCode = 1;
console.log('RESULT', JSON.stringify({passed: result.passed, stage: result.stage, actualAssigned: result.actualAssigned,
  solution: result.solution, summary: result.summary,
  reorder: result.reorder && {otherRoutesUnchanged: result.reorder.otherRoutesUnchanged, stopSetUnchanged: result.reorder.stopSetUnchanged, otherRoutesFullFieldsEqual: result.reorder.otherRoutesFullFieldsEqual},
  persistence: result.persistence, defects: result.defects}));
