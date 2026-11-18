// Usage: node tests/acceptance_workbench.mjs BASE DEBUG_PORT LOAD_DIR OUT
// WB-01..08: one merged project bar, management views in the lower half with the map and the
// plan still mounted, per-project dispatch scene (map view / gantt scroll / split ratio / active
// plan / selection / open details), explicit-only locate, deep links + refresh + back/forward,
// two-project isolation, export bound to the reviewed version, deleted-stop pruning, 820px window.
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
async function wait(fn, label, limit = 25000) {
  const end = performance.now() + limit; let last;
  while (performance.now() < end) { last = await fn(); if (last) return last; await sleep(90); }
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
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
const mouse = (type, x, y, buttons = 0, clickCount = 1) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, clickCount});
async function click(x, y) { await mouse('mousePressed', x, y, 1); await sleep(30); await mouse('mouseReleased', x, y, 0); await sleep(160); }
async function drag(fromX, fromY, toX, toY) {
  await mouse('mousePressed', fromX, fromY, 1);
  await mouse('mouseMoved', fromX + 6, fromY + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', fromX + (toX - fromX) * i / 8, fromY + (toY - fromY) * i / 8, 1); await sleep(25); }
  await sleep(120); await mouse('mouseReleased', toX, toY, 0); await sleep(320);
}
// nav order is part of the harness contract: Projects / Stops / Drivers / Plan / Settings / Upload
const NAV = {projects: 0, stops: 1, drivers: 2, plan: 3, settings: 4};
const navTo = async key => { await browser(`document.querySelectorAll('nav button')[${NAV[key]}].click()`); await sleep(450); };
// One key per commit: React batches synchronous dispatches, so a burst would only move one step.
async function splitBy(steps) {
  for (let i = 0; i < steps; i++) {
    await browser(`(()=>{const d=document.querySelector('.map-divider');d.focus();d.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));})()`);
    await sleep(200);
  }
}
async function upload(kind, path) {
  await press('Upload');
  await wait(() => browser("!!document.querySelector('input[type=file]')"), 'upload input');
  await browser(`(()=>{const f=document.querySelector('.actions select');f.value='${kind}';f.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const {root} = await cdp('DOM.getDocument');
  const {nodeId} = await cdp('DOM.querySelector', {nodeId: root.nodeId, selector: 'input[type=file]'});
  await cdp('DOM.setFileInputFiles', {nodeId, files: [resolve(path)]});
  await wait(() => browser("[...document.querySelectorAll('p[role=status]')].some(p=>p.textContent.trim()==='Uploaded')"), 'import preview ready', 60000);
  await press('确认入库');
}
async function create(name, dir, visits, drivers) {
  await coldLink('#/projects');
  await wait(() => browser("!!document.querySelector('.project-form')||[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Create')"), 'project list');
  await press('Create');
  await browser(`(()=>{const f=document.querySelector('.project-form');f.querySelector('[name=name]').value='${name}';f.querySelector('[name=date]').value='2026-11-17';f.requestSubmit()})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project page');
  await upload('drivers', resolve(dir, 'drivers.xlsx'));
  await wait(() => browser("document.querySelectorAll('tbody>tr').length===" + drivers), 'driver rows');
  await upload('visits', resolve(dir, 'stops.xlsx'));
  await wait(() => browser("!!document.querySelector('input[aria-label=\"Search stops\"]')"), 'stop list');
  const project = await wait(async () => (await readApi('/projects')).items.find(p => p.name === name && p.visit_count === visits && p.driver_count === drivers), 'imported counts');
  await navTo('plan');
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
  await wait(() => browser("document.querySelectorAll('.map-stop:not(.unassigned-marker)').length>0"), 'markers');
  return plan;
}
async function openProject(name) {
  await coldLink('#/projects');
  await wait(() => browser("document.querySelectorAll('tbody tr').length>0"), 'project list');
  await browser(`(()=>{const tr=[...document.querySelectorAll('tbody tr')].find(t=>t.textContent.includes(${JSON.stringify(name)}));
    const b=[...tr.querySelectorAll('button')].find(x=>x.textContent.trim()==='打开');b.click();})()`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'plan for ' + name);
  await wait(() => browser("!!document.querySelector('.plan-footer')"), 'footer');
}
// A hash-only Page.navigate commits asynchronously, so an immediate reload can land on the old
// address. Going through about:blank makes every deep link a real cold document load.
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
}
const settled = async () => {
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'blocks');
  await wait(() => browser("document.querySelectorAll('.map-stop').length>1"), 'markers');
  await sleep(500);
};
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
async function currentSolution(pid) { const p = await readApi(`/projects/${pid}`); return readApi(`/solutions/${p.current_solution}`); }

