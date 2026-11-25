// Usage: node tests/acceptance_routes.mjs BASE DEBUG_PORT LOAD_DIR OUT
// RT-01 search an assigned stop -> same details + map/gantt locate, RT-02 order/address/note fields,
// RT-03 unassigned, RT-04 hidden route (labelled, explicit show) and hidden stop, RT-05 details scroll
// in a short panel + close restores the workspace, RT-06 Swap per-stop, RT-07 Reverse per-stop with
// both depots (empty/single disabled), RT-08 single-car Optimize leaves every other route identical,
// RT-09 draw-mode click/pan + pin-tip hit test, RT-10 ADR-023, RT-11 820px obstruction + drag,
// RT-12 export recorded against project ID and solution version (101x31 / 11x4).
// Every route action reads the order back from the API, refreshes, and undoes exactly one version.
import assert from 'node:assert/strict';
import {mkdir, readFile, readdir, writeFile} from 'node:fs/promises';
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
async function press(label) { await wait(() => browser(`!!${button(label)}`), 'button ' + label); await browser(`${button(label)}.click()`); await sleep(320); }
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
async function dblclick(x, y) {
  await mouse('mousePressed', x, y, 1, 1); await mouse('mouseReleased', x, y, 0, 1); await sleep(40);
  await mouse('mousePressed', x, y, 1, 2); await mouse('mouseReleased', x, y, 0, 2); await sleep(220);
}
const approach = async (from, to) => {
  await mouse('mousePressed', from.x, from.y, 1);
  await mouse('mouseMoved', from.x + 6, from.y + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', from.x + (to.x - from.x) * i / 8, from.y + (to.y - from.y) * i / 8, 1); await sleep(25); }
  await sleep(160);
};
async function drag(from, to) { await approach(from, to); await mouse('mouseReleased', to.x, to.y, 0); await sleep(450); }
const escape = async () => {
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await sleep(250);
};
const hoverState = () => browser(`(()=>{const o=document.querySelector('.drag-overlay'),l=document.querySelector('.insert-line');
  const row=document.querySelector('.gantt-row:has(.insert-line)');
  return {overlay:o?o.textContent.replace(/\\s+/g,' ').trim():null,
    line:l?{left:Math.round(l.getBoundingClientRect().left),gap:+l.dataset.gap,count:+l.dataset.count,driverId:+row.dataset.driverId}:null,
    target:document.querySelector('.gantt-driver.drop-target')?.querySelector('.driver-name')?.textContent??null,
    edges:[...document.querySelectorAll('.gantt-block.edge-before,.gantt-block.edge-after')].map(b=>({id:+b.dataset.visitId,cls:b.className.includes('edge-before')?'before':'after'}))};})()`);
async function dragPreview(from, to, name) {
  await approach(from, to);
  const preview = await hoverState();
  if (name) { await snapshot(name); await saveJson(name + '.json', preview); }
  await mouse('mouseReleased', to.x, to.y, 0); await sleep(500);
  return preview;
}
const NAV = {projects: 0, stops: 1, drivers: 2, plan: 3, settings: 4};
const navTo = async key => { await browser(`document.querySelectorAll('nav button')[${NAV[key]}].click()`); await sleep(450); };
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
// The export page has no gantt; reload() above would hang there. Wait for the download entry point
// and the refreshed version banner instead, so the second export reads the version under review.
async function reloadExport(pid, versionNo) {
  await cdp('Page.reload', {ignoreCache: true});
  await wait(() => browser(`location.hash==='#/p/${pid}/export'&&!!document.querySelector('a[download][href$="/export/solution"]')&&document.body.innerText.includes('第 ${versionNo} 版')`), 'export page reflects version ' + versionNo);
  await sleep(400);
}
async function create(name, dir, visits, drivers) {
  await coldLink('#/projects');
  await wait(() => browser("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Create')"), 'project list');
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
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
async function currentSolution(pid) { const p = await readApi(`/projects/${pid}`); return readApi(`/solutions/${p.current_solution}`); }
async function solve(project) {
  await press('Reoptimize');
  await wait(() => browser("!!document.querySelector('form[role=dialog] button.primary:enabled')"), 'optimize dialog');
  await browser("document.querySelector('form[role=dialog] button.primary').click()");
  const plan = await wait(async () => { const info = await readApi(`/projects/${project.id}`);
    const s = info.current_solution && await readApi(`/solutions/${info.current_solution}`);
    return s && s.drivers.some(d => visitIds(d).length > 3) ? s : null; }, 'solved plan', 180000);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'gantt blocks painted');
  await wait(() => browser("document.querySelectorAll('.map-stop').length>1"), 'markers painted');
  await sleep(700);
  return plan;
}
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
const nameOf = (plan, id) => plan.drivers.flatMap(d => d.steps).find(s => s.visit_id === id)?.visit?.name
  ?? plan.unserved.find(u => u.visit_id === id)?.visit?.name ?? String(id);
const orderOf = (plan, driverId) => visitIds(plan.drivers.find(d => d.id === driverId));
const loaded = (plan, min = 3) => plan.drivers.filter(d => !d.is_placeholder && visitIds(d).length >= min);
const stopOf = (plan, id) => plan.drivers.flatMap(d => d.steps).find(s => s.visit_id === id);
// Untouched routes must keep every served field, not just their order.
const ROUTE_FIELDS = ['visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load', 'duration_min', 'distance_km'];
const routeFields = d => d.steps.map(s => Object.fromEntries(ROUTE_FIELDS.map(f => [f, s[f]])));
const sigOf = (plan, did) => JSON.stringify(routeFields(plan.drivers.find(d => d.id === did)));
const othersSig = (plan, except) => JSON.stringify(plan.drivers.filter(d => !except.includes(d.id)).map(d => ({id: d.id, name: d.name, steps: routeFields(d)})));
const ownership = plan => plan.drivers.map(d => [d.id, visitIds(d)]);
async function undoTo(pid, solutionId) {
  await press('Undo');
  return wait(async () => { const s = await currentSolution(pid); return s.id === solutionId ? s : null; }, 'undo back to ' + solutionId, 20000);
}
async function undoUntil(pid, solutionId, max = 14) {
  for (let i = 0; i < max; i++) {
    const s = await currentSolution(pid);
    if (s.id === solutionId) return s;
    await press('Undo'); await sleep(450);
  }
  throw Error('could not undo back to solution ' + solutionId);
}
async function moveOut(pid, ids) {
  const info = await readApi(`/projects/${pid}`);
  await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH', {moves: ids.map(id => ({visit_id: id, driver_id: null})), optimize: false}, info.version);
  await reload();
  return currentSolution(pid);
}
async function clearSelection() {
  await browser("[...document.querySelectorAll('.map-selection-panel button')].find(b=>b.textContent.trim()==='清空选择')?.click()");
  await sleep(250);
}
// React ignores a value set to the identical string, so re-querying the same text goes through ''.
const setQuery = async text => {
  await browser(`(()=>{const el=document.querySelector('.map-search input');
    const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
    set.call(el,'');el.dispatchEvent(new Event('input',{bubbles:true}));
    set.call(el,${JSON.stringify(text)});el.dispatchEvent(new Event('input',{bubbles:true}));el.focus();return el.value;})()`);
  await sleep(320);
};
const searchState = () => browser(`(()=>{const box=document.querySelector('.map-search-results');
  const rect=e=>{if(!e)return null;const r=e.getBoundingClientRect();return {l:Math.round(r.left),t:Math.round(r.top),r:Math.round(r.right),b:Math.round(r.bottom),w:Math.round(r.width),h:Math.round(r.height)};};
  return {open:!!box,count:box?parseInt(box.querySelector('header span').textContent,10):null,
    hits:[...document.querySelectorAll('.search-hit')].map(b=>({id:+b.dataset.visitId,name:b.querySelector('strong').textContent,
      where:b.querySelector('.search-where').textContent,flags:[...b.querySelectorAll('.search-flag')].map(e=>e.textContent)})),
    shown:[...document.querySelectorAll('.search-show')].map(b=>+b.dataset.driverId),
    empty:document.querySelector('.search-empty')?.textContent??null,
    listRect:rect(box),boxRect:rect(document.querySelector('.map-search-box')),
    listScroll:box?{client:box.clientHeight,scroll:box.scrollHeight,overflow:getComputedStyle(box).overflowY}:null};})()`);
const hitBox = id => browser(`(()=>{const b=document.querySelector('.search-hit[data-visit-id="${id}"]');if(!b)return null;
  b.scrollIntoView({block:'nearest'});const r=b.getBoundingClientRect();
  const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
  return {x:r.left+r.width/2,y:r.top+r.height/2,top:Math.round(r.top),bottom:Math.round(r.bottom),reachable:hit===b||b.contains(hit)};})()`);
const detailProbe = () => browser(`(()=>{const d=document.querySelector('.stop-details'),gs=document.querySelector('.gantt-scroll');
  const scenes=JSON.parse(localStorage.getItem('chrisdispatch.scenes')||'{}');
  const rect=e=>{if(!e)return null;const r=e.getBoundingClientRect();return {l:Math.round(r.left),t:Math.round(r.top),r:Math.round(r.right),b:Math.round(r.bottom),w:Math.round(r.width),h:Math.round(r.height)};};
  return {present:!!d,name:d?.querySelector('header strong')?.textContent??null,
    dd:d?[...d.querySelectorAll('dd')].map(e=>e.textContent.trim()):null,
    scroll:d?{client:d.clientHeight,scroll:d.scrollHeight,top:Math.round(d.scrollTop),overflow:getComputedStyle(d).overflowY}:null,
    rect:rect(d),headerRect:rect(d?.querySelector('header')),actionsRect:rect(d?.querySelector('.stop-details-actions')),
    hasDetails:document.querySelector('.map-split').classList.contains('has-details'),
    gantt:{top:Math.round(gs.scrollTop),left:Math.round(gs.scrollLeft)},
    view:scenes[String(${pid})]?.view??null,
    selected:[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId).sort((a,b)=>a-b),
    markers:document.querySelectorAll('.map-stop').length,
    hiddenRows:[...document.querySelectorAll('.gantt-row.row-hidden')].map(r=>+r.dataset.driverId),
    ratio:+document.querySelector('.map-divider').getAttribute('aria-valuenow'),
    mapRect:rect(document.querySelector('.map-canvas')),toolsRect:rect(document.querySelector('.map-tools')),searchRect:rect(document.querySelector('.map-search')),
    selectionRect:rect(document.querySelector('.map-selection-panel')),
    pageScrollH:document.documentElement.scrollHeight,clientH:document.documentElement.clientHeight,
    pageScrollW:document.documentElement.scrollWidth,clientW:document.documentElement.clientWidth};})()`);
const menuState = () => browser(`(()=>{const m=document.querySelector('.route-menu');
  const rect=e=>{if(!e)return null;const r=e.getBoundingClientRect();return {l:Math.round(r.left),t:Math.round(r.top),r:Math.round(r.right),b:Math.round(r.bottom)};};
  return {present:!!m,label:m?.getAttribute('aria-label')??null,rect:rect(m),
    onScreen:m?(r=>r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight)(m.getBoundingClientRect()):false,
    items:[...(m?.querySelectorAll('button')??[])].map(b=>({text:b.textContent.trim(),disabled:b.disabled,title:b.title||null}))};})()`);
async function openMenu(driverId) {
  await showRows([driverId]);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driverId}"] .driver-menu').click()`);
  await wait(() => browser("!!document.querySelector('.route-menu')"), 'route menu for ' + driverId);
  return menuState();
}
async function menuAction(driverId, label) {
  const state = await openMenu(driverId);
  const item = state.items.find(i => i.text === label);
  assert(item, `menu offers ${label}: ${JSON.stringify(state.items)}`);
  assert(!item.disabled, `${label} is enabled for driver ${driverId}`);
  assert(state.onScreen, `menu stays on screen: ${JSON.stringify(state.rect)}`);
  await browser(`[...document.querySelectorAll('.route-menu button')].find(b=>b.textContent.trim()===${JSON.stringify(label)}).click()`);
  await sleep(400);
  return state;
}
const swapState = () => browser(`(()=>{const m=document.querySelector('.modal.swap-route');
  return {present:!!m,title:m?.querySelector('h2')?.textContent??null,text:m?.querySelector('p')?.textContent.replace(/\\s+/g,' ').trim()??null,
    options:[...(m?.querySelectorAll('.swap-options button')??[])].map(b=>({name:b.querySelector('strong').textContent,stops:b.querySelector('small').textContent,disabled:b.disabled,title:b.title||null}))};})()`);
