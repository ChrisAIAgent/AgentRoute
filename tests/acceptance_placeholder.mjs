// Usage: node tests/acceptance_placeholder.mjs BASE DEBUG_PORT LOAD_DIR OUT
// ADR-021 browser acceptance: 挂单号 (MTL-挂单号1) is a regular vehicle.
// PH-01 draft fleet regular + hide-empty + settings pattern, PH-02 solve participation,
// PH-03 rail chip drag-in, PH-04 cross-car drag-out + refresh + Undo, PH-05 single-car Optimize
// leaves others identical, PH-06 Swap per-stop, PH-07 Reverse with both depots,
// PH-08 zero-stop holder obeys regular empty-car rules incl. export, PH-09 export version parity
// (101x31 / 11x4, holder arrivals filled), PH-10 historical saved-flag plan reopen/activate/edit/export,
// PH-11 820px row menu reachable. Every action reads the order back from the API and undoes one version.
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
const approach = async (from, to) => {
  await mouse('mousePressed', from.x, from.y, 1);
  await mouse('mouseMoved', from.x + 6, from.y + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', from.x + (to.x - from.x) * i / 8, from.y + (to.y - from.y) * i / 8, 1); await sleep(25); }
  await sleep(160);
};
async function drag(from, to) { await approach(from, to); await mouse('mouseReleased', to.x, to.y, 0); await sleep(450); }
const hoverState = () => browser(`(()=>{const l=document.querySelector('.insert-line');
  const row=document.querySelector('.gantt-row:has(.insert-line)');
  return {line:l?{left:Math.round(l.getBoundingClientRect().left),gap:+l.dataset.gap,count:+l.dataset.count,driverId:+row.dataset.driverId}:null,
    target:document.querySelector('.gantt-driver.drop-target')?.querySelector('.driver-name')?.textContent??null};})()`);
async function dragOntoRow(from, track, driverId) {
  // dnd-kit edge auto-scroll can push the target row's depot out of the viewport mid-drag;
  // start at the axis origin and re-read rects each attempt, staying clear of the scroll edges.
  await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');gs.scrollLeft=0;return gs.scrollLeft;})()`);
  await sleep(250);
  for (const fraction of [0.98, 0.9, 0.75, 0.5, 0.25]) {
    const live = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
      const t=document.querySelector('.gantt-row[data-driver-id="${driverId}"] .gantt-track').getBoundingClientRect();
      return {left:gs.left,right:gs.right,track:{left:t.left,top:t.top,bottom:t.bottom,width:t.width}};})()`);
    const x = Math.max(live.left + 220, Math.min(live.right - 90, live.track.left + live.track.width * fraction));
    const to = {x, y: (live.track.top + live.track.bottom) / 2};
    await approach(from, to);
    const hover = await hoverState();
    if (hover.line && hover.line.driverId === driverId) {
      await mouse('mouseReleased', to.x, to.y, 0); await sleep(500);
      return hover.line.gap;
    }
    await escape();
    await mouse('mouseReleased', to.x, to.y, 0); await sleep(300);
    await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');gs.scrollLeft=0;return gs.scrollLeft;})()`);
    await sleep(200);
  }
  throw Error('no insertion preview on row ' + driverId);
}
const escape = async () => {
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await sleep(250);
};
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
async function exposedBox(visitId) {
  for (const fraction of [0.5, 0.25, 0.75]) {
    const box = await blockBox(visitId, fraction);
    if (box && box.exposed && box.sole === 1 && box.width >= 8) return box;
  }
  return null;
}
async function pickPair(route, minIndex = 1) {
  for (let k = minIndex; k < route.length; k++) {
    const box = await blockBox(route[k], 0.25);
    if (box && box.exposed && box.sole === 1 && box.width >= 8) return {a: route[k - 1], b: route[k], box, index: k};
  }
  return null;
}
const orderOf = (plan, driverId) => visitIds(plan.drivers.find(d => d.id === driverId));
const loaded = (plan, min = 3) => plan.drivers.filter(d => !d.is_placeholder && visitIds(d).length >= min);
const ROUTE_FIELDS = ['visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load', 'duration_min', 'distance_km'];
const routeFields = d => d.steps.map(s => Object.fromEntries(ROUTE_FIELDS.map(f => [f, s[f]])));
const othersSig = (plan, except) => JSON.stringify(plan.drivers.filter(d => !except.includes(d.id)).map(d => ({id: d.id, name: d.name, steps: routeFields(d)})));
const ownership = plan => plan.drivers.map(d => [d.id, visitIds(d)]);
async function undoTo(pid, solutionId) {
  await press('Undo');
  return wait(async () => { const s = await currentSolution(pid); return s.id === solutionId ? s : null; }, 'undo back to ' + solutionId, 20000);
}
async function moveOut(pid, ids) {
  const info = await readApi(`/projects/${pid}`);
  await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH', {moves: ids.map(id => ({visit_id: id, driver_id: null})), optimize: false}, info.version);
  await reload();
  return currentSolution(pid);
}
async function moveTo(pid, ids, driverId) {
  const info = await readApi(`/projects/${pid}`);
  await sendApi(`/solutions/${info.current_solution}/steps`, 'PATCH', {moves: ids.map(id => ({visit_id: id, driver_id: driverId})), optimize: false}, info.version);
  await reload();
  return currentSolution(pid);
}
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
  return {present:!!m,title:m?.querySelector('h2')?.textContent??null,
    options:[...(m?.querySelectorAll('.swap-options button')??[])].map(b=>({name:b.querySelector('strong').textContent,stops:b.querySelector('small').textContent,disabled:b.disabled}))};})()`);
async function waitVersion(pid, previousId, limit = 40000) {
  return wait(async () => { const s = await currentSolution(pid); return s.id !== previousId ? s : null; }, 'a new version after ' + previousId, limit);
}
const footerMetrics = () => browser("[...document.querySelectorAll('.footer-metrics span')].map(s=>s.textContent.trim()).slice(0,6)");
const rowState = id => browser(`(()=>{const r=document.querySelector('.gantt-row[data-driver-id="${id}"]');
  return {present:!!r,hidden:r?.classList.contains('row-hidden')??null,
    blocks:r?r.querySelectorAll('.gantt-block').length:0,
    depots:r?r.querySelectorAll('.depot').length:0,
    menu:!!r?.querySelector('.driver-menu')};})()`);
async function setHideEmpty(value) {
  await browser(`(()=>{const i=document.querySelector('.footer-toggles input');
    if(i.checked!==${value})i.click();return i.checked;})()`);
  await sleep(300);
  const state = await browser(`({checked:document.querySelector('.footer-toggles input').checked,ls:localStorage.getItem('chrisdispatch.hideEmpty')})`);
  assert.equal(state.checked, value, `hide-empty ${value}: ${JSON.stringify(state)}`);
  return state.checked === value;
}
const visibleRows = () => browser(`(()=>{const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
  return [...document.querySelectorAll('.gantt-row')].filter(r=>{const b=r.getBoundingClientRect();return b.top>=gs.top+27&&b.bottom<=gs.bottom+1;}).map(r=>+r.dataset.driverId);})()`);
async function gotoExport() {
  await press('Download');
  await wait(() => browser("!!document.querySelector('a[download][href$=\"/export/solution\"]')"), 'export links');
}
async function gotoPlan(id) {
  await coldLink(`#/p/${id}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===11"), 'plan rows ' + id);
  await sleep(400);
}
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
async function downloadCsv(dir, kind) {
  await mkdir(dir, {recursive: true});
  await cdp('Page.setDownloadBehavior', {behavior: 'allow', downloadPath: dir});
  await browser(`document.querySelector('a[download][href$="/export/${kind}"]').click()`);
  const file = await wait(async () => (await readdir(dir)).find(name => name.includes(kind) && name.endsWith('.csv')), 'download ' + kind, 25000);
  return {file, rows: parseCSV(await readFile(resolve(dir, file), 'utf8'))};
}
const HOLDER = 'MTL-挂单号1';