// Everything the dispatcher would notice if the workbench forgot where they were.
const sceneProbe = pid => browser(`(()=>{
  const de=document.documentElement, gs=document.querySelector('.gantt-scroll');
  const rect=s=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();
    return {t:Math.round(b.top),l:Math.round(b.left),w:Math.round(b.width),h:Math.round(b.height),b:Math.round(b.bottom),r:Math.round(b.right)};};
  const gr=gs.getBoundingClientRect();
  const rows=[...document.querySelectorAll('.gantt-row')];
  const scenes=JSON.parse(localStorage.getItem('chrisdispatch.scenes')||'{}');
  const d=document.querySelector('.stop-details');
  const dd=d?[...d.querySelectorAll('dd')].map(e=>e.textContent.trim()):null;
  const anchor=document.querySelector('.dispatch-marker[data-visit-id]');
  const ar=anchor?anchor.getBoundingClientRect():null;
  const actions=d?[...d.querySelectorAll('.stop-details-actions button')].map(b=>{const r=b.getBoundingClientRect();
    return {label:b.textContent.trim(),onScreen:r.top>=0&&r.bottom<=de.clientHeight&&r.left>=0&&r.right<=de.clientWidth};}):null;
  return {hash:location.hash, nav:document.querySelector('.navigation button.active')?.textContent.trim()??null,
    meta:document.querySelector('.project-meta')?.textContent.replace(/\\s+/g,' ').trim()??null,
    navButtons:document.querySelectorAll('.navigation button').length,
    navH:rect('.navigation').h, splitBars:{top:!!document.querySelector('.top-bar'),sub:!!document.querySelector('.sub-bar'),label:!!document.querySelector('.project-label')},
    ratio:+document.querySelector('.map-divider').getAttribute('aria-valuenow'),
    gantt:{top:Math.round(gs.scrollTop),left:Math.round(gs.scrollLeft)},
    ganttClientH:gs.clientHeight, ganttClientW:gs.clientWidth, ganttScrollW:gs.scrollWidth,
    visibleRows:rows.filter(r=>{const b=r.getBoundingClientRect();return b.top>=gr.top-1&&b.bottom<=gr.bottom+1;}).length,
    rowCount:rows.length, rowHeights:[...new Set(rows.map(r=>Math.round(r.getBoundingClientRect().height)))],
    detail:dd?{name:d.querySelector('header strong').textContent.trim(),address:dd[0],window:dd[1],load:dd[2],notes:dd[5],route:dd[6]}:null,
    detailRect:rect('.stop-details'), detailScroll:d?{client:d.clientHeight,scroll:d.scrollHeight}:null, detailActions:actions,
    selected:[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId).sort((a,b)=>a-b),
    view:scenes[String(${pid})]?.view??null, savedScene:scenes[String(${pid})]??null,
    anchor:ar?{id:+anchor.dataset.visitId,x:Math.round(ar.x),y:Math.round(ar.y)}:null,
    map:rect('.map-canvas'), split:rect('.map-split'), timeline:rect('.timeline-half'), footer:rect('.plan-footer'),
    manage:!!document.querySelector('.manage-panel'), manageTitle:document.querySelector('.manage-panel>header strong')?.textContent??null,
    manageRect:rect('.manage-panel'), manageRows:document.querySelectorAll('.manage-panel tbody tr').length,
    pageScrollH:de.scrollHeight, clientH:de.clientHeight, pageScrollW:de.scrollWidth, clientW:de.clientWidth};
})()`);
const core = s => ({ratio: s.ratio, gantt: s.gantt, detail: s.detail, selected: s.selected, view: s.view, anchor: s.anchor});

