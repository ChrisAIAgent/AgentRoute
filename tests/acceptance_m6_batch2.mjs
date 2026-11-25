// Usage: node tests/acceptance_m6_batch2.mjs BASE DEBUG_PORT LOAD_DIR OUT
// M6-04..10 acceptance on a solved 300/10 plan: single-line driver cells, mileage toggle,
// unserved rail (full/partial/zero) with two-way drag + undo, 53px footer metrics,
// hide-empty view filter (plan/CSV invariant, persisted), lasso collapse/restore with
// docs/11 §8 pointer semantics, ADR-023 hidden-stop exclusion, and narrow-window overflow.
import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const [base, debugPort, load, out] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && load && out, 'args: BASE DEBUG_PORT LOAD_DIR OUT');
await mkdir(out, {recursive: true});

const tabs = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
const requests = new Map(); let sequence = 0;
socket.onmessage = ({data}) => { const m = JSON.parse(data); requests.get(m.id)?.(m); };
function cdp(method, params = {}) {
  return new Promise((ok, fail) => { const id = ++sequence;
    requests.set(id, m => { requests.delete(id); m.error ? fail(Error(JSON.stringify(m.error))) : ok(m.result); });
    socket.send(JSON.stringify({id, method, params})); });
}
async function browser(expression) {
  const v = await cdp('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (v.exceptionDetails) throw Error(v.exceptionDetails.exception?.description ?? expression);
  return v.result.value;
}
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
async function wait(fn, label, limit = 20000) {
  const end = performance.now() + limit; let last;
  while (performance.now() < end) { last = await fn(); if (last) return last; await sleep(80); }
  throw Error(`Timed out: ${label} (last=${JSON.stringify(last)})`);
}
const button = label => `[...document.querySelectorAll('button:enabled')].find(b=>b.textContent.trim()===${JSON.stringify(label)})`;
async function press(label) { await wait(() => browser(`!!${button(label)}`), 'button ' + label); await browser(`${button(label)}.click()`); }
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(15000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function sendApi(path, method, body, version) {
  const headers = {'content-type': 'application/json'}; if (version != null) headers['If-Match'] = String(version);
  const r = await fetch(base + '/api' + path, {method, headers, body: body == null ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(30000)});
  if (!r.ok) throw Error(`API ${method} ${path} -> ${r.status}: ${await r.text()}`); return r.json();
}
async function readText(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(30000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}`); return r.text(); }
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
async function upload(kind, path) {
  await press('Upload');
  await wait(() => browser("!!document.querySelector('input[type=file]')"), 'upload input');
  await browser(`(()=>{const f=document.querySelector('.actions select');f.value='${kind}';f.dispatchEvent(new Event('change',{bubbles:true}));})()`);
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
  await wait(() => browser("!!document.querySelector('input[aria-label=\"Search stops\"]')"), 'stop list');
  const project = await wait(async () => (await readApi('/projects')).items.find(p => p.name === name && p.visit_count === visits && p.driver_count === drivers), 'imported counts');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===" + drivers), 'draft timeline');
  return project;
}
async function solve(project) {
  await press('Reoptimize');
  await wait(() => browser("!!document.querySelector('form[role=dialog] button.primary:enabled')"), 'optimize dialog');
  await browser("document.querySelector('form[role=dialog] button.primary').click()");
  const plan = await wait(async () => { const info = await readApi(`/projects/${project.id}`);
    if (info.current_solution !== project.current_solution) return readApi(`/solutions/${info.current_solution}`); }, 'solved plan', 180000);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'gantt blocks painted');
  return plan;
}
async function openTimeline(name = activeName) {
  await cdp('Page.navigate', {url: base});
  await wait(() => browser("document.querySelectorAll('tbody tr').length>0"), 'project list');
  await browser(`(()=>{const tr=[...document.querySelectorAll('tbody tr')].find(t=>t.textContent.includes(${JSON.stringify(name)}));
    const b=[...tr.querySelectorAll('button')].find(x=>x.textContent.trim()==='打开');b.click();})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project reopened');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length>0"), 'timeline');
  await wait(() => browser("!!document.querySelector('.plan-footer')"), 'footer');
}
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const mouse = (type, x, y, buttons = 0, clickCount = 1) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, clickCount});
async function click(x, y) { await mouse('mousePressed', x, y, 1); await sleep(30); await mouse('mouseReleased', x, y, 0); await sleep(120); }
// Chrome only synthesises dblclick when the second press carries clickCount 2
async function dblclick(x, y) {
  await mouse('mousePressed', x, y, 1, 1); await mouse('mouseReleased', x, y, 0, 1);
  await sleep(40);
  await mouse('mousePressed', x, y, 1, 2); await mouse('mouseReleased', x, y, 0, 2);
  await sleep(200);
}
async function drag(fromX, fromY, toX, toY) {
  await mouse('mousePressed', fromX, fromY, 1);
  await mouse('mouseMoved', fromX + 6, fromY + 2, 1); await sleep(40);
  const steps = 8;
  for (let i = 1; i <= steps; i++) { await mouse('mouseMoved', fromX + (toX - fromX) * i / steps, fromY + (toY - fromY) * i / steps, 1); await sleep(25); }
  await sleep(120); await mouse('mouseReleased', toX, toY, 0); await sleep(300);
}
async function currentSolution(pid) { const p = await readApi(`/projects/${pid}`); return readApi(`/solutions/${p.current_solution}`); }
// moves stops out of every route (driver_id null) or into one route, in a single versioned write
async function moveStops(pid, moves) {
  const p = await readApi(`/projects/${pid}`);
  await sendApi(`/solutions/${p.current_solution}/steps`, 'PATCH', {moves, optimize: false}, p.version);
  await openTimeline();
  return currentSolution(pid);
}
const probe = () => browser(`(()=>{
  const de=document.documentElement, gs=document.querySelector('.gantt-scroll');
  const rows=[...document.querySelectorAll('.gantt-row')];
  const gr=gs.getBoundingClientRect();
  const visibleRows=rows.filter(r=>{const b=r.getBoundingClientRect();return b.top>=gr.top-1&&b.bottom<=gr.bottom+1;}).length;
  const map=document.querySelector('.map-canvas').getBoundingClientRect();
  const split=document.querySelector('.map-split').getBoundingClientRect();
  const tl=document.querySelector('.timeline-half').getBoundingClientRect();
  const footer=document.querySelector('.plan-footer').getBoundingClientRect();
  const names=[...document.querySelectorAll('.driver-name')].map(e=>({text:e.textContent,clipped:e.scrollWidth>e.clientWidth+1}));
  return {pageScrollH:de.scrollHeight,clientH:de.clientHeight,pageScrollW:de.scrollWidth,clientW:de.clientWidth,
    ganttScrollW:gs.scrollWidth,ganttClientW:gs.clientWidth,rowCount:rows.length,visibleRows,
    rowHeights:[...new Set(rows.map(r=>Math.round(r.getBoundingClientRect().height)))],
    mapH:Math.round(map.height),splitH:Math.round(split.height),timelineH:Math.round(tl.height),
    footerH:Math.round(footer.height),footerBottom:Math.round(footer.bottom),
    ratio:+document.querySelector('.map-divider').getAttribute('aria-valuenow'),
    lasso:document.querySelector('.map-split').classList.contains('lasso-mode'),
    expanded:gs.classList.contains('expanded'),
    distanceLabels:document.querySelectorAll('.drive-segment small').length,
    railCount:document.querySelector('.rail-count')?.textContent??null,
    railChips:document.querySelectorAll('.rail-chip').length,
    railMore:document.querySelector('.rail-more')?.textContent??null,
    railEmpty:!!document.querySelector('.unserved-rail.rail-empty'),
    emptyRows:rows.filter(r=>r.dataset.empty==='1').length,
    hiddenRows:rows.filter(r=>r.classList.contains('row-hidden')).length,
    namesClipped:names.filter(n=>n.clipped).length, names:names.slice(0,3),
    footerText:document.querySelector('.footer-metrics').textContent.replace(/\\s+/g,' ').trim(),
    footerSpans:[...document.querySelectorAll('.footer-metrics>span')].map(s=>s.textContent.trim()),
    hideEmpty:document.querySelector('.footer-toggles input').checked,
    markers:document.querySelectorAll('.map-stop').length,
    selectedMarkers:document.querySelectorAll('.map-selected').length,
    vertices:document.querySelectorAll('.lasso-vertex').length,
    selectionPanel:document.querySelector('.map-selection-panel strong').textContent};
})()`);