let pid = 0;
const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
const result = {passed: false, stage: 'init', holder: HOLDER};
try {
  await cdp('Page.enable'); await cdp('Network.enable'); await cdp('Page.bringToFront');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await coldLink('#/projects');
  await browser("localStorage.removeItem('chrisdispatch.scenes');localStorage.removeItem('chrisdispatch.split');localStorage.setItem('chrisdispatch.hideEmpty','0');true");

  // ===== PH-01 fresh import: the holder is a regular driver, empty-car rules apply =====
  result.stage = 'draft-regular';
  const project = await create('PH ' + stamp, load, 79, 11);
  pid = project.id;
  const draft = await currentSolution(pid);
  assert.equal(draft.status, 'draft', 'fresh project is a draft');
  assert.equal(draft.drivers.length, 11, '11 drivers imported');
  assert.equal(draft.drivers.filter(d => d.is_placeholder).length, 0, 'no driver auto-flagged by name');
  const holder = draft.drivers.find(d => d.name === HOLDER);
  assert(holder, 'the holder driver exists in the draft');
  const settings = await readApi(`/projects/${pid}/settings`);
  assert.equal(settings.settings.placeholder_driver_pattern, '', 'new projects save an empty pattern');
  await showRows([holder.id]);
  const holderRow = await rowState(holder.id);
  assert(holderRow.present && holderRow.depots === 2 && holderRow.blocks === 0, `holder draft row carries two depot marks: ${JSON.stringify(holderRow)}`);
  assert(holderRow.menu, 'the holder row offers the route menu like any regular car');
  assert((await footerMetrics())[0] === '11 辆车', 'footer counts the holder as a vehicle');
  assert(await setHideEmpty(true), 'hide-empty toggles on');
  await sleep(300);
  assert(!(await rowState(holder.id)).present, 'hide-empty removes the empty holder row like any empty car');
  assert(await setHideEmpty(false), 'hide-empty toggles off');
  await sleep(300);
  assert((await rowState(holder.id)).present, 'the holder row returns');
  await snapshot('01-draft');
  await saveJson('01-draft.json', {project: pid, holderId: holder.id, pattern: settings.settings.placeholder_driver_pattern, row: holderRow, metrics: await footerMetrics()});
  result.draft = {holderId: holder.id, pattern: '', row: holderRow};
  console.log('DRAFT REGULAR OK', JSON.stringify({holder: holder.id, depots: holderRow.depots}));

  // ===== PH-02 solve: the holder participates like any regular vehicle =====
  result.stage = 'solve-participation';
  const solved = await solve(project);
  const assigned0 = solved.drivers.flatMap(visitIds).length;
  assert.equal(assigned0 + solved.unserved.length, 79, 'stop universe invariant');
  const solvedHolder = solved.drivers.find(d => d.id === holder.id);
  assert(!solvedHolder.is_placeholder, 'the solved holder is not a placeholder');
  await snapshot('02-solved');
  await saveJson('02-solved.json', {id: solved.id, version: solved.version_no, routes: ownership(solved), holderStops: visitIds(solvedHolder), unserved: solved.unserved.map(u => u.visit_id)});
  result.solve = {solutionId: solved.id, assigned: assigned0, unserved: solved.unserved.length, holderStops: visitIds(solvedHolder).length};
  console.log('SOLVE OK', JSON.stringify(result.solve));

  // ===== PH-03 drag an unassigned stop onto the holder =====
  result.stage = 'drag-in';
  const donor = loaded(solved, 4).find(d => d.id !== holder.id);
  const donorBefore = orderOf(solved, donor.id);
  const incoming = donorBefore[donorBefore.length - 1];
  const parked = await moveOut(pid, [incoming]);
  assert.equal(parked.unserved.length, 1, 'one stop waits in the rail');
  const chipId = await browser("+document.querySelector('.rail-chip').dataset.visitId");
  assert.equal(chipId, incoming, 'the rail chip is the parked stop');
  const chipRect = await browser(`(()=>{const r=document.querySelector('.rail-chip').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  const [holderTrack] = await showRows([holder.id]);
  assert(holderTrack.visible, 'holder row visible for the drop');
  const holderBeforeIn = orderOf(parked, holder.id);
  const gapIn = await dragOntoRow(chipRect, holderTrack, holder.id);
  const expectedIn = [...holderBeforeIn]; expectedIn.splice(gapIn, 0, incoming);
  const afterIn = await wait(async () => { const s = await currentSolution(pid);
    return JSON.stringify(orderOf(s, holder.id)) === JSON.stringify(expectedIn) ? s : null; }, 'rail chip assigned to holder', 15000);
  assert.equal(afterIn.unserved.length, 0, 'the rail empties');
  assert.equal(afterIn.drivers.flatMap(visitIds).length, 79, 'all 79 stops assigned again');
  assert.deepEqual(orderOf(afterIn, donor.id), donorBefore.slice(0, -1), 'the donor keeps its remaining order');
  assert.deepEqual(orderOf(afterIn, holder.id), expectedIn, 'the holder receives the dragged stop at the previewed gap');
  await snapshot('03-drag-in');
  await saveJson('03-drag-in.json', {stop: incoming, from: donor.id, to: holder.id, gap: gapIn, holder: orderOf(afterIn, holder.id), version: afterIn.version_no});
  result.dragIn = {stop: incoming, holder: holder.id, gap: gapIn, version: afterIn.version_no};
  console.log('DRAG IN OK', JSON.stringify(result.dragIn));

  // ===== PH-04 drag the stop back out to another car, refresh, undo =====
  result.stage = 'drag-out';
  await showRows([holder.id]);
  const visible = await visibleRows();
  const target = loaded(afterIn, 3).find(d => d.id !== holder.id && visible.includes(d.id));
  assert(target, `a loaded target shares the viewport with the holder: ${JSON.stringify(visible)}`);
  const targetBefore = orderOf(afterIn, target.id);
  const pair = await pickPair(targetBefore, 1);
  assert(pair, 'an exposed insertion gap on the target car');
  const fromBox = await exposedBox(incoming);
  assert(fromBox, 'the holder stop block is grabbable');
  const expected = [...targetBefore]; expected.splice(pair.index, 0, incoming);
  await drag(fromBox, pair.box);
  const afterOut = await wait(async () => { const s = await currentSolution(pid);
    return JSON.stringify(orderOf(s, target.id)) === JSON.stringify(expected) ? s : null; }, 'cross-car drag lands in the gap', 15000);
  assert.deepEqual(orderOf(afterOut, holder.id), holderBeforeIn, 'the holder loses exactly that stop');
  assert.equal(afterOut.drivers.flatMap(visitIds).length, 79, 'assigned count unchanged by the move');
  await reload();
  const refreshed = await currentSolution(pid);
  assert.deepEqual(orderOf(refreshed, target.id), expected, 'the move survives a cold refresh');
  assert.deepEqual(orderOf(refreshed, holder.id), holderBeforeIn, 'the holder order survives the refresh');
  await snapshot('04-drag-out');
  const undoneOut = await undoTo(pid, afterIn.id);
  assert.deepEqual(orderOf(undoneOut, holder.id), expectedIn, 'Undo returns the stop to the holder');
  assert.deepEqual(orderOf(undoneOut, target.id), targetBefore, 'Undo restores the target order');
  await saveJson('04-drag-out.json', {stop: incoming, gap: pair.index, expected, refreshed: orderOf(refreshed, target.id), undo: orderOf(undoneOut, holder.id)});
  result.dragOut = {stop: incoming, gap: pair.index, persisted: true, undone: true};
  console.log('DRAG OUT OK', JSON.stringify(result.dragOut));

  // ===== PH-05 single-car Optimize on the holder leaves every other route identical =====
  result.stage = 'optimize-holder';
  const beforeOpt = await currentSolution(pid);
  const othersBefore = othersSig(beforeOpt, [holder.id]);
  await menuAction(holder.id, '单车优化');
  const afterOpt = await waitVersion(pid, beforeOpt.id);
  assert.equal(othersSig(afterOpt, [holder.id]), othersBefore, 'every other route keeps all served fields');
  await snapshot('05-optimized');
  const undoneOpt = await undoTo(pid, beforeOpt.id);
  assert.deepEqual(orderOf(undoneOpt, holder.id), orderOf(beforeOpt, holder.id), 'Undo restores the holder order');
  result.optimize = {version: afterOpt.version_no, othersIdentical: true, undone: true};
  console.log('OPTIMIZE HOLDER OK', JSON.stringify(result.optimize));

  // ===== PH-06 Swap the holder route with another car, per stop =====
  result.stage = 'swap-holder';
  const beforeSwap = await currentSolution(pid);
  const partner = loaded(beforeSwap, 3).find(d => d.id !== holder.id);
  const holderOrder = orderOf(beforeSwap, holder.id);
  const partnerOrder = orderOf(beforeSwap, partner.id);
  await menuAction(holder.id, '交换整线…');
  const modal = await swapState();
  assert(modal.present, 'swap modal opens from the holder menu');
  const option = modal.options.find(o => o.name === partner.name);
  assert(option && !option.disabled, `the partner is offered: ${JSON.stringify(modal.options)}`);
  await browser(`[...document.querySelectorAll('.swap-options button')].find(x=>x.querySelector('strong').textContent===${JSON.stringify(partner.name)}).click()`);
  const afterSwap = await waitVersion(pid, beforeSwap.id);
  assert.deepEqual(orderOf(afterSwap, holder.id), partnerOrder, 'the holder receives the partner stops in order');
  assert.deepEqual(orderOf(afterSwap, partner.id), holderOrder, 'the partner receives the holder stops in order');
  const swapSteps = afterSwap.drivers.find(d => d.id === holder.id).steps;
  assert.equal(swapSteps[0].visit_id, null, 'swap keeps the departure depot');
  assert.equal(swapSteps.at(-1).visit_id, null, 'swap keeps the return depot');
  assert.deepEqual(swapSteps.slice(1, -1).map(s => s.stop_number), partnerOrder.map((_, i) => i + 1), 'stop numbers renumber 1..n');
  await snapshot('06-swapped');
  const undoneSwap = await undoTo(pid, beforeSwap.id);
  assert.deepEqual(orderOf(undoneSwap, holder.id), holderOrder, 'Undo restores the holder route');
  assert.deepEqual(orderOf(undoneSwap, partner.id), partnerOrder, 'Undo restores the partner route');
  result.swap = {partner: partner.id, perStop: true, undone: true};
  console.log('SWAP HOLDER OK', JSON.stringify({partner: partner.id, stops: partnerOrder.length}));

  // ===== PH-07 Reverse the holder route, both depots kept =====
  result.stage = 'reverse-holder';
  const beforeRev = await currentSolution(pid);
  const revOrder = orderOf(beforeRev, holder.id);
  assert(revOrder.length >= 2, 'the holder carries enough stops to reverse');
  await menuAction(holder.id, '反序（保留首末仓）');
  const afterRev = await waitVersion(pid, beforeRev.id);
  assert.deepEqual(orderOf(afterRev, holder.id), [...revOrder].reverse(), 'service order reversed');
  const revSteps = afterRev.drivers.find(d => d.id === holder.id).steps;
  assert.equal(revSteps[0].visit_id, null, 'departure depot stays first');
  assert.equal(revSteps.at(-1).visit_id, null, 'return depot stays last');
  assert.equal(revSteps[0].stop_number, 0, 'departure keeps stop 0');
  assert.equal(revSteps.at(-1).stop_number, 999, 'return keeps stop 999');
  await snapshot('07-reversed');
  const undoneRev = await undoTo(pid, beforeRev.id);
  assert.deepEqual(orderOf(undoneRev, holder.id), revOrder, 'Undo restores the order');
  result.reverse = {stops: revOrder.length, depots: true, undone: true};
  console.log('REVERSE HOLDER OK', JSON.stringify(result.reverse));

  // ===== PH-08 zero-stop holder obeys the regular empty-car rules, export included =====
  result.stage = 'zero-holder';
  const beforeZero = await currentSolution(pid);
  const zeroIds = orderOf(beforeZero, holder.id);
  const zeroPlan = await moveOut(pid, zeroIds);
  assert.equal(zeroPlan.unserved.length, zeroIds.length, 'the holder stops wait in the rail');
  const zeroRow = await rowState(holder.id);
  assert.equal(zeroRow.depots, 2, 'the empty holder shows two depot marks');
  assert.equal(zeroRow.blocks, 0, 'the empty holder shows no service blocks');
  assert((await footerMetrics())[2] === `未分配 ${zeroIds.length}`, 'footer reports the rail count');
  assert(await setHideEmpty(true), 'hide-empty on');
  await sleep(300);
  assert(!(await rowState(holder.id)).present, 'the empty holder row is filtered like any empty car');
  assert(await setHideEmpty(false), 'hide-empty off');
  await sleep(300);
  const zeroMenu = await openMenu(holder.id);
  assert(zeroMenu.items.find(i => i.text === '单车优化').disabled, 'Optimize disabled on the empty holder');
  assert(zeroMenu.items.find(i => i.text === '反序（保留首末仓）').disabled, 'Reverse disabled on the empty holder');
  assert(!zeroMenu.items.find(i => i.text === '交换整线…').disabled, 'Swap stays offered like any regular car');
  await escape();
  await snapshot('08-zero-holder');
  await gotoExport();
  const zeroDir = resolve(out, 'export-zero');
  const zeroSolution = await downloadCsv(zeroDir, 'solution');
  const zeroSummary = await downloadCsv(zeroDir, 'summary');
  const holderRows = zeroSolution.rows.slice(1).filter(r => r[0] === HOLDER);
  assert.equal(holderRows.length, 2, 'the empty holder exports two depot rows');
  for (const r of holderRows) {
    assert(['0', '999'].includes(r[2]), 'depot rows keep stop 0 and 999');
    assert.equal(r[3], '', 'depot rows carry no order number');
    assert.notEqual(r[13], '', 'depot arrival is filled for a regular empty car');
    assert.equal(r[14], '', 'depot Start stays blank per the frozen contract');
    assert.equal(r[15], '', 'depot Finish stays blank per the frozen contract');
  }
  const holderSummary = zeroSummary.rows.slice(1).find(r => r[0] === HOLDER);
  assert.deepEqual(holderSummary, [HOLDER, '0', '0', '0'], 'summary reports the empty holder as 0/0/0');
  await saveJson('08-zero-holder.json', {stops: zeroIds, row: zeroRow, menu: zeroMenu.items, depotRows: holderRows, summary: holderSummary});
  await gotoPlan(pid);
  const refilled = await moveTo(pid, zeroIds, holder.id);
  assert.equal(refilled.unserved.length, 0, 'the stops return to the holder');
  result.zero = {stops: zeroIds.length, depotArrivals: holderRows.map(r => r[13]), summary: holderSummary};
  console.log('ZERO HOLDER OK', JSON.stringify(result.zero));

  // ===== PH-09 export parity: both CSVs come from the version under review =====
  result.stage = 'export-parity';
  const plan = await currentSolution(pid);
  const assigned = plan.drivers.flatMap(visitIds);
  assert.equal(assigned.length, 79, 'all 79 stops assigned before export');
  const preview = await readApi(`/projects/${pid}/export/preview`);
  assert.equal(preview.project_id, pid, 'preview belongs to this project');
  assert.equal(preview.solution_id, plan.id, 'preview exports the version under review');
  assert.equal(preview.version_no, plan.version_no, 'preview records the version');
  const dirA = resolve(out, 'export-a');
  await gotoExport();
  const csvA = {solution: await downloadCsv(dirA, 'solution'), summary: await downloadCsv(dirA, 'summary')};
  assert.equal(csvA.solution.rows[0].length, 31, 'solution keeps 31 columns');
  assert.equal(csvA.solution.rows.length - 1, 101, '101 data rows');
  assert.equal(csvA.summary.rows[0].length, 4, 'summary keeps 4 columns');
  assert.equal(csvA.summary.rows.length - 1, 11, '11 summary rows');
  const expectedRows = [];
  for (const d of [...plan.drivers].sort((x, y) => x.steps[0].arrival_min - y.steps[0].arrival_min || (x.seq ?? 0) - (y.seq ?? 0) || x.id - y.id))
    for (const s of d.steps) expectedRows.push([d.name, String(s.stop_number), s.visit_id == null ? '' : s.visit.name, clock(s.arrival_min)]);
  assert.deepEqual(csvA.solution.rows.slice(1).map(r => [r[0], r[2], r[3], r[13]]), expectedRows, 'every row matches the recorded version, holder arrivals included');
  const holderCsvRows = csvA.solution.rows.slice(1).filter(r => r[0] === HOLDER && r[3] !== '');
  assert(holderCsvRows.length > 0 && holderCsvRows.every(r => r[13] !== ''), 'holder service rows carry arrivals');
  const expectedSummary = [...plan.drivers].sort((x, y) => (x.seq ?? 0) - (y.seq ?? 0) || x.id - y.id)
    .map(d => [d.name, String(d.steps.at(-1).arrival_min - d.steps[0].arrival_min), '', String(visitIds(d).length)]);
  assert.deepEqual(csvA.summary.rows.slice(1).map(r => [r[0], r[1], '', r[3]]), expectedSummary, 'summary matches the version');
  assert.equal(preview.formats.solution.total, 101, 'preview total matches solution CSV');
  assert.equal(preview.formats.summary.total, 11, 'preview total matches summary CSV');
  await gotoPlan(pid);
  const editInfo = await readApi(`/projects/${pid}`);
  const moveStop = assigned[0];
  const otherCar = loaded(plan, 1).find(d => !visitIds(d).includes(moveStop));
  const planB = await moveTo(pid, [moveStop], otherCar.id);
  assert.equal(planB.version_no, plan.version_no + 1, 'the comparison edit created one version');
  const previewB = await readApi(`/projects/${pid}/export/preview`);
  assert.equal(previewB.solution_id, planB.id, 'preview follows the new active version');
  await gotoExport();
  const csvB = await downloadCsv(resolve(out, 'export-b'), 'solution');
  assert.equal(csvB.rows.length - 1, 101, 'second export keeps 101 rows');
  const rowFor = (rows, id) => rows.slice(1).find(r => r[3] === (planB.drivers.flatMap(d => d.steps).find(s => s.visit_id === id)?.visit?.name ?? String(id)));
  assert.equal(rowFor(csvB.rows, moveStop)[0], otherCar.name, 'new CSV carries the moved stop on its new car');
  assert.equal(rowFor(csvA.solution.rows, moveStop)[0], plan.drivers.find(d => visitIds(d).includes(moveStop)).name, 'first CSV keeps the old car');
  await snapshot('09-export');
  await saveJson('09-export.json', {versionA: {id: plan.id, no: plan.version_no}, versionB: {id: planB.id, no: planB.version_no},
    holderRows: holderCsvRows.length, filesA: await readdir(dirA)});
  result.export = {versionA: plan.version_no, versionB: planB.version_no, solution: '101x31', summary: '11x4', holderArrivals: holderCsvRows.length};
  console.log('EXPORT OK', JSON.stringify(result.export));

  // ===== PH-10 historical saved-flag plan: reopen, activate, edit, export =====
  result.stage = 'historical';
  const oldPid = 14;
  const oldInfo = await readApi(`/projects/${oldPid}`);
  const oldPlan = await readApi(`/solutions/${oldInfo.current_solution}`);
  const oldHolder = oldPlan.drivers.find(d => d.name === HOLDER);
  assert(oldHolder && !oldHolder.is_placeholder, 'the saved flag=1 snapshot reads as a regular vehicle');
  assert.equal(oldHolder.steps.length, 2, 'the historical empty holder keeps its two depots');
  assert.equal(oldPlan.drivers.flatMap(visitIds).length + oldPlan.unserved.length, 79, 'no stops parked into unserved');
  await coldLink(`#/p/${oldPid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===11"), 'old project timeline');
  await showRows([oldHolder.id]);
  const oldRow = await rowState(oldHolder.id);
  assert(oldRow.present && oldRow.depots === 2 && oldRow.menu, 'the historical holder renders as a regular empty car');
  assert((await footerMetrics())[0] === '11 辆车', 'historical footer counts 11 vehicles');
  await snapshot('10-old-reopen');
  await gotoExport();
  const oldDir = resolve(out, 'export-old');
  const oldSolution = await downloadCsv(oldDir, 'solution');
  const oldHolderRows = oldSolution.rows.slice(1).filter(r => r[0] === HOLDER);
  assert.equal(oldHolderRows.length, 2, 'historical holder exports two depot rows');
  assert(oldHolderRows.every(r => r[13] !== ''), 'historical depot arrivals are filled, not blanked by the old flag');
  const oldSummary = await downloadCsv(oldDir, 'summary');
  assert.deepEqual(oldSummary.rows.slice(1).find(r => r[0] === HOLDER), [HOLDER, '0', '0', '0'], 'historical summary 0/0/0');
  // activate the previous version, then edit the holder on the historical plan
  const history = await readApi(`/projects/${oldPid}/solutions`);
  const previous = history.items.find(h => h.version_no === oldPlan.version_no - 1);
  assert(previous, 'a previous version exists');
  const activated = await sendApi(`/solutions/${previous.id}/activate`, 'POST', null, oldInfo.version);
  const afterActivate = await readApi(`/projects/${oldPid}`);
  assert.equal(afterActivate.current_solution, previous.id, 'activate switches the version under review');
  const previewOld = await readApi(`/projects/${oldPid}/export/preview`);
  assert.equal(previewOld.solution_id, previous.id, 'export preview follows the activated version');
  await sendApi(`/solutions/${oldInfo.current_solution}/activate`, 'POST', null, afterActivate.version);
  await gotoPlan(oldPid);
  await showRows([oldHolder.id]);
  const oldVisible = await visibleRows();
  const oldPlanNow = await currentSolution(oldPid);
  const oldLoaded = loaded(oldPlanNow, 4).find(d => d.id !== oldHolder.id && oldVisible.includes(d.id));
  assert(oldLoaded, `a loaded historical car shares the viewport: ${JSON.stringify(oldVisible)}`);
  const oldOrder = orderOf(oldPlanNow, oldLoaded.id);
  const oldStop = oldOrder[oldOrder.length - 1];
  const oldFrom = await exposedBox(oldStop);
  assert(oldFrom, 'a historical stop block is grabbable');
  const [oldHolderTrack] = await showRows([oldHolder.id]);
  const oldGap = await dragOntoRow(oldFrom, oldHolderTrack, oldHolder.id);
  const oldExpected = [...orderOf(oldPlanNow, oldHolder.id)]; oldExpected.splice(oldGap, 0, oldStop);
  const oldAfter = await wait(async () => { const s = await currentSolution(oldPid);
    return JSON.stringify(orderOf(s, oldHolder.id)) === JSON.stringify(oldExpected) ? s : null; }, 'historical plan accepts a stop on the holder', 15000);
  assert.equal(oldAfter.drivers.find(d => d.id === oldHolder.id).is_placeholder, 0, 'the edited historical holder stays regular');
  await snapshot('11-old-edit');
  const oldPreview2 = await readApi(`/projects/${oldPid}/export/preview`);
  assert.equal(oldPreview2.solution_id, oldAfter.id, 'preview follows the edited historical version');
  await gotoExport();
  const oldCsv2 = await downloadCsv(resolve(out, 'export-old-edit'), 'solution');
  const oldHolderService = oldCsv2.rows.slice(1).filter(r => r[0] === HOLDER && r[3] !== '');
  assert.equal(oldHolderService.length, 1, 'the dragged stop exports on the holder');
  assert.notEqual(oldHolderService[0][13], '', 'its arrival is filled');
  await gotoPlan(oldPid);
  await undoTo(oldPid, oldInfo.current_solution);
  await saveJson('10-historical.json', {project: oldPid, reopened: oldInfo.current_solution, activated: previous.id,
    edited: oldAfter.id, stop: oldStop, holderRows: oldHolderRows, serviceRow: oldHolderService[0]});
  result.historical = {project: oldPid, reopened: oldInfo.current_solution, activated: previous.id, edited: oldAfter.id, undone: true};
  console.log('HISTORICAL OK', JSON.stringify(result.historical));

  // ===== PH-11 820px: the holder row menu stays reachable =====
  result.stage = 'narrow-menu';
  await coldLink(`#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===11"), 'back on the new project');
  await cdp('Emulation.setDeviceMetricsOverride', {width: 820, height: 648, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  const narrowHolder = (await currentSolution(pid)).drivers.find(d => d.name === HOLDER);
  const narrowMenu = await openMenu(narrowHolder.id);
  assert(narrowMenu.onScreen, `holder menu on screen at 820px: ${JSON.stringify(narrowMenu.rect)}`);
  assert(!narrowMenu.items.find(i => i.text === '单车优化').disabled, 'Optimize offered on the loaded holder at 820px');
  await snapshot('12-narrow-menu');
  await escape();
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  result.narrow = {width: 820, onScreen: narrowMenu.onScreen};
  console.log('NARROW OK', JSON.stringify(result.narrow));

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
  draft: result.draft, solve: result.solve, dragIn: result.dragIn, dragOut: result.dragOut, optimize: result.optimize,
  swap: result.swap, reverse: result.reverse, zero: result.zero, export: result.export, historical: result.historical, narrow: result.narrow}));