async function waitVersion(pid, previousId, limit = 40000) {
  return wait(async () => { const s = await currentSolution(pid); return s.id !== previousId ? s : null; }, 'a new version after ' + previousId, limit);
}
const overlap = (a, b) => !!a && !!b && a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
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
const clock = minutes => minutes == null ? '' : `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;

let pid = 0;
const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
const result = {passed: false, stage: 'init', search: {}, swap: null, reverse: null, optimize: null, tip: null, adr023: null, narrow: null, export: null};
try {
  await cdp('Page.enable'); await cdp('Network.enable'); await cdp('Page.bringToFront');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await coldLink('#/projects');
  await browser("localStorage.removeItem('chrisdispatch.scenes');localStorage.removeItem('chrisdispatch.split');localStorage.setItem('chrisdispatch.hideEmpty','0');true");

  result.stage = 'setup';
  const project = await create('RT ' + stamp, load, 79, 11);
  pid = project.id;
  const solved = await solve(project);
  result.project = {id: pid, name: project.name, solvedId: solved.id, solvedVersion: solved.version_no,
    assigned: solved.drivers.flatMap(visitIds).length, unserved: solved.unserved.length};
  await snapshot('01-solved');
  await saveJson('01-solved.json', {id: solved.id, version_no: solved.version_no, routes: ownership(solved), unserved: solved.unserved.map(u => u.visit_id)});
  console.log('SETUP OK', JSON.stringify(result.project));

  // ===== RT-01 search an assigned stop: same details, map and gantt locate =====
  result.stage = 'search-assigned';
  const rowOrder = await browser("[...document.querySelectorAll('.gantt-row')].map(r=>+r.dataset.driverId)");
  const candidates = loaded(solved, 4).sort((a, b) => rowOrder.indexOf(b.id) - rowOrder.indexOf(a.id));
  const owner = candidates[0];
  const ownerRow = rowOrder.indexOf(owner.id);
  const target = owner.steps.filter(s => s.visit_id != null).sort((a, b) => b.start_min - a.start_min)[0];
  const beforeScene = await detailProbe();
  await setQuery(target.visit.name);
  await sleep(400);
  const found = await searchState();
  const hit = found.hits.find(h => h.id === target.visit_id);
  assert(hit, `the order number is findable: ${JSON.stringify(found.hits.slice(0, 3))}`);
  assert.equal(hit.where, `${owner.name} · 第 ${target.stop_number} 站`, 'the result names the driver and the stop number');
  assert.deepEqual(hit.flags, [], 'a visible route carries no hidden flag');
  assert(found.listScroll.scroll >= found.listScroll.client, 'the result list scrolls inside the map');
  const box = await hitBox(target.visit_id);
  assert(box.reachable, 'the result row is clickable, not covered');
  await snapshot('02-search-assigned');
  await click(box.x, box.y);
  await sleep(900);
  const located = await detailProbe();
  assert.equal(located.name, target.visit.name, 'the same details panel opens');
  assert.equal(located.dd[6], `${owner.name} · 第 ${target.stop_number} 站`, 'details agree with the search result');
  assert.deepEqual(located.selected, [target.visit_id], 'the stop becomes the selection');
  assert(Math.abs(located.view.lat - target.visit.lat) < 0.002 && Math.abs(located.view.lng - target.visit.lng) < 0.002,
    `the map centres the stop: ${JSON.stringify(located.view)} vs ${target.visit.lat},${target.visit.lng}`);
  assert(located.gantt.top > beforeScene.gantt.top || located.gantt.left > beforeScene.gantt.left,
    `the gantt scrolls to the stop: ${JSON.stringify(beforeScene.gantt)} -> ${JSON.stringify(located.gantt)}`);
  const framed = await blockBox(target.visit_id, 0.5);
  assert(framed, `the stop block is inside the gantt viewport after locate: ${JSON.stringify(framed)}`);
  assert.equal(await browser("!!document.querySelector('.map-search-results')"), false, 'choosing a result closes the list');
  await snapshot('03-search-located');
  result.search.assigned = {stop: target.visit_id, name: target.visit.name, driver: owner.name, row: ownerRow, sequence: target.stop_number,
    hits: found.count, ganttBefore: beforeScene.gantt, ganttAfter: located.gantt, view: located.view, blockLeft: framed.left};
  console.log('SEARCH ASSIGNED OK', JSON.stringify({stop: target.visit_id, hits: found.count, gantt: located.gantt, zoom: located.view.zoom}));

  // ===== RT-02 address and merchant note fields, no-match state, Escape and clear =====
  result.stage = 'search-fields';
  const addressPick = solved.drivers.flatMap(d => d.steps).find(s => s.visit_id != null && s.visit?.address?.length > 12);
  const addressToken = addressPick.visit.address.split(',')[0].trim();
  await setQuery(addressToken);
  await sleep(350);
  const byAddress = await searchState();
  assert(byAddress.hits.some(h => h.id === addressPick.visit_id), `address search finds the stop: ${addressToken}`);
  const notePick = solved.drivers.flatMap(d => d.steps).find(s => s.visit_id != null && (s.visit?.notes || s.visit?.custom_notes?.['合并订单号']));
  const noteToken = (notePick.visit.notes || notePick.visit.custom_notes['合并订单号']).trim().slice(0, 6);
  await setQuery(noteToken);
  await sleep(350);
  const byNote = await searchState();
  assert(byNote.hits.some(h => h.id === notePick.visit_id), `merchant note search finds the stop: ${noteToken}`);
  await setQuery('zzz-no-such-order-999');
  await sleep(300);
  const noMatch = await searchState();
  assert.equal(noMatch.count, 0, 'no match reports zero');
  assert.equal(noMatch.empty, '无匹配停点', 'the empty state is explicit');
  await escape();
  assert.equal(await browser("!!document.querySelector('.map-search-results')"), false, 'Escape closes the list');
  assert.equal(await browser("document.querySelector('.map-search input').value"), 'zzz-no-such-order-999', 'Escape keeps the query for editing');
  await escape();
  assert.equal(await browser("document.querySelector('.map-search input').value"), '', 'a second Escape clears the query');
  await setQuery(addressToken);
  await sleep(300);
  await browser("document.querySelector('.map-search-box button[aria-label=\"清空搜索\"]').click()");
  await sleep(250);
  assert.equal(await browser("document.querySelector('.map-search input').value"), '', 'the clear button empties the query');
  assert.equal(await browser("!!document.querySelector('.map-search-results')"), false, 'clearing closes the list');
  // keyboard: ArrowDown walks the list, Enter opens the active hit
  await setQuery(target.visit.name);
  await sleep(300);
  await browser("document.querySelector('.map-search input').focus()");
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40});
  await sleep(200);
  const activeId = await browser("+document.querySelector('.map-search-results li.active .search-hit').dataset.visitId");
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
  await sleep(800);
  assert.equal((await detailProbe()).name, nameOf(solved, activeId), 'Enter opens the highlighted result');
  result.search.fields = {addressToken, addressHits: byAddress.count, noteToken, noteHits: byNote.count, noMatch: noMatch.empty, keyboardStop: activeId};
  console.log('SEARCH FIELDS OK', JSON.stringify(result.search.fields));

  // ===== RT-03 an unassigned stop is findable and labelled =====
  result.stage = 'search-unassigned';
  await browser("document.querySelector('.stop-details header button').click()");
  await sleep(300);
  const unassignedPick = loaded(solved, 4)[0];
  const unassignedId = visitIds(unassignedPick).at(-1);
  let plan = await moveOut(pid, [unassignedId]);
  const unassignedVersion = plan.id;
  await setQuery(nameOf(plan, unassignedId));
  await sleep(400);
  const unFound = await searchState();
  const unHit = unFound.hits.find(h => h.id === unassignedId);
  assert(unHit, 'the moved-out stop is still findable');
  assert.equal(unHit.where, '未分配', 'the result says unassigned');
  await browser(`document.querySelector('.search-hit[data-visit-id="${unassignedId}"]').click()`);
  await sleep(800);
  const unDetail = await detailProbe();
  assert.equal(unDetail.dd[6], '未分配', 'details agree: unassigned');
  assert.equal(unDetail.name, nameOf(plan, unassignedId), 'the same details panel opens for an unassigned stop');
  const unVisit = plan.unserved.find(u => u.visit_id === unassignedId).visit;
  assert(Math.abs(unDetail.view.lat - unVisit.lat) < 0.002, 'the map still centres an unassigned stop');
  assert.equal(await browser(`document.querySelectorAll('.gantt-block[data-visit-id="${unassignedId}"]').length`), 0, 'no gantt block for an unassigned stop');
  assert.equal(await browser(`document.querySelectorAll('.rail-chip[data-visit-id="${unassignedId}"]').length`), 1, 'the rail shows the stop');
  await snapshot('04-search-unassigned');
  result.search.unassigned = {stop: unassignedId, where: unHit.where, version: plan.version_no, rail: true};
  console.log('SEARCH UNASSIGNED OK', JSON.stringify({stop: unassignedId, version: plan.version_no}));

  // ===== RT-04 hidden route stays findable, labelled, and is shown only on explicit action =====
  result.stage = 'search-hidden';
  await browser("document.querySelector('.stop-details header button').click()");
  await sleep(250);
  const hiddenRoute = loaded(plan, 4).find(d => d.id !== unassignedPick.id);
  const hiddenStop = visitIds(hiddenRoute)[2];
  await browser(`document.querySelector('.gantt-row[data-driver-id="${hiddenRoute.id}"] .driver-eye').click()`);
  await sleep(500);
  assert.equal(await browser(`document.querySelectorAll('.dispatch-marker[data-visit-id="${hiddenStop}"] .map-stop').length`), 0, 'hiding removes the marker');
  await setQuery(nameOf(plan, hiddenStop));
  await sleep(400);
  const hiddenFound = await searchState();
  const hiddenHit = hiddenFound.hits.find(h => h.id === hiddenStop);
  assert(hiddenHit, 'a stop on a hidden route is still findable');
  assert.deepEqual(hiddenHit.flags, ['路线已隐藏'], 'the result is labelled hidden');
  assert(hiddenFound.shown.includes(hiddenRoute.id), 'the result offers an explicit show-route action');
  assert.equal(hiddenHit.where, `${hiddenRoute.name} · 第 ${stopOf(plan, hiddenStop).stop_number} 站`, 'the hidden result still names driver and sequence');
  await snapshot('05-search-hidden');
  const stillHidden = await detailProbe();
  assert.deepEqual(stillHidden.hiddenRows, [hiddenRoute.id], 'searching does not unhide the route');
  await browser(`document.querySelector('.search-show[data-driver-id="${hiddenRoute.id}"]').click()`);
  await sleep(600);
  const shown = await detailProbe();
  assert.deepEqual(shown.hiddenRows, [], 'the explicit action shows the route again');
  assert.equal(await browser(`document.querySelectorAll('.dispatch-marker[data-visit-id="${hiddenStop}"] .map-stop').length`), 1, 'the marker is back');
  const afterShow = await searchState();
  assert.deepEqual(afterShow.hits.find(h => h.id === hiddenStop).flags, [], 'the flag clears once the route is visible');
  await browser(`document.querySelector('.search-hit[data-visit-id="${hiddenStop}"]').click()`);
  await sleep(800);
  const hiddenDetail = await detailProbe();
  assert.equal(hiddenDetail.dd[6], `${hiddenRoute.name} · 第 ${stopOf(plan, hiddenStop).stop_number} 站`, 'the hidden-route stop opens the same details');
  // a single hidden stop is labelled too, and stays searchable (ADR-023 hides markers only)
  await browser("[...document.querySelectorAll('.stop-details-actions button')].find(b=>b.textContent.includes('隐藏停点')).click()");
  await sleep(500);
  await setQuery(nameOf(plan, hiddenStop));
  await sleep(350);
  const stopHidden = await searchState();
  assert.deepEqual(stopHidden.hits.find(h => h.id === hiddenStop).flags, ['停点已隐藏'], 'a hidden stop is labelled');
  assert.equal(await browser(`document.querySelectorAll('.dispatch-marker[data-visit-id="${hiddenStop}"] .map-stop').length`), 0, 'a hidden stop has no marker');
  await browser("[...document.querySelectorAll('.stop-details-actions button')].find(b=>b.textContent.includes('显示停点')).click()");
  await sleep(400);
  assert.equal(await browser(`document.querySelectorAll('.dispatch-marker[data-visit-id="${hiddenStop}"] .map-stop').length`), 1, 'showing the stop restores its marker');
  await browser("document.querySelector('.stop-details header button').click()");
  await sleep(250);
  await setQuery('');
  result.search.hidden = {driver: hiddenRoute.id, stop: hiddenStop, flag: '路线已隐藏', explicitShow: true, stopFlag: '停点已隐藏'};
  console.log('SEARCH HIDDEN OK', JSON.stringify(result.search.hidden));

  // ===== RT-05 details scroll in a small window; closing restores the workspace =====
  result.stage = 'details-scroll';
  await setQuery(target.visit.name);
  await browser(`document.querySelector('.search-hit[data-visit-id="${target.visit_id}"]').click()`);
  await sleep(700);
  const tall = await detailProbe();
  // 820x560: the panel is shorter than its content, so it must scroll instead of clipping
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 560, deviceScaleFactor: 1, mobile: false});
  await sleep(600);
  const short = await detailProbe();
  assert.equal(short.present, true, 'the details panel survives the resize');
  assert.equal(short.scroll.overflow, 'auto', 'the details panel scrolls');
  assert(short.scroll.scroll > short.scroll.client, `details overflow a small window: ${JSON.stringify(short.scroll)}`);
  assert(short.rect.b <= short.clientH, `the panel stays on screen: ${JSON.stringify(short.rect)} vs ${short.clientH}`);
  // The card is an absolute overlay (pre-existing design): it covers the map's right edge without
  // resizing the canvas, and the search box slides left of it so it stays reachable.
  assert(short.searchRect.r <= short.mapRect.r - short.rect.w + 2, `the search box clears the overlay card: ${JSON.stringify(short.searchRect)} vs card ${short.rect.w}`);
  await browser("document.querySelector('.stop-details').scrollTop=180");
  await sleep(250);
  const scrolled = await detailProbe();
  assert(scrolled.scroll.top > 0, `the details body scrolls: ${scrolled.scroll.top}`);
  assert(Math.abs(scrolled.headerRect.t - scrolled.rect.t) <= 1, 'the details header stays pinned while scrolling');
  assert(scrolled.actionsRect.b <= scrolled.rect.b + 1 && scrolled.actionsRect.t >= scrolled.rect.t, 'the action bar stays inside the panel');
  const lastField = await browser(`(()=>{const d=document.querySelector('.stop-details');const dd=[...d.querySelectorAll('dd')].at(-1);
    const r=dd.getBoundingClientRect(),p=d.getBoundingClientRect();return {text:dd.textContent.trim(),visible:r.top>=p.top&&r.bottom<=p.bottom};})()`);
  assert(lastField.visible, `scrolling reaches the last field: ${JSON.stringify(lastField)}`);
  await snapshot('06-details-small-window');
  const ganttBeforeClose = scrolled.gantt;
  await browser("document.querySelector('.stop-details header button').click()");
  await sleep(450);
  const closed = await detailProbe();
  assert.equal(closed.present, false, 'closing removes the details panel');
  assert.equal(closed.hasDetails, false, 'closing drops the has-details overlay state');
  assert.deepEqual(closed.gantt, ganttBeforeClose, 'closing details does not reframe the gantt');
  assert.equal(closed.mapRect.w, short.mapRect.w, 'the overlay card never resizes the map canvas');
  assert(Math.abs(closed.searchRect.r - (short.mapRect.r - 10)) <= 2, `closing details restores the search box to the map edge: ${JSON.stringify(closed.searchRect)} vs ${short.mapRect.r}`);
  await saveJson('06-details-scroll.json', {tall: {window: [1033, 648], scroll: tall.scroll}, short: {window: [820, 560], scroll: short.scroll, top: scrolled.scroll.top, lastField, cardW: short.rect.w, searchR: short.searchRect.r, mapR: short.mapRect.r}, closed: {hasDetails: closed.hasDetails, gantt: closed.gantt, mapW: closed.mapRect.w, searchR: closed.searchRect.r, searchRestoredToEdge: Math.abs(closed.searchRect.r - (short.mapRect.r - 10)) <= 2}});
  result.search.details = {tallClient: tall.scroll.client, smallWindow: [820, 560], shortClient: short.scroll.client, shortScroll: short.scroll.scroll, scrolledTo: scrolled.scroll.top, lastField: lastField.text, closedRestores: true};
  console.log('DETAILS SCROLL OK', JSON.stringify(result.search.details));
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(400);
  await setQuery('');
  await reload();
  plan = await currentSolution(pid);

  // ===== RT-06 Swap: both routes verified stop by stop, refresh, one Undo =====
  result.stage = 'swap';
  const swapPair = loaded(plan, 4).slice(0, 2);
  const [a, b] = swapPair;
  const aOrder = orderOf(plan, a.id), bOrder = orderOf(plan, b.id);
  const swapOthers = othersSig(plan, [a.id, b.id]);
  const swapBefore = plan;
  await menuAction(a.id, '交换整线…');
  const modal = await swapState();
  assert(modal.present, 'the swap dialog opens');
  assert(modal.text.includes(a.name), `the dialog names the source route: ${modal.text}`);
  const option = modal.options.find(o => o.name === b.name);
  assert(option && !option.disabled, `the dialog offers ${b.name}: ${JSON.stringify(modal.options)}`);
  assert.equal(option.stops, `${bOrder.length} 停`, 'the dialog reports the other route length');
  await snapshot('07-swap-dialog');
  await browser(`[...document.querySelectorAll('.swap-options button')].find(x=>x.querySelector('strong').textContent===${JSON.stringify(b.name)}).click()`);
  const swapped = await waitVersion(pid, swapBefore.id);
  await reload();
  const swappedRead = await currentSolution(pid);
  assert.deepEqual(orderOf(swappedRead, a.id), bOrder, 'route A now holds B stops in B order');
  assert.deepEqual(orderOf(swappedRead, b.id), aOrder, 'route B now holds A stops in A order');
  assert.equal(swappedRead.version_no, swapBefore.version_no + 1, 'one swap = one version');
  assert.equal(othersSig(swappedRead, [a.id, b.id]), swapOthers, 'every other route keeps all served fields');
  const perStop = bOrder.map((id, i) => {
    const step = swappedRead.drivers.find(d => d.id === a.id).steps.filter(s => s.visit_id != null)[i];
    return {id, driver: a.id, sequence: step.stop_number, arrival: step.arrival_min, expectedSequence: i + 1};
  });
  assert(perStop.every(s => s.sequence === s.expectedSequence), 'stop numbers stay 1..n after the swap');
  // A whole-route swap exchanges A and B by design, so per-driver ownership is NOT invariant;
  // the real contract is that no served stop is lost, gained or duplicated and the unserved pool is untouched.
  const servedSet = p => p.drivers.flatMap(d => visitIds(d)).sort((x, y) => x - y);
  assert.deepEqual(servedSet(swappedRead), servedSet(swapBefore), 'the swap moves no stop out of the plan');
  assert.deepEqual(swappedRead.unserved.map(u => u.visit_id).sort((x, y) => x - y),
    swapBefore.unserved.map(u => u.visit_id).sort((x, y) => x - y), 'the swap leaves the unserved pool unchanged');
  await snapshot('08-swap-after');
  await saveJson('08-swap.json', {before: {a: aOrder, b: bOrder}, after: {a: orderOf(swappedRead, a.id), b: orderOf(swappedRead, b.id)}, perStop, version: swappedRead.version_no});
  const undoSwap = await undoTo(pid, swapBefore.id);
  await reload();
  const swapRestored = await currentSolution(pid);
  assert.deepEqual(orderOf(swapRestored, a.id), aOrder, 'one Undo restores route A');
  assert.deepEqual(orderOf(swapRestored, b.id), bOrder, 'one Undo restores route B');
  assert.equal(othersSig(swapRestored, [a.id, b.id]), swapOthers, 'Undo leaves the other routes alone');
  await press('Redo');
  const redoSwap = await waitVersion(pid, swapRestored.id);
  assert.deepEqual(orderOf(redoSwap, a.id), bOrder, 'Redo swaps again');
  await undoTo(pid, swapBefore.id);
  await reload();
  plan = await currentSolution(pid);
  result.swap = {a: a.id, b: b.id, aName: a.name, bName: b.name, stopsA: aOrder.length, stopsB: bOrder.length,
    version: swappedRead.version_no, perStopVerified: perStop.length, refreshStable: true, undoRestored: true, redoWorks: true,
    othersUnchanged: true, dialog: modal.text};
  console.log('SWAP OK', JSON.stringify({a: aOrder.length, b: bOrder.length, version: swappedRead.version_no, perStop: perStop.length}));

  // ===== RT-07 Reverse: service stops reversed, both depots kept, empty/single disabled =====
  result.stage = 'reverse';
  const revRoute = loaded(plan, 4).find(d => visitIds(d).length >= 5);
  const revOrder = orderOf(plan, revRoute.id);
  const revBefore = plan;
  const revOthers = othersSig(plan, [revRoute.id]);
  const revDepots = revRoute.steps.filter(s => s.visit_id == null).map(s => s.stop_number);
  await menuAction(revRoute.id, '反序（保留首末仓）');
  const reversed = await waitVersion(pid, revBefore.id);
  await reload();
  const revRead = await currentSolution(pid);
  const revDriver = revRead.drivers.find(d => d.id === revRoute.id);
  assert.deepEqual(visitIds(revDriver), [...revOrder].reverse(), 'the service stops are exactly reversed');
  assert.deepEqual(revDriver.steps.filter(s => s.visit_id == null).map(s => s.stop_number), revDepots, 'the first and last depot rows survive');
  assert.equal(revDriver.steps[0].visit_id, null, 'the route still starts at the depot');
  assert.equal(revDriver.steps.at(-1).visit_id, null, 'the route still ends at the depot');
  assert.equal(revDriver.steps.length, revOrder.length + 2, 'no stop was added or dropped');
  assert.deepEqual(revDriver.steps.filter(s => s.visit_id != null).map(s => s.stop_number), revOrder.map((_, i) => i + 1), 'stop numbers are renumbered 1..n');
  assert.equal(othersSig(revRead, [revRoute.id]), revOthers, 'reverse touches only its own route');
  assert.equal(revRead.version_no, revBefore.version_no + 1, 'one reverse = one version');
  const revPerStop = visitIds(revDriver).map((id, i) => ({id, sequence: revDriver.steps.filter(s => s.visit_id != null)[i].stop_number, from: revOrder[revOrder.length - 1 - i]}));
  assert(revPerStop.every(s => s.id === s.from), 'each position holds the mirrored stop');
  await snapshot('09-reverse-after');
  await saveJson('09-reverse.json', {driver: revRoute.id, before: revOrder, after: visitIds(revDriver), depots: revDepots, perStop: revPerStop, version: revRead.version_no});
  await undoTo(pid, revBefore.id);
  await reload();
  const revRestored = await currentSolution(pid);
  assert.deepEqual(orderOf(revRestored, revRoute.id), revOrder, 'one Undo restores the original order');
  assert.equal(othersSig(revRestored, [revRoute.id]), revOthers, 'Undo keeps the other routes');
  // empty and single-stop routes must refuse Reverse
  const emptyRoute = plan.drivers.find(d => !d.is_placeholder && visitIds(d).length === 0);
  assert(emptyRoute, 'the daily sample leaves an empty car to test');
  const emptyMenu = await openMenu(emptyRoute.id);
  const emptyReverse = emptyMenu.items.find(i => i.text.startsWith('反序'));
  assert(emptyReverse.disabled, 'Reverse is disabled on an empty route');
  assert.equal(emptyReverse.title, '空车与单站路线不能反序', 'the disabled reason is explained');
  assert(emptyMenu.items.find(i => i.text === '单车优化').disabled, 'Optimize is disabled on an empty route');
  await escape();
  const singleSource = loaded(plan, 4).find(d => d.id !== revRoute.id);
  const singleKeep = visitIds(singleSource)[0];
  const singleBefore = await currentSolution(pid);
  plan = await moveOut(pid, visitIds(singleSource).filter(id => id !== singleKeep));
  const singleMenu = await openMenu(singleSource.id);
  const singleReverse = singleMenu.items.find(i => i.text.startsWith('反序'));
  assert(singleReverse.disabled, 'Reverse is disabled on a single-stop route');
  assert.equal(singleMenu.items.find(i => i.text === '交换整线…').disabled, false, 'Swap stays available for a single-stop route');
  await snapshot('10-reverse-disabled');
  await escape();
  await undoUntil(pid, singleBefore.id);
  await reload();
  plan = await currentSolution(pid);
  assert.deepEqual(orderOf(plan, singleSource.id), visitIds(singleSource), 'the single-stop fixture is undone');
  result.reverse = {driver: revRoute.id, name: revRoute.name, stops: revOrder.length, before: revOrder, after: [...revOrder].reverse(),
    depots: revDepots, version: revRead.version_no, refreshStable: true, undoRestored: true, othersUnchanged: true,
    emptyDisabled: true, singleDisabled: true};
  console.log('REVERSE OK', JSON.stringify({stops: revOrder.length, depots: revDepots, version: revRead.version_no}));

  // ===== RT-08 single-car Optimize: every other route keeps its full signature =====
  result.stage = 'optimize';
  const optRoute = loaded(plan, 5)[0];
  const optBefore = plan;
  const optOthers = othersSig(plan, [optRoute.id]);
  const optSelf = sigOf(plan, optRoute.id);
  const optOrder = orderOf(plan, optRoute.id);
  await menuAction(optRoute.id, '单车优化');
  const optimized = await waitVersion(pid, optBefore.id);
  await reload();
  const optRead = await currentSolution(pid);
  assert.equal(othersSig(optRead, [optRoute.id]), optOthers, 'single-car optimize leaves every other route field-for-field identical');
  assert.deepEqual([...orderOf(optRead, optRoute.id)].sort((x, y) => x - y), [...optOrder].sort((x, y) => x - y), 'optimize keeps the same stops on that car');
  assert.deepEqual(optRead.unserved.map(u => u.visit_id).sort((x, y) => x - y), optBefore.unserved.map(u => u.visit_id).sort((x, y) => x - y), 'optimize does not change the unassigned pool');
  assert.equal(optRead.version_no, optBefore.version_no + 1, 'one optimize = one version');
  assert.equal(optRead.metrics.solver_version, optBefore.metrics.solver_version, 'the solver version is unchanged');
  const optDriver = optRead.drivers.find(d => d.id === optRoute.id);
  assert.equal(optDriver.steps[0].visit_id, null, 'optimize keeps the departure depot');
  assert.equal(optDriver.steps.at(-1).visit_id, null, 'optimize keeps the return depot');
  await snapshot('11-optimize-after');
  await saveJson('11-optimize.json', {driver: optRoute.id, beforeOrder: optOrder, afterOrder: visitIds(optDriver),
    beforeDistance: optBefore.drivers.find(d => d.id === optRoute.id).total_distance_km,
    afterDistance: optDriver.total_distance_km,
    beforeWarnings: optBefore.warnings.filter(w => w.driver_id === optRoute.id).length,
    afterWarnings: optRead.warnings.filter(w => w.driver_id === optRoute.id).length,
    othersIdentical: true, version: optRead.version_no});
  await undoTo(pid, optBefore.id);
  await reload();
  const optRestored = await currentSolution(pid);
  assert.equal(sigOf(optRestored, optRoute.id), optSelf, 'one Undo restores the optimized route exactly');
  assert.equal(othersSig(optRestored, [optRoute.id]), optOthers, 'Undo keeps the other routes');
  plan = optRestored;
  result.optimize = {driver: optRoute.id, name: optRoute.name, stops: optOrder.length, beforeOrder: optOrder, afterOrder: visitIds(optDriver),
    distanceBefore: optBefore.drivers.find(d => d.id === optRoute.id).total_distance_km, distanceAfter: optDriver.total_distance_km,
    othersIdentical: true, version: optRead.version_no, refreshStable: true, undoRestored: true};
  console.log('OPTIMIZE OK', JSON.stringify({stops: optOrder.length, reordered: JSON.stringify(optOrder) !== JSON.stringify(visitIds(optDriver)), othersIdentical: true}));

  // ===== RT-09 draw mode: click adds a vertex, left-drag pans, the pin tip is the hit point =====
  result.stage = 'lasso-tip';
  await clearSelection();
  await setQuery('');
  const ratioBefore = await browser("+document.querySelector('.map-divider').getAttribute('aria-valuenow')");
  await setQuery(target.visit.name);
  await sleep(300);
  assert.equal(await browser("!!document.querySelector('.map-search-results')"), true, 'the list is open before drawing');
  await press('圈选');
  await sleep(600);
  assert.equal(await browser("!!document.querySelector('.map-search-results')"), false, 'draw mode closes the result list so it cannot swallow vertices');
  assert.equal(await browser("document.querySelector('.map-split').classList.contains('lasso-mode')"), true, 'lasso mode applied');
  assert.equal(await browser("Math.round(document.querySelector('.timeline-half').getBoundingClientRect().height)"), 0, 'the gantt collapses while drawing');
  const canvas = await browser(`(()=>{const r=document.querySelector('.map-canvas').getBoundingClientRect();return {left:r.left,top:r.top,width:r.width,height:r.height,right:r.right,bottom:r.bottom};})()`);
  const at = (fx, fy) => ({x: canvas.left + canvas.width * fx, y: canvas.top + canvas.height * fy});
  const vertices = () => browser("document.querySelectorAll('.lasso-vertex').length");
  const p1 = at(0.28, 0.3), p2 = at(0.62, 0.34);
  await click(p1.x, p1.y);
  assert.equal(await vertices(), 1, 'the first click drops one vertex');
  await click(p2.x, p2.y);
  assert.equal(await vertices(), 2, 'the second click drops one vertex');
  const markerBefore = await browser(`(()=>{const r=document.querySelector('.dispatch-marker[data-visit-id]').getBoundingClientRect();return {x:r.x,y:r.y};})()`);
  const panFrom = at(0.5, 0.55);
  await drag(panFrom, {x: panFrom.x - 70, y: panFrom.y - 40});
  const markerAfter = await browser(`(()=>{const r=document.querySelector('.dispatch-marker[data-visit-id]').getBoundingClientRect();return {x:r.x,y:r.y};})()`);
  const panDelta = Math.hypot(markerAfter.x - markerBefore.x, markerAfter.y - markerBefore.y);
  assert.equal(await vertices(), 2, 'panning with the left button must not add vertices');
  assert(panDelta > 20, `left-drag pans the map: delta ${panDelta}`);
  await escape();
  assert.equal(await vertices(), 0, 'Escape clears the shape');
  assert.equal(await browser("document.querySelector('.map-split').classList.contains('lasso-mode')"), true, 'Escape keeps draw mode');
  // The pin tip is the coordinate: a box around the tip hits, a box around the circle centre does not.
  const tipPick = () => browser(`(()=>{const c=document.querySelector('.map-canvas').getBoundingClientRect();
    const panels=[...document.querySelectorAll('.map-tools,.map-selection-panel,.map-search,.leaflet-control-container')].map(e=>e.getBoundingClientRect());
    const ms=[...document.querySelectorAll('.dispatch-marker[data-visit-id]')].map(w=>{if(!w.querySelector('.map-stop'))return null;const r=w.getBoundingClientRect();
      const tip={x:r.left+r.width/2,y:r.bottom},centre={x:r.left+r.width/2,y:r.top+14};
      const covered=panels.some(p=>tip.x>=p.left-10&&tip.x<=p.right+10&&tip.y>=p.top-10&&tip.y<=p.bottom+10);
      return {id:+w.dataset.visitId,tip,centre,covered};}).filter(Boolean);
    const free=ms.filter(m=>!m.covered&&m.tip.x>c.left+24&&m.tip.x<c.right-24&&m.tip.y>c.top+24&&m.tip.y<c.bottom-24);
    for(const m of free){
      const nearTip=ms.filter(o=>o.id!==m.id&&Math.hypot(o.tip.x-m.tip.x,o.tip.y-m.tip.y)<28);
      const nearCentre=ms.filter(o=>o.id!==m.id&&Math.hypot(o.tip.x-m.centre.x,o.tip.y-m.centre.y)<22);
      if(!nearTip.length&&!nearCentre.length)return m;}
    return null;})()`);
  const pin = await tipPick();
  assert(pin, 'an isolated, uncovered pin exists to test the tip');
  const tipBox = [{x: pin.tip.x - 8, y: pin.tip.y - 9}, {x: pin.tip.x + 8, y: pin.tip.y - 9}, {x: pin.tip.x + 8, y: pin.tip.y + 3}, {x: pin.tip.x - 8, y: pin.tip.y + 3}];
  for (const p of tipBox) await click(p.x, p.y);
  assert.equal(await vertices(), 4, 'four vertices around the tip');
  await snapshot('12-tip-polygon');
  const firstVertex = await browser(`(()=>{const r=document.querySelector('.lasso-vertex').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await click(firstVertex.x, firstVertex.y);
  await sleep(600);
  const tipSelected = await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)");
  assert.deepEqual(tipSelected, [pin.id], `a polygon around the pin tip selects exactly that stop: ${JSON.stringify(tipSelected)}`);
  assert.equal(await browser("document.querySelector('.map-split').classList.contains('lasso-mode')"), false, 'closing the polygon exits draw mode');
  assert.equal(await browser("+document.querySelector('.map-divider').getAttribute('aria-valuenow')"), ratioBefore, 'the split ratio is restored');
  await snapshot('13-tip-selected');
  await clearSelection();
  await press('圈选');
  await sleep(500);
  const pin2 = await tipPick();
  assert(pin2, 'a second isolated pin for the centre test');
  const centreBox = [{x: pin2.centre.x - 7, y: pin2.centre.y - 7}, {x: pin2.centre.x + 7, y: pin2.centre.y - 7}, {x: pin2.centre.x + 7, y: pin2.centre.y + 7}, {x: pin2.centre.x - 7, y: pin2.centre.y + 7}];
  for (const p of centreBox) await click(p.x, p.y);
  const firstAgain = await browser(`(()=>{const r=document.querySelector('.lasso-vertex').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await click(firstAgain.x, firstAgain.y);
  await sleep(600);
  const centreSelected = await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)");
  assert(!centreSelected.includes(pin2.id), `a polygon around the circle centre must not hit the pin: ${JSON.stringify(centreSelected)}`);
  await saveJson('12-tip.json', {tipPin: pin, tipSelected, centrePin: pin2, centreSelected, panDelta});
  result.tip = {tipStop: pin.id, tipSelected, centreStop: pin2.id, centreSelected, panDelta: Math.round(panDelta), verticesKeptOnPan: true, ratioRestored: ratioBefore};
  console.log('TIP OK', JSON.stringify({tip: pin.id, tipSelected, centre: pin2.id, centreSelected, pan: Math.round(panDelta)}));
  await clearSelection();

  // ===== RT-10 ADR-023: a hidden route is outside the lasso hit set =====
  result.stage = 'adr023';
  // Drop the saved camera so the adapter refits to the visible stops on lasso entry; the frame then
  // surrounds on-screen markers regardless of where RT-09's tip/pan test left the view.
  await browser(`(()=>{const s=JSON.parse(localStorage.getItem('chrisdispatch.scenes')||'{}');delete s[String(${pid})];localStorage.setItem('chrisdispatch.scenes',JSON.stringify(s));})()`);
  await reload();
  const adrPlan = await currentSolution(pid);
  const adrDriver = loaded(adrPlan, 4)[0];
  const adrHidden = visitIds(adrDriver);
  const markersBeforeHide = await browser("document.querySelectorAll('.map-stop').length");
  await showRows([adrDriver.id]);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${adrDriver.id}"] .driver-eye').click()`);
  await sleep(500);
  const markersAfterHide = await browser("document.querySelectorAll('.map-stop').length");
  assert.equal(markersAfterHide, markersBeforeHide - adrHidden.length, `hidden route markers removed: ${markersBeforeHide} -> ${markersAfterHide}`);
  await press('圈选');
  await sleep(500);
  const frame = await browser(`(()=>{const c=document.querySelector('.map-canvas').getBoundingClientRect();
    const ms=[...document.querySelectorAll('.map-stop')].map(m=>m.getBoundingClientRect())
      .filter(r=>r.right>c.left&&r.left<c.right&&r.bottom>c.top&&r.top<c.bottom);
    const left=Math.max(c.left+110,Math.min(...ms.map(r=>r.left))-20);
    const top=Math.max(c.top+70,Math.min(...ms.map(r=>r.top))-20);
    const right=Math.min(c.right-12,Math.max(...ms.map(r=>r.right))+20);
    const bottom=Math.min(c.top+c.height-60,Math.max(...ms.map(r=>r.bottom))+20);
    return {left,top,right,bottom,markers:ms.length};})()`);
  assert(frame.markers > 0, `visible stops are on screen to lasso: ${JSON.stringify(frame)}`);
  assert(frame.right > frame.left + 40 && frame.bottom > frame.top + 40, `usable lasso frame: ${JSON.stringify(frame)}`);
  for (const [x, y] of [[frame.left, frame.top], [frame.right, frame.top], [frame.right, frame.bottom], [frame.left, frame.bottom]]) await click(x, y);
  const closeAgain = await browser(`(()=>{const r=document.querySelector('.lasso-vertex').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await click(closeAgain.x, closeAgain.y);
  await sleep(600);
  const adrSelected = await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)");
  const leaked = adrSelected.filter(id => adrHidden.includes(id));
  assert.equal(leaked.length, 0, `ADR-023: hidden stops must not be selected, leaked ${leaked}`);
  assert(adrSelected.length > 0, 'visible stops inside the polygon are selected');
  assert.deepEqual(ownership(await currentSolution(pid)), ownership(adrPlan), 'hiding and lassoing do not change ownership');
  await snapshot('14-adr023');
  await browser(`document.querySelector('.gantt-row[data-driver-id="${adrDriver.id}"] .driver-eye').click()`);
  await sleep(500);
  assert.equal(await browser("document.querySelectorAll('.map-stop').length"), markersBeforeHide, 'unhiding restores every marker');
  await clearSelection();
  result.adr023 = {hiddenDriver: adrDriver.id, hiddenStops: adrHidden.length, selected: adrSelected.length, leaked, ownershipUnchanged: true};
  console.log('ADR-023 OK', JSON.stringify({hidden: adrHidden.length, selected: adrSelected.length, leaked: leaked.length}));

  // ===== RT-11 820px: search, details and lasso tools do not obstruct; a drag still lands =====
  result.stage = 'narrow';
  const narrow = [];
  for (const width of [1033, 900, 820]) {
    await cdp('Emulation.setDeviceMetricsOverride', {width, height: 648, deviceScaleFactor: 1, mobile: false});
    await sleep(500);
    await setQuery(target.visit.name);
    await sleep(350);
    const openList = await searchState();
    await browser(`document.querySelector('.search-hit[data-visit-id="${target.visit_id}"]').click()`);
    await sleep(800);
    const p = await detailProbe();
    const namesClipped = await browser("[...document.querySelectorAll('.driver-name')].filter(e=>e.scrollWidth>e.clientWidth+1).length");
    const searchBox = await browser(`(()=>{const r=document.querySelector('.map-search-box').getBoundingClientRect();
      const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
      const input=document.querySelector('.map-search input');
      return {l:Math.round(r.left),t:Math.round(r.top),r:Math.round(r.right),b:Math.round(r.bottom),
        reachable:hit===input||input.contains(hit)||hit?.closest('.map-search-box')!=null};})()`);
    assert.equal(p.pageScrollW, p.clientW, `no horizontal page scroll at ${width}`);
    assert.equal(p.pageScrollH, p.clientH, `no vertical page scroll at ${width}`);
    assert.equal(namesClipped, 0, `driver names fit the column at ${width}`);
    assert(searchBox.reachable, `the search input stays clickable at ${width}`);
    assert(!overlap(searchBox, p.toolsRect), `search box clear of the lasso tools at ${width}: ${JSON.stringify(searchBox)} vs ${JSON.stringify(p.toolsRect)}`);
    assert(!overlap(searchBox, p.rect), `search box clear of the details panel at ${width}`);
    assert(!overlap(p.toolsRect, p.selectionRect), `lasso tools clear of the selection bar at ${width}`);
    assert(p.rect.r <= p.clientW && p.rect.t >= 0 && p.rect.b <= p.clientH, `details panel on screen at ${width}`);
    assert(p.mapRect.w > 100, `the map keeps usable width at ${width}: ${p.mapRect.w}`);
    narrow.push({width, namesClipped, searchBox, details: p.rect, tools: p.toolsRect, selection: p.selectionRect, mapW: p.mapRect.w, listRect: openList.listRect});
    if (width === 820) await snapshot('15-narrow-820-details');
    await browser("document.querySelector('.stop-details header button').click()");
    await sleep(300);
    await setQuery('');
  }
  await saveJson('15-narrow.json', narrow);
  // a real drag at 820: find the stop, locate it, then insert it between two stops of another car
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  plan = await currentSolution(pid);
  // Both rows must share the viewport, and the source block must be the topmost rect under the pointer.
  const narrowDrag = await (async () => {
    for (const target of loaded(plan, 4)) {
      for (const source of loaded(plan, 3)) {
        if (source.id === target.id) continue;
        const rows = await showRows([source.id, target.id]);
        if (!rows.every(r => r.visible)) continue;
        const tOrder = orderOf(plan, target.id);
        const pair = await pickPair(tOrder, 1);
        if (!pair) continue;
        const sOrder = orderOf(plan, source.id);
        for (const moving of [sOrder[Math.floor(sOrder.length / 2)], ...sOrder]) {
          const box = await blockBox(moving, 0.5);
          if (box && box.exposed && box.sole === 1) return {target, source, pair, moving, from: box, tOrder, sOrder};
        }
      }
    }
    return null;
  })();
  assert(narrowDrag, 'a draggable source and an exposed target gap exist at 820');
  const {target: nTarget, source: narrowSource, pair: nPair, moving, from, tOrder, sOrder: sourceOrder} = narrowDrag;
  const expected = [...tOrder.slice(0, nPair.index), moving, ...tOrder.slice(nPair.index)];
  const preview = await dragPreview(from, nPair.box, '16-narrow-drag');
  assert.equal(preview.line?.driverId, nTarget.id, 'the insertion line is on the target row');
  assert(preview.overlay?.includes(`在 ${nameOf(plan, nPair.a)}、${nameOf(plan, nPair.b)} 之间`), `the overlay names the gap: ${preview.overlay}`);
  assert.deepEqual(preview.edges, [{id: nPair.a, cls: 'before'}, {id: nPair.b, cls: 'after'}], 'the two neighbouring blocks are marked');
  const narrowAfter = await waitVersion(pid, plan.id);
  assert.deepEqual(orderOf(narrowAfter, nTarget.id), expected, 'the 820px drag lands A -> X -> B');
  assert.deepEqual(orderOf(narrowAfter, narrowSource.id), sourceOrder.filter(id => id !== moving), 'the source route lost only X');
  await undoTo(pid, plan.id);
  await reload();
  plan = await currentSolution(pid);
  result.narrow = {widths: narrow.map(n => ({width: n.width, namesClipped: n.namesClipped, mapW: n.mapW, searchClearOfTools: !overlap(n.searchBox, n.tools), searchClearOfDetails: !overlap(n.searchBox, n.details)})),
    drag: {stop: moving, from: narrowSource.id, to: nTarget.id, expected, actual: orderOf(narrowAfter, nTarget.id), firstHit: true, undone: true}};
  console.log('NARROW OK', JSON.stringify({widths: narrow.map(n => n.width), drag: moving, to: nTarget.id}));

  // ===== RT-12 export the version under review: 101x31 solution, 11x4 summary =====
  result.stage = 'export';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(400);
  plan = await undoUntil(pid, solved.id);
  await reload();
  plan = await currentSolution(pid);
  // every stop must be on a car for the frozen 101-row contract
  if (plan.unserved.length) {
    const info = await readApi(`/projects/${pid}`);
    const cars = loaded(plan, 1);
    const moves = plan.unserved.map((u, i) => ({visit_id: u.visit_id, driver_id: cars[i % cars.length].id}));
    await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH', {moves, optimize: false}, info.version);
    await reload();
    plan = await currentSolution(pid);
  }
  const assigned = plan.drivers.flatMap(visitIds);
  assert.equal(assigned.length, 79, `all 79 stops are assigned before export: ${assigned.length}`);
  assert.equal(plan.unserved.length, 0, 'nothing left unassigned');
  const exportPreview = await readApi(`/projects/${pid}/export/preview`);
  assert.equal(exportPreview.project_id, pid, 'the preview belongs to this project');
  assert.equal(exportPreview.solution_id, plan.id, 'the preview exports the version under review');
  assert.equal(exportPreview.version_no, plan.version_no, 'the preview records the solution version');
  const exportDir = resolve(out, 'export-a');
  await mkdir(exportDir, {recursive: true});
  await cdp('Page.setDownloadBehavior', {behavior: 'allow', downloadPath: exportDir});
  await press('Download');
  const csv = {};
  for (const kind of ['solution', 'summary']) {
    const selector = `a[download][href$="/export/${kind}"]`;
    await wait(() => browser(`!!document.querySelector('${selector}')`), 'export link ' + kind);
    await browser(`document.querySelector('${selector}').click()`);
    const file = await wait(async () => (await readdir(exportDir)).find(name => name.includes(kind) && name.endsWith('.csv')), 'download ' + kind, 25000);
    const rows = parseCSV(await readFile(resolve(exportDir, file), 'utf8'));
    const header = rows[0], dataRows = rows.length - 1;
    const badWidth = rows.filter(r => r.length !== header.length).length;
    csv[kind] = {file, dataRows, columns: header.length, badWidthRows: badWidth};
    assert.equal(badWidth, 0, `every ${kind} row has the full width`);
    if (kind === 'solution') {
      assert.equal(header.length, 31, 'solution keeps the frozen 31 columns');
      assert.equal(dataRows, assigned.length + 2 * plan.drivers.length, 'solution rows = assigned + two depots per car');
      assert.equal(dataRows, 101, 'the daily sample exports 101 data rows');
      // every CSV line must come from this version: driver, stop number, order number and arrival clock
      const expectedRows = [];
      for (const d of [...plan.drivers].sort((x, y) => x.steps[0].arrival_min - y.steps[0].arrival_min || (x.seq ?? 0) - (y.seq ?? 0) || x.id - y.id)) {
        for (const s of d.steps) expectedRows.push([d.name, String(s.stop_number), s.visit_id == null ? '' : s.visit.name,
          d.is_placeholder ? '' : clock(s.arrival_min)]);
      }
      const actualRows = rows.slice(1).map(r => [r[0], r[2], r[3], r[13]]);
      assert.deepEqual(actualRows, expectedRows, 'all 101 rows match the recorded solution version');
      csv.solution.verifiedRows = actualRows.length;
    } else {
      assert.equal(header.length, 4, 'summary keeps 4 columns');
      assert.equal(dataRows, 11, 'summary has one row per driver');
      const expectedSummary = [...plan.drivers].sort((x, y) => (x.seq ?? 0) - (y.seq ?? 0) || x.id - y.id)
        .map(d => [d.name, String(d.steps.at(-1).arrival_min - d.steps[0].arrival_min), '', String(visitIds(d).length)]);
      const actualSummary = rows.slice(1).map(r => [r[0], r[1], '', r[3]]);
      assert.deepEqual(actualSummary, expectedSummary, 'summary names, minutes and stop counts match the version');
      csv.summary.verifiedRows = actualSummary.length;
    }
  }
  assert.equal(exportPreview.formats.solution.total, csv.solution.dataRows, 'preview total matches the solution CSV');
  assert.equal(exportPreview.formats.summary.total, csv.summary.dataRows, 'preview total matches the summary CSV');
  await snapshot('17-export');
  // a second version must produce different CSVs: the entry point follows the version under review
  const editInfo = await readApi(`/projects/${pid}`);
  const moveStop = assigned[0];
  const otherCar = loaded(plan, 1).find(d => !visitIds(d).includes(moveStop));
  await sendApi(`/solutions/${editInfo.current_solution}/steps`, 'PATCH', {moves: [{visit_id: moveStop, driver_id: otherCar.id}], optimize: false}, editInfo.version);
  await reloadExport(pid, plan.version_no + 1);
  const planB = await currentSolution(pid);
  assert.equal(planB.version_no, plan.version_no + 1, 'the export comparison edit created one version');
  const previewB = await readApi(`/projects/${pid}/export/preview`);
  assert.equal(previewB.solution_id, planB.id, 'the preview follows the new active version');
  const exportDirB = resolve(out, 'export-b');
  await mkdir(exportDirB, {recursive: true});
  await cdp('Page.setDownloadBehavior', {behavior: 'allow', downloadPath: exportDirB});
  await browser(`document.querySelector('a[download][href$="/export/solution"]').click()`);
  const fileB = await wait(async () => (await readdir(exportDirB)).find(name => name.includes('solution') && name.endsWith('.csv')), 'download solution B', 25000);
  const rowsB = parseCSV(await readFile(resolve(exportDirB, fileB), 'utf8'));
  assert.equal(rowsB.length - 1, 101, 'the second export keeps 101 rows');
  const rowFor = (rows, id) => rows.slice(1).find(r => r[3] === nameOf(planB, id));
  assert.equal(rowFor(rowsB, moveStop)[0], otherCar.name, 'the new CSV carries the moved stop on its new car');
  const rowsA = parseCSV(await readFile(resolve(exportDir, csv.solution.file), 'utf8'));
  assert.equal(rowFor(rowsA, moveStop)[0], plan.drivers.find(d => visitIds(d).includes(moveStop)).name, 'the first CSV still carries the old car');
  await saveJson('17-export.json', {project: pid, versionA: {solutionId: plan.id, versionNo: plan.version_no}, versionB: {solutionId: planB.id, versionNo: planB.version_no},
    csv, movedStop: moveStop, movedTo: otherCar.id, filesA: await readdir(exportDir), filesB: await readdir(exportDirB)});
  result.export = {projectId: pid, solutionId: plan.id, versionNo: plan.version_no, solution: csv.solution, summary: csv.summary,
    secondVersion: {solutionId: planB.id, versionNo: planB.version_no, rows: rowsB.length - 1, movedStop: moveStop, movedTo: otherCar.name},
    previewTotals: {solution: exportPreview.formats.solution.total, summary: exportPreview.formats.summary.total}};
  console.log('EXPORT OK', JSON.stringify({project: pid, version: plan.version_no, solution: `${csv.solution.dataRows}x${csv.solution.columns}`, summary: `${csv.summary.dataRows}x${csv.summary.columns}`, secondVersion: planB.version_no}));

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
console.log('RESULT', JSON.stringify({passed: result.passed, stage: result.stage, error: result.error?.message,
  search: result.search, swap: result.swap && {version: result.swap.version, perStop: result.swap.perStopVerified, undo: result.swap.undoRestored},
  reverse: result.reverse && {stops: result.reverse.stops, depots: result.reverse.depots, emptyDisabled: result.reverse.emptyDisabled, singleDisabled: result.reverse.singleDisabled},
  optimize: result.optimize && {othersIdentical: result.optimize.othersIdentical, undo: result.optimize.undoRestored},
  tip: result.tip, adr023: result.adr023 && {selected: result.adr023.selected, leaked: result.adr023.leaked.length},
  narrow: result.narrow && {widths: result.narrow.widths.map(w => w.width), dragFirstHit: result.narrow.drag.firstHit},
  export: result.export && {project: result.export.projectId, version: result.export.versionNo, solution: result.export.solution, summary: result.export.summary}}));