const result = {passed: false, stage: 'init'};
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
let nameA = '', nameB = '';
try {
  await cdp('Page.enable'); await cdp('Network.enable'); await cdp('Page.bringToFront');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await cdp('Page.navigate', {url: base + '/#/projects'});
  await browser("localStorage.removeItem('chrisdispatch.scenes');localStorage.removeItem('chrisdispatch.split');localStorage.removeItem('chrisdispatch.hideEmpty');true");

  result.stage = 'setup';
  nameA = 'WB-A ' + stamp; nameB = 'WB-B ' + stamp;
  const a = await create(nameA, load, 79, 11);
  const planA = await solve(a);
  const b = await create(nameB, load, 79, 11);
  const planB = await solve(b);
  const pid = a.id;
  await openProject(nameA);
  await settled();

  // ===== WB-01 one bar, everything on one screen at 1033x648 =====
  result.stage = 'layout';
  const layout = await sceneProbe(pid);
  await saveJson('01-layout-1033.json', layout);
  await snapshot('01-workbench-1033');
  assert.equal(layout.navButtons, 6, 'five entries plus Upload in one bar');
  assert.equal(layout.navH, 56, 'single 56px bar');
  assert.deepEqual(layout.splitBars, {top: false, sub: false, label: false}, 'duplicate bars and project title are gone');
  assert(layout.meta.includes(nameA) && layout.meta.includes('2026-11-17') && layout.meta.includes('11 司机') && layout.meta.includes('79 停点'),
    `project name, date and counts share the bar: ${layout.meta}`);
  assert.equal(layout.nav, 'Plan', 'opening a project lands on Plan');
  assert.equal(layout.hash, `#/p/${pid}/plan`, 'plan has a shareable address');
  assert.equal(layout.pageScrollH, layout.clientH, 'no vertical page scroll');
  assert.equal(layout.pageScrollW, layout.clientW, 'no horizontal page scroll');
  assert.deepEqual(layout.rowHeights, [45], '45px rows');
  assert(layout.visibleRows >= 6, `>=6 complete driver rows, got ${layout.visibleRows}`);
  assert(layout.footer.b <= layout.clientH, 'footer on screen');
  assert(layout.map.h > 0 && layout.timeline.h > 0, 'map and gantt share the screen');
  assert(layout.ganttScrollW <= layout.ganttClientW * 1.05, 'one-screen time axis');
  result.layout = {navH: layout.navH, splitH: layout.split.h, mapH: layout.map.h, ganttBoxH: layout.timeline.h,
    ganttClientH: layout.ganttClientH, visibleRows: layout.visibleRows, footerH: layout.footer.h, ratio: layout.ratio};
  console.log('LAYOUT OK', JSON.stringify(result.layout));

  // ===== WB-02 the reported defect: select X mid-gantt, check shifts, read X notes, come back =====
  result.stage = 'scene-round-trip';
  // a manual split, a scrolled gantt and a panned map: three things a plain return must not reset
  await splitBy(2);
  await browser("(()=>{const g=document.querySelector('.gantt-scroll');g.scrollTop=135;})()");
  await sleep(400);
  const canvas = layout.map;
  await drag(canvas.l + canvas.w * 0.45, canvas.t + canvas.h * 0.5, canvas.l + canvas.w * 0.45 - 60, canvas.t + canvas.h * 0.5 - 18);
  await sleep(400);
  const mid = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');const gr=gs.getBoundingClientRect();
    const blocks=[...document.querySelectorAll('.gantt-block[data-step-id]')].filter(b=>{const r=b.getBoundingClientRect();
      return r.top>gr.top+60&&r.bottom<gr.bottom-20&&r.left>gr.left+220&&r.right<gr.right-360&&r.width>10;});
    const b=blocks[Math.floor(blocks.length/2)];if(!b)return null;const r=b.getBoundingClientRect();
    return {visitId:+b.dataset.visitId,stepId:+b.dataset.stepId,driverId:+b.closest('.gantt-row').dataset.driverId,
      x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};})()`);
  assert(mid, 'a clickable block in the middle of the gantt');
  await click(mid.x, mid.y);
  await wait(() => browser("!!document.querySelector('.stop-details')"), 'stop details');
  await sleep(400);
  const before = await sceneProbe(pid);
  assert(before.detail, 'details opened for the clicked stop');
  assert.deepEqual(before.selected, [mid.visitId], 'the clicked stop is the selection');
  assert.equal(before.gantt.top, 135, 'gantt kept the vertical scroll');
  assert.equal(before.gantt.left, 0, 'one-screen axis needs no horizontal scroll at 1033');
  assert.equal(before.ratio, 40, 'manual split held');
  assert(before.view, 'panned map view was recorded');
  assert(before.detail.notes && before.detail.notes !== '—', `fixture stop carries notes: ${JSON.stringify(before.detail)}`);
  assert(before.detailActions.every(x => x.onScreen), `every detail action reachable without scrolling: ${JSON.stringify(before.detailActions)}`);
  assert(Math.abs(before.detailRect.h - before.split.h) <= 2, `details use the whole workbench height: ${before.detailRect.h} vs ${before.split.h}`);
  await saveJson('02-scene-before.json', before);
  await snapshot('02-selected-before-drivers');

  await navTo('drivers');
  await wait(() => browser("document.querySelectorAll('.manage-panel tbody tr').length===11"), 'driver shift rows');
  const during = await sceneProbe(pid);
  const shifts = await browser(`(()=>{const box=document.querySelector('.manage-panel .table-scroll').getBoundingClientRect();
    const rows=[...document.querySelectorAll('.manage-panel tbody tr')];
    return rows.map(r=>{const cells=[...r.children];const c=cells.map(x=>x.textContent.trim());
      const shift=cells.slice(1,3).map(x=>{const b=x.getBoundingClientRect();return {l:Math.round(b.left-box.left),r:Math.round(b.right-box.left),w:Math.round(box.width)};});
      return {driver:c[0],start:c[1],end:c[2],breaks:c[12],locked:r.querySelector('input').checked,shift};});})()`);
  assert.equal(during.manageTitle, '司机班次', 'management view is titled');
  assert.equal(shifts.length, 11, 'every driver shift is listed');
  assert(shifts.every(s => /^\d\d:\d\d$/.test(s.start) && /^\d\d:\d\d$/.test(s.end)), `shift times readable: ${JSON.stringify(shifts.slice(0, 3))}`);
  assert(shifts.every(s => s.shift.every(b => b.l >= 0 && b.r <= b.w + 1)), `both shift columns inside the panel without horizontal scrolling: ${JSON.stringify(shifts[0].shift)}`);
  assert.equal(during.map.h, before.map.h, 'map kept its size while managing');
  assert.equal(during.timeline.h, before.timeline.h, 'gantt box kept its size (scroll cannot be clamped)');
  assert.equal(during.detail.name, before.detail.name, 'the open stop card survives the management view');
  assert(during.manageRect.r <= during.detailRect.l + 1, `management table stops at the details card: ${during.manageRect.r} vs ${during.detailRect.l}`);
  await saveJson('03-shifts.json', shifts);
  await snapshot('03-drivers-shifts');

  // read X's notes while the shift table is still open, then go back to dispatching
  const notesDuring = during.detail.notes;
  assert.equal(notesDuring, before.detail.notes, 'notes readable beside the shift table');
  await press('返回分单');
  await sleep(600);
  const after = await sceneProbe(pid);
  assert(!after.manage, 'management view closed');
  assert.equal(after.hash, `#/p/${pid}/plan`, 'back on the plan address');
  assert.deepEqual(core(after), core(before), `dispatch scene restored exactly:\nbefore=${JSON.stringify(core(before))}\nafter =${JSON.stringify(core(after))}`);
  const live = await currentSolution(pid);
  assert.equal(live.id, planA.id, 'same plan version after the round trip');
  await saveJson('04-scene-after.json', after);
  await snapshot('04-return-restored');
  result.roundTrip = {stop: mid.visitId, driver: mid.driverId, before: core(before), after: core(after), shifts: shifts.length, planId: live.id, versionNo: live.version_no};
  console.log('ROUND TRIP OK', JSON.stringify({stop: mid.visitId, rows: shifts.length, ratio: after.ratio, gantt: after.gantt, notes: after.detail.notes}));

  // ===== WB-03 only explicit locate moves the view =====
  result.stage = 'locate';
  const other = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');const gr=gs.getBoundingClientRect();
    const blocks=[...document.querySelectorAll('.gantt-block[data-step-id]')].filter(b=>{const r=b.getBoundingClientRect();
      return r.top>gr.top+40&&r.bottom<gr.bottom-20&&r.left>gr.left+220&&r.right<gr.right-360&&r.width>10&&+b.dataset.visitId!==${mid.visitId};});
    const b=blocks[0];if(!b)return null;const r=b.getBoundingClientRect();
    return {visitId:+b.dataset.visitId,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};})()`);
  assert(other, 'a second visible stop');
  await click(other.x, other.y);
  await sleep(500);
  const plain = await sceneProbe(pid);
  assert.deepEqual(plain.selected, [other.visitId], 'plain click selects the other stop');
  assert.deepEqual(plain.view, before.view, 'plain selection does not move the map');
  assert.deepEqual(plain.gantt, before.gantt, 'plain selection does not scroll the gantt');
  await press('定位停点');
  await sleep(600);
  const located = await sceneProbe(pid);
  const target = live.drivers.flatMap(d => d.steps).find(s => s.visit_id === other.visitId).visit;
  assert(Math.abs(located.view.lat - target.lat) < 0.002 && Math.abs(located.view.lng - target.lng) < 0.002,
    `locate centres the stop: ${JSON.stringify(located.view)} vs ${target.lat},${target.lng}`);
  assert(located.gantt.top !== before.gantt.top || located.gantt.left !== before.gantt.left, 'locate scrolls the gantt to the stop');
  const owner = live.drivers.find(d => d.steps.some(s => s.visit_id === other.visitId));
  await press('查看路线');
  await sleep(700);
  const framed = await sceneProbe(pid);
  const routeIds = visitIds(owner);
  const framedMarkers = await browser(`(()=>{const ids=${JSON.stringify(routeIds)};
    const r=document.querySelector('.map-canvas').getBoundingClientRect();
    const list=[...document.querySelectorAll('.dispatch-marker[data-visit-id]')].filter(e=>ids.includes(+e.dataset.visitId));
    return {found:list.length,inside:list.filter(e=>{const b=e.getBoundingClientRect();
      const cx=b.left+b.width/2,cy=b.top+b.height/2;
      return cx>=r.left&&cx<=r.right&&cy>=r.top&&cy<=r.bottom;}).length};})()`);
  assert.equal(framedMarkers.found, routeIds.length, 'every stop of the route has a marker');
  assert.equal(framedMarkers.inside, framedMarkers.found, `查看路线 frames the whole route on screen: ${JSON.stringify(framedMarkers)}`);
  await snapshot('05-locate-route');
  result.locate = {plainView: plain.view, plainGantt: plain.gantt, stop: other.visitId, located: located.view, locatedGantt: located.gantt, route: framed.view, driver: owner.id, framedMarkers};
  console.log('LOCATE OK', JSON.stringify({stop: other.visitId, zoom: framed.view.zoom, gantt: located.gantt, framed: framedMarkers}));

  // ===== WB-04 deep link, refresh, browser back / forward =====
  result.stage = 'navigation';
  await navTo('drivers');
  await wait(() => browser("!!document.querySelector('.manage-panel')"), 'drivers again');
  await navTo('plan');
  const historyDepth = await browser('history.length');
  await browser('history.back()');
  await wait(() => browser("!!document.querySelector('.manage-panel')"), 'back returns to drivers');
  assert.equal(await browser('location.hash'), `#/p/${pid}/drivers`, 'back lands on the drivers address');
  await browser('history.forward()');
  await wait(() => browser("!document.querySelector('.manage-panel')"), 'forward returns to the plan');
  assert.equal(await browser('location.hash'), `#/p/${pid}/plan`, 'forward lands on the plan address');
  await sleep(500);
  const afterForward = await sceneProbe(pid);
  assert.deepEqual(core(afterForward), core(framed), 'back/forward keeps the dispatch scene');

  await reload();
  await settled();
  const refreshed = await sceneProbe(pid);
  assert.deepEqual(core(refreshed), core(framed), `refresh restores the scene:\nwant=${JSON.stringify(core(framed))}\ngot =${JSON.stringify(core(refreshed))}`);
  await snapshot('06-after-refresh');

  await coldLink(`#/p/${pid}/stops`);
  await wait(() => browser("!!document.querySelector('.manage-body input[aria-label=\"Search stops\"]')"), 'cold deep link to stops');
  await settled();
  const deep = await sceneProbe(pid);
  assert.equal(deep.manageTitle, '停点清单', 'deep link opens the stops management view');
  assert.equal(deep.nav, 'Stops', 'nav reflects the deep-linked view');
  assert(deep.map.h > 0, 'deep link still shows the map');
  assert.deepEqual({ratio: deep.ratio, view: deep.view}, {ratio: framed.ratio, view: framed.view}, 'deep link restores split and map view');
  await browser(`(()=>{const i=document.querySelector('.manage-body input[aria-label="Search stops"]');
    i.value='';i.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await snapshot('07-deeplink-stops');
  result.navigation = {historyDepth, backHash: `#/p/${pid}/drivers`, forwardHash: `#/p/${pid}/plan`,
    refreshRestored: true, deepLink: `#/p/${pid}/stops`, deepRatio: deep.ratio};
  console.log('NAVIGATION OK', JSON.stringify(result.navigation));

  // ===== WB-05 two projects keep separate scenes =====
  result.stage = 'isolation';
  await openProject(nameB);
  await settled();
  const bpid = b.id;
  await splitBy(5);
  await browser("(()=>{const g=document.querySelector('.gantt-scroll');g.scrollTop=270;})()");
  await sleep(400);
  const bBlock = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');const gr=gs.getBoundingClientRect();
    const b=[...document.querySelectorAll('.gantt-block[data-step-id]')].find(x=>{const r=x.getBoundingClientRect();
      return r.top>gr.top+40&&r.bottom<gr.bottom-20&&r.left>gr.left+220&&r.right<gr.right-360&&r.width>10;});
    if(!b)return null;const r=b.getBoundingClientRect();return {visitId:+b.dataset.visitId,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};})()`);
  assert(bBlock, 'a visible block in project B');
  await click(bBlock.x, bBlock.y);
  await sleep(500);
  const sceneB = await sceneProbe(bpid);
  assert.equal(sceneB.ratio, 55, 'project B has its own split');
  assert.equal(sceneB.gantt.top, 270, 'project B has its own scroll');
  assert.deepEqual(sceneB.selected, [bBlock.visitId], 'project B has its own selection');
  assert.notEqual(sceneB.detail.name, framed.detail.name, 'project B shows its own stop');
  await snapshot('08-project-b');

  await openProject(nameA);
  await settled();
  const backA = await sceneProbe(pid);
  assert.deepEqual(core(backA), core(framed), `project A scene untouched by B:\nwant=${JSON.stringify(core(framed))}\ngot =${JSON.stringify(core(backA))}`);
  assert(backA.meta.includes(nameA), 'bar shows project A again');
  await openProject(nameB);
  await settled();
  const backB = await sceneProbe(bpid);
  assert.deepEqual(core(backB), core(sceneB), 'project B scene restored after visiting A');
  await saveJson('09-isolation.json', {a: core(backA), b: core(backB)});
  result.isolation = {a: pid, b: bpid, aRatio: backA.ratio, bRatio: backB.ratio, aGantt: backA.gantt, bGantt: backB.gantt,
    aStop: backA.detail.name, bStop: backB.detail.name};
  console.log('ISOLATION OK', JSON.stringify(result.isolation));

  // ===== WB-06 export is bound to the version under review =====
  result.stage = 'export';
  await openProject(nameA);
  await settled();
  const reviewed = await currentSolution(pid);
  await press('Download');
  await wait(() => browser("!!document.querySelector('.export-version')"), 'export preview');
  const exportInfo = await browser(`(()=>{const e=document.querySelector('.export-version');
    return {solutionId:+e.dataset.solutionId,versionNo:+e.dataset.versionNo,text:e.textContent.replace(/\\s+/g,' ').trim(),
      links:[...document.querySelectorAll('.download-link')].map(a=>a.getAttribute('href')),hash:location.hash};})()`);
  assert.equal(exportInfo.solutionId, reviewed.id, 'export previews the reviewed plan');
  assert.equal(exportInfo.versionNo, reviewed.version_no, 'export previews the reviewed version');
  assert(exportInfo.text.includes(`项目 #${pid}`), `export names the project: ${exportInfo.text}`);
  assert.deepEqual(exportInfo.links, [`/api/projects/${pid}/export/solution`, `/api/projects/${pid}/export/summary`, `/api/projects/${pid}/export/all`], 'all three downloads point at this project');
  const csv = await (await fetch(`${base}/api/projects/${pid}/export/solution`)).text();
  const csvRows = csv.trim().split('\r\n');
  assert.equal(csvRows[0].split(',').length, 31, 'solution keeps 31 columns');
  assert.equal(csvRows.length - 1, 79 + 2 * 11, 'solution rows = stops + two depot lines per driver');
  const summary = await (await fetch(`${base}/api/projects/${pid}/export/summary`)).text();
  const summaryRows = summary.trim().split('\r\n');
  assert.equal(summaryRows[0].split(',').length, 4, 'summary keeps 4 columns');
  assert.equal(summaryRows.length - 1, 11, 'summary has one row per driver');
  await snapshot('09-export-version');
  await browser('history.back()');
  await settled();
  const afterExport = await sceneProbe(pid);
  assert.deepEqual(core(afterExport), core(framed), 'returning from export restores the scene');
  result.export = {projectId: pid, solutionId: exportInfo.solutionId, versionNo: exportInfo.versionNo,
    solutionRows: csvRows.length - 1, solutionCols: 31, summaryRows: summaryRows.length - 1, summaryCols: 4, text: exportInfo.text};
  console.log('EXPORT OK', JSON.stringify(result.export));

  // ===== WB-07 a stop deleted on the server loses its selection and its card =====
  result.stage = 'prune';
  const doomed = afterExport.detail.name;
  const doomedId = afterExport.selected[0];
  assert(doomedId, 'a selected stop to delete');
  const version = (await readApi(`/projects/${pid}`)).version;
  await sendApi(`/visits/${doomedId}`, 'DELETE', undefined, version);
  await reload();
  await settled();
  const pruned = await sceneProbe(pid);
  assert.equal(pruned.detail, null, 'the deleted stop no longer has an open card');
  assert.deepEqual(pruned.selected, [], 'the deleted stop left the selection');
  assert.equal(pruned.savedScene.detailId, null, 'the stored scene dropped the ghost');
  assert.equal(pruned.ratio, framed.ratio, 'the rest of the scene survives the deletion');
  assert.deepEqual(pruned.view, framed.view, 'map view survives the deletion');
  const afterDelete = await currentSolution(pid);
  assert(!afterDelete.drivers.some(d => d.steps.some(s => s.visit_id === doomedId)), 'server no longer plans the deleted stop');
  await snapshot('10-after-delete');
  result.prune = {deleted: doomedId, name: doomed, detail: pruned.detail, selected: pruned.selected, ratio: pruned.ratio};
  console.log('PRUNE OK', JSON.stringify(result.prune));

  // ===== WB-08 820px window: search, locate and drag targets stay reachable =====
  result.stage = 'narrow';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  const narrowPlan = await sceneProbe(pid);
  assert.equal(narrowPlan.pageScrollW, narrowPlan.clientW, 'no horizontal page scroll at 820');
  assert.equal(narrowPlan.pageScrollH, narrowPlan.clientH, 'no vertical page scroll at 820');
  assert(narrowPlan.footer.b <= narrowPlan.clientH, 'footer reachable at 820');
  assert.deepEqual(narrowPlan.rowHeights, [45], '45px rows at 820');
  const narrowBlock = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');const gr=gs.getBoundingClientRect();
    const b=[...document.querySelectorAll('.gantt-block[data-step-id]')].find(x=>{const r=x.getBoundingClientRect();
      return r.top>gr.top+40&&r.bottom<gr.bottom-20&&r.left>gr.left+200&&r.right<gr.right-20&&r.width>8;});
    if(!b)return null;const r=b.getBoundingClientRect();return {visitId:+b.dataset.visitId,x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};})()`);
  assert(narrowBlock, 'a clickable block at 820');
  await click(narrowBlock.x, narrowBlock.y);
  await wait(() => browser("!!document.querySelector('.stop-details')"), 'details at 820');
  await sleep(400);
  const narrowDetail = await sceneProbe(pid);
  assert(narrowDetail.detailActions.length >= 6, 'every detail action still rendered at 820');
  assert(narrowDetail.detailActions.every(x => x.onScreen), `detail actions reachable at 820: ${JSON.stringify(narrowDetail.detailActions)}`);
  assert.equal(await browser("getComputedStyle(document.querySelector('.stop-details')).overflowY"), 'auto', 'the card is a scroll container');
  // A shorter window forces the fields to overflow: the card must scroll while name and actions stay put.
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 560, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  const shortCard = await browser(`(()=>{const d=document.querySelector('.stop-details');d.scrollTop=d.scrollHeight;
    const de=document.documentElement;const dr=d.getBoundingClientRect();
    const header=d.querySelector('header').getBoundingClientRect();
    const actions=[...d.querySelectorAll('.stop-details-actions button')].map(b=>{const r=b.getBoundingClientRect();
      return {label:b.textContent.trim(),onScreen:r.top>=dr.top-1&&r.bottom<=de.clientHeight+1};});
    return {client:d.clientHeight,scroll:d.scrollHeight,top:Math.round(d.scrollTop),
      headerVisible:header.top>=dr.top-1&&header.bottom<=dr.bottom+1,actions};})()`);
  assert(shortCard.scroll > shortCard.client, `short window overflows the card: ${JSON.stringify(shortCard)}`);
  assert(shortCard.top > 0, 'the card actually scrolled');
  assert(shortCard.headerVisible, 'the stop name stays pinned while scrolling');
  assert(shortCard.actions.every(x => x.onScreen), `actions stay pinned while scrolling: ${JSON.stringify(shortCard.actions)}`);
  await snapshot('11-narrow-820x560-card-scrolled');
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  await press('定位停点');
  await sleep(500);
  const narrowLocated = await sceneProbe(pid);
  const narrowTarget = (await currentSolution(pid)).drivers.flatMap(d => d.steps).find(s => s.visit_id === narrowBlock.visitId).visit;
  assert(Math.abs(narrowLocated.view.lat - narrowTarget.lat) < 0.002, 'locate works at 820');
  await snapshot('11-narrow-820-details');
  await navTo('stops');
  await wait(() => browser("!!document.querySelector('.manage-body input[aria-label=\"Search stops\"]')"), 'stops search at 820');
  const needle = narrowTarget.name;
  await browser(`(()=>{const i=document.querySelector('.manage-body input[aria-label="Search stops"]');
    const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;setter.call(i,${JSON.stringify(needle)});
    i.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  const found = await wait(async () => { const n = await browser("document.querySelectorAll('.manage-panel tbody tr').length"); return n > 0 && n < 79 ? n : null; }, 'search narrows the list');
  const narrowManage = await sceneProbe(pid);
  assert(narrowManage.manageRect.r <= narrowManage.detailRect.l + 1, 'search table clears the details card at 820');
  const searchBox = await browser(`(()=>{const i=document.querySelector('.manage-body input[aria-label="Search stops"]');const r=i.getBoundingClientRect();
    const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    return {onScreen:r.top>=0&&r.bottom<=document.documentElement.clientHeight&&r.right<=document.documentElement.clientWidth,reachable:hit===i||i.contains(hit)};})()`);
  assert(searchBox.onScreen && searchBox.reachable, `search input is visible and clickable at 820: ${JSON.stringify(searchBox)}`);
  await snapshot('12-narrow-820-search');
  await press('返回分单');
  await sleep(500);
  const narrowBack = await sceneProbe(pid);
  assert(!narrowBack.manage, 'back to dispatching at 820');
  assert.equal(narrowBack.ratio, narrowPlan.ratio, 'split unchanged by the narrow round trip');
  result.narrow = {width: 820, visibleRows: narrowPlan.visibleRows, ganttClientH: narrowPlan.ganttClientH, mapH: narrowPlan.map.h,
    detailActions: narrowDetail.detailActions.length, detailScroll: narrowDetail.detailScroll, shortWindow: shortCard, searchHits: found, searchBox};
  console.log('NARROW OK', JSON.stringify(result.narrow));

  // ===== WB-09 the canvas grows without moving the view, and the bottom row keeps its drop =====
  result.stage = 'framing';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  await settled();
  const markerBox = () => browser(`(()=>{const ms=[...document.querySelectorAll('.dispatch-marker[data-visit-id]')].map(m=>m.getBoundingClientRect());
    const c=document.querySelector('.map-canvas').getBoundingClientRect();
    return {cx:(Math.min(...ms.map(r=>r.left))+Math.max(...ms.map(r=>r.right)))/2-c.left,
      cy:(Math.min(...ms.map(r=>r.top))+Math.max(...ms.map(r=>r.bottom)))/2-c.top,
      w:Math.max(...ms.map(r=>r.right))-Math.min(...ms.map(r=>r.left)),
      h:Math.max(...ms.map(r=>r.bottom))-Math.min(...ms.map(r=>r.top)), canvasH:c.height};})()`);
  const restBox = await markerBox();
  const restView = (await sceneProbe(pid)).view;
  await press('圈选'); await sleep(600);
  const drawBox = await markerBox();
  const drawView = (await sceneProbe(pid)).view;
  assert(Math.abs(drawBox.canvasH - (await sceneProbe(pid)).split.h) <= 1, 'lasso gives the map the whole workbench');
  // Leaflet keeps the top-left by default, which would slide the saved centre by half the growth.
  assert(Math.abs(drawBox.cx - restBox.cx) <= 2, `lasso keeps the horizontal centre: ${restBox.cx} -> ${drawBox.cx}`);
  assert(Math.abs(drawBox.cy - restBox.cy - (drawBox.canvasH - restBox.canvasH) / 2) <= 2,
    `lasso keeps the geographic centre: ${restBox.cy} -> ${drawBox.cy} over ${restBox.canvasH} -> ${drawBox.canvasH}`);
  assert.equal(drawView.zoom, restView.zoom, 'lasso does not zoom behind the dispatcher');
  assert(Math.abs(drawView.lat - restView.lat) < 0.001, `lasso does not drift latitude: ${restView.lat} -> ${drawView.lat}`);
  await snapshot('13-lasso-keeps-centre');
  await press('停止圈选'); await sleep(600);
  const backBox = await markerBox();
  assert(Math.abs(backBox.cx - restBox.cx) <= 2 && Math.abs(backBox.cy - restBox.cy) <= 2, 'leaving the lasso restores the exact framing');
  await splitBy(2);
  const splitBox = await markerBox();
  const splitView = (await sceneProbe(pid)).view;
  assert(Math.abs(splitBox.cx - restBox.cx) <= 2, 'dragging the divider keeps the horizontal centre');
  assert(Math.abs(splitView.lat - restView.lat) < 0.001, `dragging the divider keeps latitude: ${restView.lat} -> ${splitView.lat}`);
  result.framing = {rest: restBox, lasso: drawBox, returned: backBox, split: splitBox, zoom: restView.zoom};
  console.log('FRAMING OK', JSON.stringify({restCy: Math.round(restBox.cy), lassoCy: Math.round(drawBox.cy), canvas: [restBox.canvasH, drawBox.canvasH], zoom: restView.zoom}));

  // The last fully visible row sits inside dnd-kit's default auto-scroll band; resting on it must
  // not scroll the row out from under the pointer.
  result.stage = 'bottom-row-drop';
  await browser("document.querySelector('.gantt-scroll').scrollTo(0,0)"); await sleep(300);
  const donor = (await currentSolution(pid)).drivers.filter(d => !d.is_placeholder && visitIds(d).length > 6)[0];
  const moving = visitIds(donor)[0];
  const info = await readApi(`/projects/${pid}`);
  await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH',
    {moves: [{visit_id: moving, driver_id: null}], optimize: false}, info.version);
  await reload(); await settled();
  await wait(() => browser("+document.querySelector('.rail-count').textContent>0"), 'rail has a chip');
  const chip = await browser(`(()=>{const c=document.querySelector('.rail-chip');const r=c.getBoundingClientRect();
    return {id:+c.dataset.visitId,x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  const bottomRow = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const rows=[...document.querySelectorAll('.gantt-row')].map(r=>({id:+r.dataset.driverId,t:r.querySelector('.gantt-track').getBoundingClientRect()}))
      .filter(o=>o.t.top>gs.top+30&&o.t.bottom<gs.bottom-10);
    const o=rows[rows.length-1];return o?{driverId:o.id,x:o.t.left+o.t.width*0.6,y:o.t.top+o.t.height/2}:null;})()`);
  assert(bottomRow, 'a bottom visible row to drop on');
  const scrollBefore = (await sceneProbe(pid)).gantt.top;
  await drag(chip.x, chip.y, bottomRow.x, bottomRow.y);
  const landed = await wait(async () => { const s = await currentSolution(pid);
    return s.drivers.find(d => d.id === bottomRow.driverId && visitIds(d).includes(chip.id)) ? s : null; }, 'chip lands on the bottom row', 15000);
  const scrollAfter = (await sceneProbe(pid)).gantt.top;
  assert.equal(scrollAfter, scrollBefore, `the row stayed put under the pointer: ${scrollBefore} -> ${scrollAfter}`);
  assert(!landed.unserved.some(u => u.visit_id === chip.id), 'the chip left the rail');
  await snapshot('14-bottom-row-drop');
  await press('Undo');
  await wait(async () => (await currentSolution(pid)).unserved.some(u => u.visit_id === chip.id), 'undo returns the chip');
  result.bottomRowDrop = {chip: chip.id, driver: bottomRow.driverId, scrollTop: [scrollBefore, scrollAfter], undo: true};
  console.log('BOTTOM ROW DROP OK', JSON.stringify(result.bottomRowDrop));

  result.passed = true; result.stage = 'done';
} catch (failure) {
  result.passed = false; result.error = {stage: result.stage, message: String(failure?.message || failure), stack: failure?.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at', result.stage, ':', result.error.message);
} finally {
  result.projects = {a: nameA, b: nameB};
  await saveJson('result.json', result); socket.close();
}
if (!result.passed) process.exitCode = 1;