const result = {passed: false, stage: 'init'};
let activeName = '';
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
try {
  await cdp('Page.enable'); await cdp('Network.enable');
  await cdp('Page.bringToFront');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await cdp('Page.navigate', {url: base});
  await browser("localStorage.removeItem('chrisdispatch.split');localStorage.removeItem('chrisdispatch.hideEmpty');true");

  result.stage = 'setup';
  activeName = 'M6B ' + stamp;
  const project = await create(activeName, load, 300, 10);
  const pid = project.id;
  await solve(project);
  await wait(() => browser("document.querySelectorAll('.map-stop:not(.unassigned-marker)').length===300"), '300 markers', 30000);
  await sleep(500);

  // ===== M6-04/05/07 default state =====
  result.stage = 'default';
  const before = await probe();
  await saveJson('01-default.json', before);
  await snapshot('01-default');
  assert.equal(before.pageScrollH, before.clientH, 'no page scroll');
  assert.equal(before.pageScrollW, before.clientW, 'no horizontal page scroll');
  assert.deepEqual(before.rowHeights, [45], 'constant 45px rows');
  assert(before.visibleRows >= 6, `>=6 rows on screen, got ${before.visibleRows}`);
  assert.equal(before.distanceLabels, 0, 'mileage off by default');
  assert.equal(before.footerH, 53, 'footer 53px');
  assert.equal(before.namesClipped, 0, `driver names fit the driver column: ${JSON.stringify(before.names)}`);
  assert.equal(before.railCount, '未分配 0', 'solved plan starts with an empty rail');
  assert(before.railEmpty, 'zero state shows the done marker');
  result.default = before;
  console.log('DEFAULT OK', JSON.stringify({rows: before.visibleRows, mapH: before.mapH, ratio: before.ratio, footer: before.footerH}));

  // ===== M6-05 mileage toggle =====
  result.stage = 'distance';
  await browser("document.querySelector('.toolbar-check input').click()");
  await sleep(250);
  const withDistance = await probe();
  const segments = await browser("document.querySelectorAll('.drive-segment').length");
  assert(segments > 0, 'toggle renders the drive-segment layer');
  // labels only fit where the leg is wide enough; prove them on a wide viewport
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1920, height: 980, deviceScaleFactor: 1, mobile: false});
  await sleep(450);
  await snapshot('02-mileage-wide-probe');
  const wide = await probe();
  assert(wide.distanceLabels > 0, `mileage labels render when legs are wide enough: ${wide.distanceLabels}`);
  const hit = await browser(`(()=>{const s=document.querySelector('.drive-segment small');if(!s)return null;
    const r=s.getBoundingClientRect();const el=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    const seg=s.parentElement.getBoundingClientRect();
    return {pointerEvents:getComputedStyle(s).pointerEvents, hitBlock:!!el?.closest('.gantt-block'), hitTag:el?.className??null,
      centeredOnLeg:Math.abs((r.left+r.width/2)-(seg.left+seg.width/2))<1.5, text:s.textContent};})()`);
  assert(hit && hit.pointerEvents === 'none', `mileage label stays click-through: ${JSON.stringify(hit)}`);
  assert(hit.centeredOnLeg, `label belongs to its own leg: ${JSON.stringify(hit)}`);
  await snapshot('02-mileage-on');
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(400);
  await browser("document.querySelector('.toolbar-check input').click()");
  await sleep(250);
  const off = await probe();
  assert.equal(off.distanceLabels, 0, 'toggle off removes labels');
  assert.equal(await browser("document.querySelectorAll('.drive-segment').length"), 0, 'toggle off removes the layer');
  result.distance = {segmentsAt1033: segments, labelsAt1033: withDistance.distanceLabels, labelsAt1920: wide.distanceLabels, hit};
  console.log('DISTANCE OK', JSON.stringify(result.distance));

  // ===== M6-06 rail: full state (20 unassigned) =====
  result.stage = 'rail-full';
  const solved = await currentSolution(pid);
  const donor = solved.drivers.filter(d => !d.is_placeholder).sort((a, b) => visitIds(b).length - visitIds(a).length)[0];
  const twenty = visitIds(donor).slice(0, 20);
  await moveStops(pid, twenty.map(visit_id => ({visit_id, driver_id: null})));
  const full = await probe();
  assert.equal(full.railCount, '未分配 20', `rail counts every unassigned stop, got ${full.railCount}`);
  assert.equal(full.railChips, 20, 'all stops are reachable in the scrollable strip');
  assert.equal(full.railMore, null, 'all stops have numbered chips');
  assert(!full.railEmpty, 'full state is not the done state');
  await browser("document.querySelector('.rail-count').click()");
  await wait(() => browser("!!document.querySelector('.unserved-drawer')"), 'drawer');
  const drawer = await browser(`(()=>{const d=document.querySelector('.unserved-drawer');
    return {groups:[...d.querySelectorAll('h3')].map(h=>h.textContent), items:d.querySelectorAll('.drawer-item').length,
      reasons:[...d.querySelectorAll('.drawer-item small')].slice(0,2).map(s=>s.textContent),
      right:d.getBoundingClientRect().left>document.querySelector('.gantt-scroll').getBoundingClientRect().left};})()`);
  assert.equal(drawer.items, 20, 'drawer lists all 20');
  assert(drawer.right, 'drawer sits right of the gantt');
  assert(drawer.reasons.every(r => r && r.length > 0), 'drawer explains each reason');
  await snapshot('03-unserved-expanded');
  result.railFull = {count: full.railCount, chips: full.railChips, more: full.railMore, drawer};
  const preDrag = await currentSolution(pid);
  console.log('RAIL FULL OK', JSON.stringify({chips: full.railChips, more: full.railMore, groups: drawer.groups}));

  // ===== M6-06 drag rail chip -> driver row, then undo =====
  result.stage = 'rail-drag-in';
  await browser("document.querySelector('.unserved-drawer header button').click()");
  await sleep(200);
  const chipId = await browser("+document.querySelector('.rail-chip').dataset.visitId");
  const chipRect = await browser(`(()=>{const r=document.querySelector('.rail-chip').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  const dropRow = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const rows=[...document.querySelectorAll('.gantt-row')].map(r=>({id:+r.dataset.driverId,t:r.querySelector('.gantt-track').getBoundingClientRect()}))
      .filter(o=>o.t.top>gs.top+30&&o.t.bottom<gs.bottom-10);
    const o=rows[rows.length-1];return o?{driverId:o.id,x:o.t.left+o.t.width*0.6,y:o.t.top+o.t.height/2}:null;})()`);
  assert(dropRow, 'a visible driver row to drop on');
  await drag(chipRect.x, chipRect.y, dropRow.x, dropRow.y);
  const afterIn = await wait(async () => { const s = await currentSolution(pid);
    return s.drivers.find(d => d.id === dropRow.driverId && visitIds(d).includes(chipId)) ? s : null; }, 'rail chip assigned', 15000);
  assert.equal(afterIn.unserved.length, 19, 'unassigned count drops by one');
  assert(!afterIn.unserved.some(u => u.visit_id === chipId), 'dragged stop left the unassigned list');
  const otherRoutes = afterIn.drivers.filter(d => d.id !== dropRow.driverId).map(d => visitIds(d).join(','));
  const beforeOther = preDrag.drivers.filter(d => d.id !== dropRow.driverId).map(d => visitIds(d).join(','));
  await press('Undo');
  const undoneIn = await wait(async () => { const s = await currentSolution(pid); return s.unserved.length === 20 ? s : null; }, 'undo rail assign', 15000);
  assert(undoneIn.unserved.some(u => u.visit_id === chipId), 'undo returns the stop to the rail');
  await wait(() => browser("document.querySelector('.rail-count').textContent==='未分配 20'"), 'rail count restored');
  result.railDragIn = {chipId, toDriver: dropRow.driverId, assigned: visitIds(afterIn.drivers.find(d => d.id === dropRow.driverId)), othersUnchanged: JSON.stringify(otherRoutes) === JSON.stringify(beforeOther), undoRestored: true};
  assert(result.railDragIn.othersUnchanged, 'other routes untouched by the rail drag');
  console.log('RAIL DRAG IN OK', JSON.stringify({chipId, to: dropRow.driverId, undo: true}));

  // ===== M6-06 drag gantt block -> rail, then undo =====
  result.stage = 'rail-drag-out';
  const outPlan = await currentSolution(pid);
  // pick a block that is actually on top at its own centre, so the drag grabs the intended stop.
  // 3-minute stops render at the 5px floor, so rank by width instead of demanding a wide block.
  const source = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const found=[];
    for(const b of document.querySelectorAll('.gantt-block[data-visit-id]')){
      const r=b.getBoundingClientRect();
      if(r.top<gs.top+30||r.bottom>gs.bottom-10||r.width<4)continue;
      const x=r.left+r.width/2,y=r.top+r.height/2;
      const el=document.elementFromPoint(x,y);
      if(el&&el.closest('.gantt-block')===b)found.push({visitId:+b.dataset.visitId,x,y,w:r.width});
    }
    found.sort((a,b)=>b.w-a.w);return found[0]??null;})()`);
  assert(source, 'a hit-testable gantt block to drag out');
  const outId = source.visitId;
  const outDriver = outPlan.drivers.find(d => visitIds(d).includes(outId));
  const blockRect = {x: source.x, y: source.y};
  const railRect = await browser(`(()=>{const r=document.querySelector('.unserved-rail').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+Math.min(60,r.height/2)};})()`);
  await drag(blockRect.x, blockRect.y, railRect.x, railRect.y);
  const afterOut = await wait(async () => { const s = await currentSolution(pid); return s.unserved.some(u => u.visit_id === outId) ? s : null; }, 'block moved to rail', 15000);
  assert.equal(afterOut.unserved.length, 21, 'unassigned count grows by one');
  assert(!visitIds(afterOut.drivers.find(d => d.id === outDriver.id)).includes(outId), 'stop left its route');
  const manual = afterOut.unserved.find(u => u.visit_id === outId);
  await press('Undo');
  await wait(async () => (await currentSolution(pid)).unserved.length === 20, 'undo rail remove', 15000);
  await wait(() => browser("document.querySelector('.rail-count').textContent==='未分配 20'"), 'rail count back to 20');
  result.railDragOut = {outId, fromDriver: outDriver.id, reason: manual.reason, detail: manual.detail, undoRestored: true};
  console.log('RAIL DRAG OUT OK', JSON.stringify({outId, reason: manual.reason, undo: true}));

  // ===== M6-07 footer metrics + warnings, and M6-06 zero state =====
  result.stage = 'footer';
  await browser("document.querySelector('.rail-count').click()");
  await wait(() => browser("!!document.querySelector('.unserved-drawer')"), 'drawer for force');
  await press('Force Schedule All');
  const forced = await wait(async () => { const s = await currentSolution(pid); return s.unserved.length === 0 ? s : null; }, 'force schedule all', 30000);
  await wait(() => browser("document.querySelector('.rail-count').textContent==='未分配 0'"), 'rail zero');
  const zero = await probe();
  assert(zero.railEmpty && zero.railChips === 0, 'zero state: done marker, no chips');
  await snapshot('04-unserved-zero');
  const assigned = forced.drivers.reduce((n, d) => n + visitIds(d).length, 0);
  const expectSpans = [`${forced.drivers.length} 辆车`, `已排 ${assigned}/${assigned}`, '未分配 0',
    `${forced.metrics.total_distance_km.toFixed(2)} km`, `${forced.metrics.total_time_min} 分钟`,
    `迟到 ${forced.metrics.late_count} 单 · ${forced.metrics.late_minutes} 分`, `告警 ${forced.warnings.length}`];
  assert.deepEqual(zero.footerSpans, expectSpans, `footer metrics match the plan: ${JSON.stringify(zero.footerSpans)} vs ${JSON.stringify(expectSpans)}`);
  const warnButton = await browser(`(()=>{const b=document.querySelector('.footer-warnings');return {text:b.textContent.trim(),count:+b.textContent.replace(/[^0-9]/g,'')};})()`);
  assert.equal(warnButton.count, forced.warnings.length, 'footer warning count matches the plan');
  await browser("document.querySelector('.footer-warnings').click()");
  await wait(() => browser("!!document.querySelector('.warning-pop')"), 'warning popover');
  const pop = await browser(`(()=>{const p=document.querySelector('.warning-pop');const r=p.getBoundingClientRect();
    return {items:p.querySelectorAll('.warning-item').length, onScreen:r.top>=0&&r.bottom<=document.documentElement.clientHeight, above:r.bottom<=document.querySelector('.plan-footer').getBoundingClientRect().top+1};})()`);
  assert.equal(pop.items, forced.warnings.length, 'popover lists every warning');
  assert(pop.onScreen && pop.above, `warning popover opens above the footer inside the viewport: ${JSON.stringify(pop)}`);
  await snapshot('05-footer-warnings');
  await browser("document.querySelector('.warning-pop header button').click()");
  await press('Undo');
  await wait(async () => (await currentSolution(pid)).unserved.length === 20, 'undo force all', 30000);
  await wait(() => browser("document.querySelector('.rail-count').textContent==='未分配 20'"), 'rail back to 20');
  result.footer = {spans: zero.footerSpans, expected: expectSpans, warnings: warnButton.count, pop, zeroState: {railEmpty: zero.railEmpty, chips: zero.railChips}};
  console.log('FOOTER OK', JSON.stringify({warnings: warnButton.count, popItems: pop.items, zero: zero.railEmpty}));

  // ===== M6-04 + M6-07 under a real warning load: red pills, amber LATE blocks, popover list =====
  result.stage = 'warnings';
  const calmPlan = await currentSolution(pid);
  const victim = calmPlan.drivers.find(d => !d.is_placeholder);
  const everyStop = [...calmPlan.drivers.flatMap(visitIds), ...calmPlan.unserved.map(u => u.visit_id)];
  await moveStops(pid, everyStop.map(visit_id => ({visit_id, driver_id: victim.id, position: null})));
  const loaded = await currentSolution(pid);
  assert(loaded.warnings.length > 0, 'overloading one vehicle produces warnings');
  assert(loaded.warnings.some(w => w.code === 'OVER_CAPACITY' && w.driver_id === victim.id), 'capacity warning');
  assert(loaded.warnings.some(w => w.code === 'OVERTIME' && w.driver_id === victim.id), 'overtime warning');
  const lateWarnings = loaded.warnings.filter(w => w.code === 'LATE');
  assert(lateWarnings.length > 0, 'late warnings');
  await wait(() => browser(`+document.querySelector('.footer-warnings').textContent.replace(/[^0-9]/g,'')===${loaded.warnings.length}`), 'footer warning count');
  const pills = await browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${victim.id}"]');
    const danger=[...row.querySelectorAll('.pill-danger')];
    return {danger:danger.length, capacity:row.querySelector('.pill-capacity').textContent.trim(), time:row.querySelector('.pill-time').textContent.trim(),
      icons:row.querySelectorAll('.pill-danger svg').length,
      color:getComputedStyle(row.querySelector('.pill-capacity')).color,
      singleLine:row.querySelector('.gantt-driver').getBoundingClientRect().height<=45};})()`);
  assert.equal(pills.danger, 2, `both pills turn danger: ${JSON.stringify(pills)}`);
  assert.equal(pills.icons, 2, 'danger pills carry a warning icon');
  assert(pills.singleLine, 'driver cell stays one row under load');
  const lateBlocks = await browser(`(()=>{const b=[...document.querySelectorAll('.gantt-block.late')];
    return {count:b.length, bg:b.length?getComputedStyle(b[0]).backgroundColor:null, data:b.length?b[0].dataset.warning:null};})()`);
  assert(lateBlocks.count > 0, 'LATE blocks are marked');
  assert.equal(lateBlocks.bg, 'rgb(255, 243, 220)', `LATE block is amber: ${JSON.stringify(lateBlocks)}`);
  await browser("document.querySelector('.footer-warnings').click()");
  await wait(() => browser("!!document.querySelector('.warning-pop')"), 'warning popover');
  const loadedPop = await browser(`(()=>{const p=document.querySelector('.warning-pop');const r=p.getBoundingClientRect();
    const f=document.querySelector('.plan-footer').getBoundingClientRect();
    return {items:p.querySelectorAll('.warning-item').length, onScreen:r.top>=0&&r.bottom<=document.documentElement.clientHeight&&r.left>=0&&r.right<=document.documentElement.clientWidth,
      above:r.bottom<=f.top+1, scrollable:p.scrollHeight>p.clientHeight};})()`);
  assert.equal(loadedPop.items, loaded.warnings.length, 'popover lists every warning');
  assert(loadedPop.onScreen && loadedPop.above, `warning popover clears the footer inside the viewport: ${JSON.stringify(loadedPop)}`);
  await snapshot('06-footer-warnings-loaded');
  const firstLate = lateWarnings[0].visit_id;
  await browser(`(()=>{const items=[...document.querySelectorAll('.warning-pop button.warning-item')];
    const hit=items.find(b=>b.textContent.includes('停点 ${firstLate} ·'))??items[0];hit.click();})()`);
  await wait(() => browser("!!document.querySelector('.stop-details')"), 'warning jumps to stop details');
  await press('Undo');
  const calmAgain = await wait(async () => { const s = await currentSolution(pid); return s.unserved.length === 20 ? s : null; }, 'undo overload', 30000);
  assert.equal(calmAgain.warnings.length, 0, 'undo clears the warnings');
  await wait(() => browser("document.querySelector('.rail-count').textContent==='未分配 20'"), 'rail back after overload undo');
  result.warnings = {total: loaded.warnings.length, late: lateWarnings.length, pills, lateBlocks, pop: loadedPop, jumpedTo: firstLate, undoCleared: true};
  console.log('WARNINGS OK', JSON.stringify({total: loaded.warnings.length, late: lateWarnings.length, pills: pills.danger, lateBlocks: lateBlocks.count, popItems: loadedPop.items}));

  // ===== M6-06 partial state (6 unassigned) =====
  result.stage = 'rail-partial';
  const partialPlan = await currentSolution(pid);
  const back = partialPlan.unserved.slice(0, 14).map(u => u.visit_id);
  const target = partialPlan.drivers.find(d => !d.is_placeholder);
  await moveStops(pid, back.map(visit_id => ({visit_id, driver_id: target.id, position: null})));
  const partial = await probe();
  assert.equal(partial.railCount, '未分配 6', `partial rail count, got ${partial.railCount}`);
  assert.equal(partial.railChips, 6, 'partial rail shows every chip');
  assert.equal(partial.railMore, null, 'no overflow badge under 13');
  assert(!partial.railEmpty, 'partial state is not the done state');
  result.railPartial = {count: partial.railCount, chips: partial.railChips};
  console.log('RAIL PARTIAL OK', JSON.stringify(result.railPartial));

  // ===== M6-08 hide empty vehicles =====
  result.stage = 'hide-empty';
  const preHide = await currentSolution(pid);
  const emptyDriver = preHide.drivers.filter(d => !d.is_placeholder && visitIds(d).length > 0).sort((a, b) => visitIds(a).length - visitIds(b).length)[0];
  await moveStops(pid, visitIds(emptyDriver).map(visit_id => ({visit_id, driver_id: null})));
  const withEmpty = await probe();
  assert(withEmpty.emptyRows >= 1, 'fixture has an empty vehicle');
  const csvBefore = await readText(`/projects/${pid}/export/solution`);
  const summaryBefore = await readText(`/projects/${pid}/export/summary`);
  const planBefore = await currentSolution(pid);
  const ownership = s => Object.fromEntries(s.drivers.map(d => [d.id, visitIds(d)]));
  await browser("document.querySelector('.footer-toggles input').click()");
  await sleep(300);
  const hidden = await probe();
  assert.equal(hidden.rowCount, withEmpty.rowCount - withEmpty.emptyRows, 'empty rows filtered from the view');
  assert.equal(hidden.emptyRows, 0, 'no empty row remains visible');
  assert.equal(hidden.hideEmpty, true, 'checkbox reflects the state');
  const planAfter = await currentSolution(pid);
  assert.equal(planAfter.id, planBefore.id, 'hide-empty does not create a plan version');
  assert.equal(planAfter.version_no, planBefore.version_no, 'version number unchanged');
  assert.deepEqual(ownership(planAfter), ownership(planBefore), 'driver ownership unchanged');
  assert.deepEqual(planAfter.metrics, planBefore.metrics, 'metrics unchanged');
  assert.equal(await readText(`/projects/${pid}/export/solution`), csvBefore, 'solution CSV byte-identical');
  assert.equal(await readText(`/projects/${pid}/export/summary`), summaryBefore, 'summary CSV byte-identical');
  const depotRows = csvBefore.trim().split('\n').filter(line => line.split(',').length === 31).length;
  const emptyLines = csvBefore.trim().split('\n').slice(1).filter(line => line.split(',')[0] === emptyDriver.name);
  assert(emptyLines.length >= 2, `empty vehicle still exports its depot rows, got ${emptyLines.length}`);
  assert(emptyLines.every(line => line.split(',')[3] === ''), 'empty vehicle rows are depot-only');
  await snapshot('06-hide-empty');
  // persistence across a reload
  await openTimeline();
  const reloaded = await probe();
  assert.equal(reloaded.hideEmpty, true, 'hide-empty persisted in localStorage');
  assert.equal(reloaded.rowCount, hidden.rowCount, 'still filtered after reload');
  assert.equal(reloaded.emptyRows, 0, 'still no empty rows after reload');
  await browser("document.querySelector('.footer-toggles input').click()");
  await sleep(300);
  const restored = await probe();
  assert.equal(restored.rowCount, withEmpty.rowCount, 'unchecking restores every row');
  assert.equal(restored.emptyRows, withEmpty.emptyRows, 'empty rows come back');
  result.hideEmpty = {emptyDriver: emptyDriver.id, rowsBefore: withEmpty.rowCount, rowsHidden: hidden.rowCount, rowsRestored: restored.rowCount,
    planId: planBefore.id, versionNo: planBefore.version_no, csvRows: depotRows, emptyDepotLines: emptyLines.length, csvIdentical: true, summaryIdentical: true, persisted: true};
  console.log('HIDE EMPTY OK', JSON.stringify(result.hideEmpty));

  // ===== M6-09 split restore, expand/collapse, lasso semantics =====
  result.stage = 'lasso';
  await browser("localStorage.removeItem('chrisdispatch.split');true");
  await openTimeline();
  const base0 = await probe();
  // manual divider adjustment must survive the lasso round trip
  await browser(`(()=>{const d=document.querySelector('.map-divider');d.focus();
    d.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
    d.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));})()`);
  await sleep(300);
  const adjusted = await probe();
  assert(adjusted.ratio > base0.ratio, `divider keyboard adjusts the split: ${base0.ratio} -> ${adjusted.ratio}`);
  assert(adjusted.mapH > base0.mapH, 'map grew with the split');
  // expand / collapse must have a real effect
  await browser("document.querySelector('button[aria-label=Expand]').click()");
  await sleep(300);
  const expanded = await probe();
  assert(expanded.expanded && expanded.mapH < adjusted.mapH, `Expand shrinks the map: ${adjusted.mapH} -> ${expanded.mapH}`);
  await browser("document.querySelector('button[aria-label=Collapse]').click()");
  await sleep(300);
  const collapsed = await probe();
  assert(!collapsed.expanded && Math.abs(collapsed.mapH - adjusted.mapH) <= 1, 'Collapse restores the previous height');
  result.split = {defaultRatio: base0.ratio, adjustedRatio: adjusted.ratio, mapDefault: base0.mapH, mapAdjusted: adjusted.mapH, mapExpanded: expanded.mapH, mapCollapsed: collapsed.mapH};

  // enter lasso: gantt collapses, map takes the whole split
  await press('圈选');
  await sleep(400);
  const drawing = await probe();
  assert(drawing.lasso, 'lasso-mode class applied');
  assert.equal(drawing.timelineH, 0, 'gantt collapsed while drawing');
  assert(Math.abs(drawing.mapH - drawing.splitH) <= 1, `map fills the content area: ${drawing.mapH} vs ${drawing.splitH}`);
  assert.equal(await browser("document.querySelector('.map-tools button').getAttribute('aria-pressed')"), 'true', 'draw toggle pressed');
  await snapshot('07-lasso-active');
  const canvas = await browser(`(()=>{const r=document.querySelector('.map-canvas').getBoundingClientRect();return {left:r.left,top:r.top,width:r.width,height:r.height};})()`);
  const at = (fx, fy) => ({x: canvas.left + canvas.width * fx, y: canvas.top + canvas.height * fy});
  const markerProbe = () => browser(`(()=>{const m=document.querySelector('.map-stop');const r=m.getBoundingClientRect();return {x:r.x,y:r.y};})()`);
  // click drops exactly one vertex
  const p1 = at(0.25, 0.25), p2 = at(0.7, 0.22), p3 = at(0.75, 0.6), p4 = at(0.3, 0.62);
  await click(p1.x, p1.y);
  assert.equal((await probe()).vertices, 1, 'first click drops one vertex');
  await click(p2.x, p2.y);
  assert.equal((await probe()).vertices, 2, 'second click drops one vertex');
  // holding the left button and moving pans the map without dropping vertices (docs/11 §8.1)
  const markerBefore = await markerProbe();
  await drag(p3.x, p3.y, p3.x - 70, p3.y - 40);
  const afterPan = await probe();
  const markerAfter = await markerProbe();
  const panDelta = Math.hypot(markerAfter.x - markerBefore.x, markerAfter.y - markerBefore.y);
  assert.equal(afterPan.vertices, 2, 'panning must not add vertices');
  assert(panDelta > 20, `left-drag actually pans the map: delta ${panDelta}`);
  // keep adding points after the pan
  await click(p3.x, p3.y);
  assert.equal((await probe()).vertices, 3, 'click after pan adds a vertex');
  await click(p4.x, p4.y);
  assert.equal((await probe()).vertices, 4, 'fourth vertex');
  // hand tool keeps the shape, and switching back keeps editing it
  await press('停止圈选');
  await sleep(250);
  const hand = await probe();
  assert.equal(hand.vertices, 4, 'hand tool preserves vertices');
  assert(!hand.lasso, 'hand tool restores the gantt');
  assert.equal(hand.ratio, adjusted.ratio, 'gantt returns to the manually adjusted ratio');
  const handHint = await browser("document.querySelector('.map-tools small')?.textContent??''");
  assert(handHint.includes('4'), `hand hint reports the kept vertices: ${handHint}`);
  await press('圈选');
  await sleep(350);
  assert.equal((await probe()).vertices, 4, 're-entering draw keeps the vertices');
  const p5 = at(0.2, 0.45);
  await click(p5.x, p5.y);
  assert.equal((await probe()).vertices, 5, 'fifth vertex after the round trip');
  // close by clicking the first vertex (its screen position moved with the pan)
  const first = await browser(`(()=>{const p=document.querySelector('.lasso-vertex');const r=p.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await click(first.x, first.y);
  await sleep(500);
  const closed = await probe();
  assert(closed.lasso, 'closing the polygon leaves the editing workspace open');
  assert(await browser("document.querySelectorAll('.lasso-handle').length===10"), 'closed polygon exposes editable handles');
  assert(closed.selectedMarkers > 0, 'lasso selected stops');
  await press('停止圈选');
  const restoredSplit = await probe();
  assert.equal(restoredSplit.ratio, adjusted.ratio, `split restored to the manual ratio: ${restoredSplit.ratio} vs ${adjusted.ratio}`);
  assert(Math.abs(restoredSplit.mapH - adjusted.mapH) <= 1, `map height restored: ${restoredSplit.mapH} vs ${adjusted.mapH}`);
  assert(restoredSplit.timelineH > 0, 'gantt visible again');
  await snapshot('08-lasso-exit');
  const lassoIds = await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId).sort((a,b)=>a-b)");
  result.lasso = {verticesBeforeClose: 5, panDelta, selected: closed.selectedMarkers, ids: lassoIds, ratioRestored: restoredSplit.ratio, mapRestored: restoredSplit.mapH, handHint};
  console.log('LASSO OK', JSON.stringify({pan: Math.round(panDelta), selected: closed.selectedMarkers, ratio: closed.ratio}));

  // Escape clears the shape and returns to the timeline.
  result.stage = 'lasso-escape';
  await press('清空选择');
  await press('圈选'); await sleep(350);
  await click(at(0.3, 0.3).x, at(0.3, 0.3).y);
  await click(at(0.6, 0.35).x, at(0.6, 0.35).y);
  assert.equal((await probe()).vertices, 2, 'two vertices before Escape');
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await sleep(250);
  const escaped = await probe();
  assert.equal(escaped.vertices, 0, 'Escape clears the shape');
  assert(!escaped.lasso, 'Escape exits draw mode');
  // double click closes the polygon
  await press('圈选'); await sleep(350);
  await click(at(0.3, 0.3).x, at(0.3, 0.3).y);
  await click(at(0.65, 0.3).x, at(0.65, 0.3).y);
  await click(at(0.6, 0.6).x, at(0.6, 0.6).y);
  const dbl = at(0.35, 0.55);
  await dblclick(dbl.x, dbl.y);
  await sleep(450);
  const dblClosed = await probe();
  assert(dblClosed.lasso, 'double click keeps the editing workspace open');
  assert(await browser("!!document.querySelector('.lasso-shape')"), 'double click closes the shape');
  await press('停止圈选');
  result.lassoEscape = {cleared: true, stillDrawing: escaped.lasso, dblclickClosed: true, dblSelected: dblClosed.selectedMarkers};
  console.log('LASSO ESC/DBL OK', JSON.stringify(result.lassoEscape));

  // ===== ADR-023: a hidden route is outside the lasso hit set =====
  result.stage = 'adr023';
  await browser("document.querySelector('.map-selection-panel button:last-of-type').click()");
  await sleep(200);
  const adrPlan = await currentSolution(pid);
  const hideDriver = adrPlan.drivers.filter(d => !d.is_placeholder && visitIds(d).length > 3)[0];
  const hiddenIds = visitIds(hideDriver);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${hideDriver.id}"] .driver-eye:not(.route-lock)').click()`);
  await sleep(500);
  const afterHide = await probe();
  assert.equal(afterHide.hiddenRows, 1, 'route row dimmed');
  assert.equal(afterHide.markers, 300 - hiddenIds.length, `hidden route markers removed: ${afterHide.markers}`);
  await press('圈选'); await sleep(400);
  // frame whatever is currently on screen: the polygon comes from the visible marker bounds,
  // clamped away from the zoom control, the draw button and the selection bar
  const frame = await browser(`(()=>{const c=document.querySelector('.map-canvas').getBoundingClientRect();
    const ms=[...document.querySelectorAll('.map-stop')].map(m=>m.getBoundingClientRect());
    const left=Math.max(c.left+110,Math.min(...ms.map(r=>r.left))-20);
    const top=Math.max(c.top+70,Math.min(...ms.map(r=>r.top))-20);
    const right=Math.min(c.right-12,Math.max(...ms.map(r=>r.right))+20);
    const bottom=Math.min(c.top+c.height-60,Math.max(...ms.map(r=>r.bottom))+20);
    return {left,top,right,bottom,markers:ms.length};})()`);
  assert(frame.right > frame.left + 40 && frame.bottom > frame.top + 40, `usable lasso frame: ${JSON.stringify(frame)}`);
  for (const [x, y] of [[frame.left, frame.top], [frame.right, frame.top], [frame.right, frame.bottom], [frame.left, frame.bottom]]) await click(x, y);
  const firstAgain = await browser(`(()=>{const p=document.querySelector('.lasso-vertex');const r=p.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await click(firstAgain.x, firstAgain.y);
  await sleep(500);
  const adrSelected = await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)");
  const leaked = adrSelected.filter(id => hiddenIds.includes(id));
  assert.equal(leaked.length, 0, `ADR-023: hidden stops must not be selected, leaked ${leaked}`);
  assert(adrSelected.length > 0, 'the visible stops inside the polygon are selected');
  const stillThere = await browser(`document.querySelectorAll('.map-stop[data-visit-id="${hiddenIds[0]}"]').length`);
  assert.equal(stillThere, 0, 'hidden stop has no marker to hit');
  await snapshot('09-adr023-hidden');
  // the plan itself is untouched by hiding
  const adrAfter = await currentSolution(pid);
  assert.deepEqual(ownership(adrAfter), ownership(adrPlan), 'hiding a route does not change ownership');
  await press('停止圈选');
  await browser(`document.querySelector('.gantt-row[data-driver-id="${hideDriver.id}"] .driver-eye:not(.route-lock)').click()`);
  await sleep(400);
  assert.equal((await probe()).markers, 300, 'unhiding restores every marker');
  result.adr023 = {hiddenDriver: hideDriver.id, hiddenStops: hiddenIds.length, selected: adrSelected.length, leaked, ownershipUnchanged: true};
  console.log('ADR-023 OK', JSON.stringify({hidden: hiddenIds.length, selected: adrSelected.length, leaked: leaked.length}));

  // ===== M6-04 narrow windows / MIN_SCALE floor =====
  result.stage = 'narrow';
  await browser("document.querySelector('.map-selection-panel button:last-of-type').click()");
  const widths = [];
  for (const width of [1033, 900, 820]) {
    await cdp('Emulation.setDeviceMetricsOverride', {width, height: 648, deviceScaleFactor: 1, mobile: false});
    await sleep(450);
    const p = await probe();
    widths.push({width, ...p});
    assert.equal(p.pageScrollW, p.clientW, `no horizontal page scroll at ${width}`);
    assert.equal(p.pageScrollH, p.clientH, `no vertical page scroll at ${width}`);
    assert.deepEqual(p.rowHeights, [45], `45px rows at ${width}`);
    assert.equal(p.footerH, 53, `53px footer at ${width}`);
    assert(p.footerBottom <= p.clientH, `footer on screen at ${width}`);
    assert.equal(p.namesClipped, 0, `driver names fit at ${width}`);
    if (width === 1033) assert(p.ganttScrollW <= p.ganttClientW * 1.05, `one-screen axis at ${width}`);
  }
  await saveJson('10-narrow-windows.json', widths);
  await snapshot('11-narrow-820');
  result.narrow = widths.map(w => ({width: w.width, ganttScrollW: w.ganttScrollW, ganttClientW: w.ganttClientW,
    overflowPx: w.ganttScrollW - w.ganttClientW, visibleRows: w.visibleRows, mapH: w.mapH, footerH: w.footerH, namesClipped: w.namesClipped}));
  console.log('NARROW OK', JSON.stringify(result.narrow));

  result.passed = true; result.stage = 'done';
} catch (failure) {
  result.passed = false; result.error = {stage: result.stage, message: String(failure?.message || failure), stack: failure?.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at', result.stage, ':', result.error.message);
} finally {
  await saveJson('result.json', result); socket.close();
}
if (!result.passed) process.exitCode = 1;
console.log('RESULT', JSON.stringify({passed: result.passed, stage: result.stage, error: result.error?.message}));
