// Usage: node tests/acceptance_insert.mjs BASE DEBUG_PORT LOAD_DIR OUT
// INS-01 fixture, INS-02 cross-car middle insertion x3, INS-03 rail + drawer, INS-04 Shift group
// with refresh/Undo/Redo, INS-05 same-row forward/backward/first/last, INS-06 empty car,
// INS-07 dense overlap popover x3, INS-08 no-op + Escape, INS-09 view filters, INS-10 two-window conflict.
// Every drag records the screenshot and the preview reading BEFORE release, then reads the order back
// from the API: the preview and the submitted moves come from the same resolveLanding call.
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
async function press(label) { await wait(() => browser(`!!${button(label)}`), 'button ' + label); await browser(`${button(label)}.click()`); await sleep(300); }
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(15000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function sendApi(path, method, body, version) {
  const headers = {'content-type': 'application/json'}; if (version != null) headers['If-Match'] = String(version);
  const r = await fetch(base + '/api' + path, {method, headers, body: body == null ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(30000)});
  if (!r.ok) throw Error(`API ${method} ${path} -> ${r.status}: ${await r.text()}`); return r.json();
}
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
const mouse = (type, x, y, buttons = 0, modifiers = 0) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, modifiers, clickCount: type === 'mouseMoved' ? 0 : 1});
async function click(x, y, modifiers = 0) { await mouse('mousePressed', x, y, 1, modifiers); await sleep(30); await mouse('mouseReleased', x, y, 0, modifiers); await sleep(200); }
const approach = async (from, to) => {
  await mouse('mousePressed', from.x, from.y, 1);
  await mouse('mouseMoved', from.x + 6, from.y + 2, 1); await sleep(40);
  for (let i = 1; i <= 8; i++) { await mouse('mouseMoved', from.x + (to.x - from.x) * i / 8, from.y + (to.y - from.y) * i / 8, 1); await sleep(25); }
  await sleep(160);
};
const hoverState = () => browser(`(()=>{const o=document.querySelector('.drag-overlay'),l=document.querySelector('.insert-line');
  const row=document.querySelector('.gantt-row:has(.insert-line)');
  return {overlay:o?o.textContent.replace(/\\s+/g,' ').trim():null,
    line:l?{left:Math.round(l.getBoundingClientRect().left),gap:+l.dataset.gap,count:+l.dataset.count,driverId:+row.dataset.driverId}:null,
    target:document.querySelector('.gantt-driver.drop-target')?.querySelector('.driver-name')?.textContent??null,
    emptyHint:document.querySelector('.gantt-row[data-empty="1"] .row-drop-hint')?.textContent??null,
    edges:[...document.querySelectorAll('.gantt-block.edge-before,.gantt-block.edge-after')].map(b=>({id:+b.dataset.visitId,cls:b.className.includes('edge-before')?'before':'after'}))};})()`);
// The screenshot and the preview reading are taken while the button is still down: this is the
// "before release" evidence, and the same landing is what the release submits.
async function dragPreview(from, to, name) {
  await approach(from, to);
  const preview = await hoverState();
  if (name) { await snapshot(name); await saveJson(name + '.json', preview); }
  await mouse('mouseReleased', to.x, to.y, 0); await sleep(450);
  return preview;
}
async function drag(from, to) { await approach(from, to); await mouse('mouseReleased', to.x, to.y, 0); await sleep(450); }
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
  await sleep(600);
  return plan;
}
// Scroll the two rows a drag needs into the same viewport, the way a dispatcher would.
// The first wanted row must start below the sticky 28px axis, not under it.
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
// A block is only a usable drop target where it is the topmost element under the pointer AND the
// only block rect covering that point: dnd-kit ranks collisions by rect size, not by z-index.
const blockBox = (visitId, fraction = 0.5) => browser(`(()=>{const b=document.querySelector('.gantt-block[data-visit-id="${visitId}"]');if(!b)return null;
  const r=b.getBoundingClientRect(),gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
  if(r.top<gs.top+27||r.bottom>gs.bottom+1||r.left<gs.left+190)return null;
  const x=r.left+r.width*${fraction},y=r.top+r.height/2,hit=document.elementFromPoint(x,y);
  const sole=[...b.closest('.gantt-track').querySelectorAll('.gantt-block')].filter(o=>{const q=o.getBoundingClientRect();
    return x>=q.left&&x<=q.right&&y>=q.top&&y<=q.bottom;}).length;
  return {x,y,width:Math.round(r.width),left:Math.round(r.left),sole,exposed:hit===b||b.contains(hit)};})()`);
const chipBox = visitId => browser(`(()=>{const c=document.querySelector('.rail-chip[data-visit-id="${visitId}"]');if(!c)return null;
  const r=c.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()`);
const firstChip = () => browser(`(()=>{const c=document.querySelector('.rail-chip[data-visit-id]');if(!c)return null;
  const r=c.getBoundingClientRect();return {id:+c.dataset.visitId,x:r.left+r.width/2,y:r.top+r.height/2};})()`);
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
// The solver leaves several cars empty on the daily sample, so fixtures must be chosen by load.
const loaded = (plan, min = 3) => plan.drivers.filter(d => !d.is_placeholder && visitIds(d).length >= min);
async function targetRow(plan, exclude = [], minStops = 3, minIndex = 1) {
  for (const d of loaded(plan, minStops)) {
    if (exclude.includes(d.id)) continue;
    const rows = await showRows([d.id]);
    if (!rows.every(r => r.visible)) continue;
    const pair = await pickPair(orderOf(plan, d.id), minIndex);
    if (pair) return {driver: d, pair};
  }
  return null;
}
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
// A Shift selection survives Undo by design; single-stop stages must start from a clean anchor.
async function clearSelection() {
  await browser("[...document.querySelectorAll('.map-selection-panel button')].find(b=>b.textContent.trim()==='清空选择')?.click()");
  await sleep(200);
}

const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
const result = {passed: false, stage: 'init', crossCar: [], dense: [], groups: [], edges: [], conflict: null, persistence: null};
try {
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  await browser("localStorage.setItem('chrisdispatch.hideEmpty','0')");
  const project = await create('INS ' + stamp, load, 79, 11);
  const pid = project.id;
  let plan = await solve(project);
  result.project = {id: pid, solutionId: plan.id, versionNo: plan.version_no};
  await snapshot('01-solved');

  await browser("document.querySelector('.leaflet-control-zoom-in').click()");
  await wait(()=>browser("!!document.querySelector('.leaflet-zoom-anim')"),'animated map zoom in');
  await wait(()=>browser("!document.querySelector('.leaflet-zoom-anim')"),'map zoom in completed');
  await browser("document.querySelector('.leaflet-control-zoom-out').click()");
  await wait(()=>browser("!!document.querySelector('.leaflet-zoom-anim')"),'animated map zoom out');
  await wait(()=>browser("!document.querySelector('.leaflet-zoom-anim')"),'map zoom out completed');
  await sleep(350);
  await press('圈选');
  const corners=await browser(`(()=>{
    const map=document.querySelector('.map-canvas').getBoundingClientRect();
    for(const pin of document.querySelectorAll('.dispatch-marker:has(.map-stop)')){
      const r=pin.getBoundingClientRect(), x=r.x+r.width/2, y=r.bottom;
      const points=[[-55,-65],[55,-65],[0,75]].map(([dx,dy])=>({x:x+dx,y:y+dy}));
      if(points.every(p=>p.x>map.left+10&&p.x<map.right-10&&p.y>map.top+100&&p.y<map.bottom-35
        && !document.elementFromPoint(p.x,p.y)?.closest('.map-tools,.map-selection-panel,.leaflet-control,.stop-search')))return points;
    }
  })()`);
  assert(corners,'visible stop for polygon acceptance');
  for(const p of corners)await click(p.x,p.y);
  assert(await browser("!!document.querySelector('.lasso-start') && !!document.querySelector('.lasso-outline') && !document.querySelector('.lasso-shape')"),'open outline and marked start before closing');
  await snapshot('ui-open-outline');
  await click(corners[0].x,corners[0].y);
  await wait(()=>browser("document.querySelectorAll('.lasso-handle').length===6"),'editable polygon');
  const checkSelection=async()=>{
    const ids=await browser("[...document.querySelectorAll('.dispatch-marker.map-selected')].map(el=>+el.dataset.visitId)");
    const total=plan.drivers.flatMap(d=>d.steps).filter(s=>ids.includes(s.visit_id)).reduce((sum,s)=>sum+s.visit.load,0);
    const text=await browser("document.querySelector('.map-selection-panel strong').textContent");
    assert(text.includes(`已选 ${ids.length} 个停点 · 总货量 ${total}`));
    return ids;
  };
  const initial=await checkSelection();
  assert(initial.length>0);
  await drag(corners[1],{x:corners[0].x-25,y:corners[1].y+10});
  const edited=await checkSelection();
  assert.notDeepEqual(edited,initial,'moving polygon handle must update selected stops');
  await snapshot('ui-polygon');
  const escapeDrawing=async()=>{
    for(const type of ['keyDown','keyUp'])await cdp('Input.dispatchKeyEvent',{type,key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await wait(()=>browser("!document.querySelector('.lasso-mode,.lasso-shape,.lasso-outline,.map-selected') && !!document.querySelector('.gantt-scroll')"),'Escape exits drawing');
  };
  await escapeDrawing();
  await press('圈选');
  await escapeDrawing();
  const axis=await browser("(()=>{const e=document.querySelector('.gantt-scroll');return [e.clientWidth,e.scrollWidth]})()");
  assert(axis[1]<=axis[0]+4,JSON.stringify(axis));
  const waits=await browser("[...document.querySelectorAll('.route-wait')].map(el=>el.title)");
  assert(waits.length && waits.every(t=>t.includes('等待')));
  await snapshot('ui-overview');
  await saveJson('visual-checks',{axis,waits,initial});
  // Real modified clicks and pointer drops on two different source rows.
  const sample=loaded(plan,2).slice(0,2);
  await showRows(sample.map(d=>d.id));
  const picked=[];
  for(const driver of sample){
    for(const id of orderOf(plan,driver.id)){
      const box=await blockBox(id,0.5);
      if(box?.exposed){await click(box.x,box.y,picked.length?2:0);picked.push(id);break;}
    }
  }
  assert.equal(picked.length,2);
  assert.equal(await browser("document.querySelectorAll('.gantt-block.visit-selected').length"),2);
  for(const mode of ['best','optimize']){
    const target=sample[1], original=orderOf(plan,target.id);
    const source=await blockBox(picked[0],0.5);
    await mouse('mousePressed',source.x,source.y,1);
    await mouse('mouseMoved',source.x+8,source.y,1);
    await sleep(200);
    const box=await browser(`(()=>{const el=document.querySelector('.gantt-row[data-driver-id="${target.id}"] .driver-drop-actions>div:${mode==='best'?'first':'last'}-child');const r=el.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2}})()`);
    await mouse('mouseMoved',box.x,box.y,1);await sleep(500);
    const hover=await hoverState();
    assert(hover.overlay.includes(mode==='best'?'最佳插入':'优化该车'));
    await snapshot('ui-'+mode);
    await mouse('mouseReleased',box.x,box.y,0);
    const after=await wait(async()=>{const s=await currentSolution(pid);return s.id!==plan.id?s:null},mode);
    const order=orderOf(after,target.id);
    assert.deepEqual([...order].sort(),[...new Set([...original,...picked])].sort());
    if(mode==='best'){
      assert.equal(order.indexOf(picked[1]),order.indexOf(picked[0])+1);
      assert.deepEqual(order.filter(id=>!picked.includes(id)),original.filter(id=>!picked.includes(id)));
    }
    for(const d of plan.drivers.filter(d=>d.id!==target.id))assert.deepEqual(orderOf(after,d.id),orderOf(plan,d.id).filter(id=>!picked.includes(id)));
    await undoTo(pid,plan.id);
    plan=await currentSolution(pid);
    await clearSelection();
    for(const [i,id] of picked.entries()){const b=await blockBox(id,0.5);await click(b.x,b.y,i?2:0);}
  }
  await clearSelection();
  // Verify both assigned-only Optimize controls and the mixed-selection dialog.
  result.stage = 'local-optimize';
  const watchOptimize = () => browser(`(()=>{
    const fetchApi=window.fetch;
    window.localOptimizeRequests=[];
    window.fetch=async (...args)=>{
      const path=String(args[0]);
      const started=performance.now();
      const response=await fetchApi(...args);
      if(/\\/(optimize-routes|assign-and-optimize|steps)$/.test(path) && args[1]?.body){
        window.localOptimizeRequests.push({path, status:response.status, ms:performance.now()-started,
          body:JSON.parse(args[1].body)});
      }
      return response;
    };
  })()`);
  const driver = sample[0];
  const fields = (driver, plan) => plan.drivers.find(d=>d.id===driver.id).steps.map(({id, solution_id, ...step})=>step);
  const sameOtherDrivers = (before, after) => {
    for (const other of before.drivers.filter(d=>d.id!==driver.id)) assert.deepEqual(fields(other, after), fields(other, before));
  };
  const checkWrite = async (before, action, expectedOrder) => {
    const after = await wait(async()=>{const state=await currentSolution(pid);return state.id!==before.id && state;}, action);
    const request = await wait(()=>browser('window.localOptimizeRequests.at(-1)'), 'Optimize request recorded');
    assert(request.path.endsWith('/'+action) && request.status===200);
    assert.deepEqual(request.body.driver_ids, [driver.id]);
    assert.deepEqual(orderOf(after,driver.id).sort((a,b)=>a-b), [...expectedOrder].sort((a,b)=>a-b));
    sameOtherDrivers(before, after);
    await reload();
    assert.deepEqual(orderOf(await currentSolution(pid),driver.id), orderOf(after,driver.id));
    await snapshot('local-optimize-'+action+'-'+after.id);
    await undoTo(pid,before.id);
    return {request, solutionId:after.id, undo:true, refreshed:true};
  };
  result.localOptimize = {};
  await watchOptimize();
  await showRows([driver.id]);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driver.id}"] .driver-menu').click()`);
  await press('单车优化');
  result.localOptimize.menu = await checkWrite(plan, 'optimize-routes', orderOf(plan, driver.id));
  await watchOptimize();
  await showRows([driver.id]);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driver.id}"] .gantt-block').click()`);
  await press('Optimize 1 driver');
  result.localOptimize.footer = await checkWrite(plan, 'optimize-routes', orderOf(plan, driver.id));
  await clearSelection();
  const moved = orderOf(plan,driver.id).at(-1);
  const draft = await moveOut(pid,[moved]);
  await watchOptimize();
  await browser(`document.querySelector('.rail-chip[data-visit-id="${moved}"]').click()`);
  await press('Optimize');
  const index = draft.drivers.findIndex(d=>d.id===driver.id);
  await browser(`document.querySelectorAll('.local-optimize input').forEach((box,i)=>{if(i!==${index}&&box.checked)box.click();})`);
  await snapshot('local-optimize-target');
  await press('分配并优化');
  result.localOptimize.mixed = await checkWrite(draft, 'assign-and-optimize', orderOf(plan,driver.id));
  assert.deepEqual(result.localOptimize.mixed.request.body.visit_ids, [moved]);
  await clearSelection();
  await watchOptimize();
  await browser(`document.querySelector('.rail-chip[data-visit-id="${moved}"]').click()`);
  await browser("document.querySelector('.assign-driver-trigger').click()");
  await wait(()=>browser(`!!document.querySelector('.assign-driver-option[data-driver-id="${driver.id}"]')`), 'driver option');
  await browser(`document.querySelector('.assign-driver-option[data-driver-id="${driver.id}"]').click()`);
  await browser("document.querySelector('.map-selection-panel input[type=checkbox]').click()");
  await press('Assign');
  const assigned = await wait(async()=>{const state=await currentSolution(pid);return state.id!==draft.id && state;}, 'Assign without optimize');
  const patch = await wait(()=>browser('window.localOptimizeRequests.at(-1)'), 'Assign request recorded');
  assert(patch.path.endsWith('/steps') && patch.status===200 && patch.body.optimize===false);
  assert.deepEqual(orderOf(assigned, driver.id), [...orderOf(draft, driver.id),moved]);
  for (const other of draft.drivers.filter(d=>d.id!==driver.id)) {
    assert.deepEqual(orderOf(assigned, other.id), visitIds(other));
  }
  await undoTo(pid,draft.id);
  result.localOptimize.manualAssign = {request:patch, undo:true};
  await undoTo(pid,plan.id);
  await clearSelection();
  // ===== INS-02 cross-car middle insertion, three independent first-release attempts =====
  result.stage = 'cross-car';
  const real = plan.drivers.filter(d => !d.is_placeholder);
  for (let attempt = 1; attempt <= 3; attempt++) {
    plan = await currentSolution(pid);
    let chosen = null;
    for (let i = 0; i < real.length - 1 && !chosen; i++) {
      const source = plan.drivers.find(d => d.id === real[i].id), target = plan.drivers.find(d => d.id === real[i + 1].id);
      const sOrder = orderOf(plan, source.id), tOrder = orderOf(plan, target.id);
      if (sOrder.length < 2 || tOrder.length < 3) continue;
      const rows = await showRows([source.id, target.id]);
      if (!rows.every(r => r.visible)) continue;
      const pair = await pickPair(tOrder);
      if (!pair) continue;
      for (const vid of sOrder) {
        const from = await blockBox(vid, 0.5);
        if (from && from.exposed) { chosen = {source, target, moving: vid, pair, from, sOrder, tOrder}; break; }
      }
    }
    assert(chosen, `attempt ${attempt}: a visible source block and an exposed target gap`);
    const {source, target, moving, pair, from, sOrder, tOrder} = chosen;
    const preview = await dragPreview(from, pair.box, `02-cross-${attempt}-before-release`);
    const after = await wait(async () => { const s = await currentSolution(pid); return s.id !== plan.id ? s : null; }, 'cross-car new version');
    const order = orderOf(after, target.id);
    const at = order.indexOf(moving);
    const hit = at > 0 && order[at - 1] === pair.a && order[at + 1] === pair.b;
    const expected = [...tOrder.slice(0, pair.index), moving, ...tOrder.slice(pair.index)];
    const label = `在 ${nameOf(plan, pair.a)}、${nameOf(plan, pair.b)} 之间`;
    result.crossCar.push({attempt, moving, from: source.id, to: target.id, anchorA: pair.a, anchorB: pair.b,
      previewOverlay: preview.overlay, previewLine: preview.line, expected, actual: order,
      sourceAfter: orderOf(after, source.id), versionNo: [plan.version_no, after.version_no], firstHit: hit});
    assert.equal(preview.line?.driverId, target.id, `attempt ${attempt}: preview names the target row`);
    assert(preview.overlay?.includes(label), `attempt ${attempt}: preview reads "${label}", got ${preview.overlay}`);
    assert.deepEqual(preview.edges, [{id: pair.a, cls: 'before'}, {id: pair.b, cls: 'after'}], `attempt ${attempt}: both neighbours marked`);
    assert(hit, `attempt ${attempt}: read-back must be A -> X -> B, expected ${JSON.stringify(expected)} got ${JSON.stringify(order)}`);
    assert.deepEqual(order, expected, `attempt ${attempt}: whole target route`);
    assert(!orderOf(after, source.id).includes(moving), `attempt ${attempt}: stop left the source route`);
    assert.equal(after.version_no, plan.version_no + 1, `attempt ${attempt}: one release, one version`);
    await undoTo(pid, plan.id);
    await sleep(300);
  }
  assert.equal(result.crossCar.filter(r => r.firstHit).length, 3, 'cross-car middle insertion 3/3 on first release');
  await saveJson('02-cross-car.json', result.crossCar);
  console.log('CROSS CAR OK', JSON.stringify(result.crossCar.map(r => ({attempt: r.attempt, moving: r.moving, hit: r.firstHit, order: r.actual.slice(0, 6)}))));

  // ===== INS-03 from the unassigned rail and from the drawer =====
  result.stage = 'rail-and-drawer';
  plan = await currentSolution(pid);
  plan = await moveOut(pid, [orderOf(plan, loaded(plan, 2)[0].id)[1]]);
  const railChip = await wait(firstChip, 'a rail chip');
  const railSource = railChip.id;
  const railPick = await targetRow(plan);
  assert(railPick, 'rail target gap');
  const railTarget = railPick.driver, railPair = railPick.pair;
  const railPreview = await dragPreview(railChip, railPair.box, '03-rail-before-release');
  const railAfter = await wait(async () => { const s = await currentSolution(pid); return s.id !== plan.id ? s : null; }, 'rail insert version');
  const railOrder = orderOf(railAfter, railTarget.id);
  assert.deepEqual(railOrder, [...orderOf(plan, railTarget.id).slice(0, railPair.index), railSource, ...orderOf(plan, railTarget.id).slice(railPair.index)], 'rail chip lands between the two stops');
  assert(railPreview.overlay?.includes(`在 ${nameOf(plan, railPair.a)}、${nameOf(plan, railPair.b)} 之间`), `rail preview label: ${railPreview.overlay}`);
  result.rail = {moving: railSource, to: railTarget.id, expected: railOrder, preview: railPreview.overlay};
  await undoTo(pid, plan.id);

  plan = await currentSolution(pid);
  await browser("document.querySelector('.rail-count').click()");
  await wait(() => browser("!!document.querySelector('.unserved-drawer')"), 'unassigned drawer');
  const drawerSource = plan.unserved[0].visit_id;
  // the drawer is an overlay: pick the gap from what is actually exposed beside it
  const drawerPick = await targetRow(plan, [railTarget.id]);
  assert(drawerPick, 'drawer target gap');
  const drawerTarget = drawerPick.driver, drawerPair = drawerPick.pair;
  await browser(`(()=>{const e=document.querySelector('.drawer-item[data-visit-id="${drawerSource}"]');if(e)e.scrollIntoView({block:'center'});})()`);
  await sleep(250);
  const drawerBox = await browser(`(()=>{const e=document.querySelector('.drawer-item[data-visit-id="${drawerSource}"]');if(!e)return null;const r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()`);
  assert(drawerBox, 'drawer item visible');
  const drawerPreview = await dragPreview(drawerBox, drawerPair.box, '03-drawer-before-release');
  const drawerAfter = await wait(async () => { const s = await currentSolution(pid); return s.id !== plan.id ? s : null; }, 'drawer insert version');
  const drawerOrder = orderOf(drawerAfter, drawerTarget.id);
  assert.deepEqual(drawerOrder, [...orderOf(plan, drawerTarget.id).slice(0, drawerPair.index), drawerSource, ...orderOf(plan, drawerTarget.id).slice(drawerPair.index)], 'drawer item lands between the two stops');
  result.drawer = {moving: drawerSource, to: drawerTarget.id, expected: drawerOrder, preview: drawerPreview.overlay};
  await browser("document.querySelector('.unserved-drawer header button').click()");
  await undoTo(pid, plan.id);
  await saveJson('03-rail-drawer.json', {rail: result.rail, drawer: result.drawer});
  console.log('RAIL + DRAWER OK', JSON.stringify({rail: railSource, drawer: drawerSource}));

  // ===== INS-04 Shift closed interval, three stops move as one group =====
  result.stage = 'shift-group';
  plan = await currentSolution(pid);
  let groupPlan = null;
  for (let i = 0; i < real.length - 1 && !groupPlan; i++) {
    const source = plan.drivers.find(d => d.id === real[i].id), target = plan.drivers.find(d => d.id === real[i + 1].id);
    const sOrder = orderOf(plan, source.id), tOrder = orderOf(plan, target.id);
    if (sOrder.length < 5 || tOrder.length < 3) continue;
    const rows = await showRows([source.id, target.id]);
    if (!rows.every(r => r.visible)) continue;
    const pair = await pickPair(tOrder);
    const boxes = [];
    for (const vid of sOrder.slice(1, 4)) { const b = await blockBox(vid, 0.5); if (!b || !b.exposed) break; boxes.push({vid, ...b}); }
    if (pair && boxes.length === 3) groupPlan = {source, target, sOrder, tOrder, pair, boxes};
  }
  assert(groupPlan, 'a row with three exposed consecutive blocks and a target gap');
  const {source: gSource, target: gTarget, sOrder: gBefore, tOrder: gTargetBefore, pair: gPair, boxes} = groupPlan;
  const groupIds = boxes.map(b => b.vid);
  await click(boxes[0].x, boxes[0].y);
  await click(boxes[2].x, boxes[2].y, 8);
  const selection = await browser("[...document.querySelectorAll('.gantt-block.visit-selected')].map(b=>+b.dataset.visitId).sort((a,b)=>a-b)");
  assert.deepEqual(selection, [...groupIds].sort((a, b) => a - b), `Shift closes the interval in route order: ${JSON.stringify(selection)}`);
  await snapshot('04-shift-selection');
  // the details card is an overlay, so re-read the exposed geometry after the clicks
  const grabBox = await blockBox(groupIds[1], 0.5);
  const dropBox = await blockBox(gPair.b, 0.25);
  assert(grabBox?.exposed && dropBox?.exposed, 'group drag endpoints still exposed');
  const groupPreview = await dragPreview(grabBox, dropBox, '04-group-before-release');
  const groupAfter = await wait(async () => { const s = await currentSolution(pid); return s.id !== plan.id ? s : null; }, 'group new version');
  const groupOrder = orderOf(groupAfter, gTarget.id);
  const expectedGroup = [...gTargetBefore.slice(0, gPair.index), ...groupIds, ...gTargetBefore.slice(gPair.index)];
  assert.deepEqual(groupOrder, expectedGroup, `group read-back must be A -> X -> Y -> Z -> B`);
  assert.deepEqual(orderOf(groupAfter, gSource.id), gBefore.filter(id => !groupIds.includes(id)), 'the whole group left the source row');
  assert.equal(groupAfter.version_no, plan.version_no + 1, 'one release, one version for the group');
  assert.equal(groupPreview.line?.count, 3, 'the insertion line carries the group size');
  assert(groupPreview.overlay?.startsWith('3 个停点成组'), `overlay announces the group: ${groupPreview.overlay}`);
  result.groups.push({kind: 'cross-car', ids: groupIds, from: gSource.id, to: gTarget.id, expected: expectedGroup, actual: groupOrder, preview: groupPreview.overlay});
  // server numbers, not local guesses
  const movedStep = groupAfter.drivers.find(d => d.id === gTarget.id).steps.find(s => s.visit_id === groupIds[0]);
  const rendered = await browser(`(()=>{const b=document.querySelector('.gantt-block[data-visit-id="${groupIds[0]}"]');
    return {title:b?.title??null,footer:document.querySelector('.footer-metrics')?.textContent.replace(/\\s+/g,' ').trim()??null};})()`);
  assert(rendered.title?.includes(movedStep.visit.name), 'the moved block renders the server visit');
  assert(rendered.footer?.includes(groupAfter.metrics.total_distance_km.toFixed(2)), `footer distance comes from the server: ${rendered.footer} vs ${groupAfter.metrics.total_distance_km}`);
  result.serverValues = {visitId: groupIds[0], arrivalMin: movedStep.arrival_min, distanceKm: movedStep.distance_km, totalKm: groupAfter.metrics.total_distance_km, warnings: groupAfter.warnings.length, footer: rendered.footer};
  await browser("document.querySelector('.stop-details header button')?.click()");
  await sleep(250);
  // refresh keeps it, one Undo restores both rows, one Redo brings the group back
  await reload();
  const refreshed = await currentSolution(pid);
  assert.deepEqual(orderOf(refreshed, gTarget.id), expectedGroup, 'group order survives a refresh');
  const undone = await undoTo(pid, plan.id);
  assert.deepEqual(orderOf(undone, gTarget.id), gTargetBefore, 'one Undo restores the target row');
  assert.deepEqual(orderOf(undone, gSource.id), gBefore, 'one Undo restores the source row');
  await press('Redo');
  const redone = await wait(async () => { const s = await currentSolution(pid); return s.id === groupAfter.id ? s : null; }, 'redo the group');
  assert.deepEqual(orderOf(redone, gTarget.id), expectedGroup, 'one Redo re-applies the whole group');
  result.persistence = {refreshed: true, undoRestoredBoth: true, redoRestored: true, solutionId: groupAfter.id, versionNo: groupAfter.version_no};
  await snapshot('04-group-after-redo');
  await undoTo(pid, plan.id);
  console.log('SHIFT GROUP OK', JSON.stringify({ids: groupIds, to: gTarget.id, order: groupOrder.slice(0, 8), undo: true, redo: true}));

  // ===== INS-05 same row forward / backward, first and last =====
  result.stage = 'same-row';
  await clearSelection();
  plan = await currentSolution(pid);
  let rowDriver = null;
  for (const candidate of real) {
    const d = plan.drivers.find(x => x.id === candidate.id);
    if (visitIds(d).length < 6) continue;
    const rows = await showRows([d.id]);
    if (rows.every(r => r.visible)) { rowDriver = d; break; }
  }
  assert(rowDriver, 'a visible row with at least six stops');
  const rowOrder = orderOf(plan, rowDriver.id);
  const cases = [
    {name: 'forward', moving: rowOrder[1], anchor: rowOrder[4], fraction: 0.75},
    {name: 'backward', moving: rowOrder[4], anchor: rowOrder[1], fraction: 0.25},
    {name: 'first', moving: rowOrder[3], anchor: rowOrder[0], fraction: 0.25},
    {name: 'last', moving: rowOrder[2], anchor: rowOrder[rowOrder.length - 1], fraction: 0.75},
  ];
  for (const item of cases) {
    const before = await currentSolution(pid);
    const order = orderOf(before, rowDriver.id);
    const rest = order.filter(id => id !== item.moving);
    const anchorIndex = rest.indexOf(item.anchor);
    const after = item.fraction > 0.5 ? anchorIndex + 1 : anchorIndex;
    const expected = [...rest.slice(0, after), item.moving, ...rest.slice(after)];
    await showRows([rowDriver.id]);
    const from = await blockBox(item.moving, 0.5);
    const to = await blockBox(item.anchor, item.fraction);
    assert(from?.exposed && to?.exposed && to.sole === 1, `${item.name}: both blocks exposed and the target unambiguous`);
    const preview = await dragPreview(from, to, `05-${item.name}-before-release`);
    const next = await wait(async () => { const s = await currentSolution(pid); return s.id !== before.id ? s : null; }, item.name + ' version');
    const actual = orderOf(next, rowDriver.id);
    assert.deepEqual(actual, expected, `${item.name}: expected ${JSON.stringify(expected)} got ${JSON.stringify(actual)}`);
    assert.equal(next.version_no, before.version_no + 1, `${item.name}: one version`);
    result.edges.push({case: item.name, moving: item.moving, anchor: item.anchor, expected, actual, preview: preview.overlay});
    await undoTo(pid, before.id);
  }
  await saveJson('05-same-row.json', result.edges);
  console.log('SAME ROW OK', JSON.stringify(result.edges.map(e => ({case: e.case, moving: e.moving}))));

  // ===== INS-06 empty car takes the whole row =====
  result.stage = 'empty-car';
  plan = await currentSolution(pid);
  const cars = loaded(plan, 1);
  const emptyVictim = cars[cars.length - 1];
  const emptied = await moveOut(pid, orderOf(plan, emptyVictim.id));
  await clearSelection();
  const emptyRow = emptied.drivers.find(d => d.id === emptyVictim.id);
  assert.equal(visitIds(emptyRow).length, 0, 'fixture car is empty');
  await showRows([emptyVictim.id]);
  assert.equal(await browser(`document.querySelector('.gantt-row[data-driver-id="${emptyVictim.id}"]').dataset.empty`), '1', 'the row reports itself empty');
  const emptyTrack = await browser(`(()=>{const r=document.querySelector('.gantt-row[data-driver-id="${emptyVictim.id}"] .gantt-track').getBoundingClientRect();
    return {x:r.left+r.width*0.4,y:r.top+r.height/2};})()`);
  const emptyChip = await wait(firstChip, 'a rail chip for the empty car');
  const emptyChipId = emptyChip.id;
  const emptyPreview = await dragPreview(emptyChip, emptyTrack, '06-empty-before-release');
  const emptyAfter = await wait(async () => { const s = await currentSolution(pid); return s.id !== emptied.id ? s : null; }, 'empty car version');
  assert.deepEqual(orderOf(emptyAfter, emptyVictim.id), [emptyChipId], 'the empty car takes the stop at position 1');
  assert(emptyPreview.overlay?.includes('空车首位'), `empty preview: ${emptyPreview.overlay}`);
  assert(emptyPreview.emptyHint?.includes('整行落点'), `the empty row offers a whole-row landing while dragging: ${emptyPreview.emptyHint}`);
  result.emptyCar = {driverId: emptyVictim.id, moving: emptyChipId, hint: emptyPreview.emptyHint, preview: emptyPreview.overlay};
  await undoTo(pid, emptied.id);
  await undoTo(pid, plan.id);
  console.log('EMPTY CAR OK', JSON.stringify(result.emptyCar));

  // ===== INS-07 dense overlap popover names the member and the edge, three first-release attempts =====
  result.stage = 'dense';
  plan = await currentSolution(pid);
  const clusterDriver = loaded(plan, 3)[0];
  const three = orderOf(plan, clusterDriver.id).slice(0, 3);
  const coord = plan.drivers.flatMap(d => d.steps).find(s => s.visit_id === three[0]).visit;
  let version = (await readApi(`/projects/${pid}`)).version;
  for (const vid of three) { const r = await sendApi(`/visits/${vid}`, 'PATCH', {duration_min: 1, lat: coord.lat, lng: coord.lng}, version); version = r.version ?? (await readApi(`/projects/${pid}`)).version; }
  await reload();
  plan = await currentSolution(pid);
  const clusterOrder = orderOf(plan, clusterDriver.id);
  const member = clusterOrder[1];
  if (!plan.unserved.length) plan = await moveOut(pid, [orderOf(plan, loaded(plan, 1).find(d => d.id !== clusterDriver.id).id)[0]]);
  const denseChip = await wait(firstChip, 'a rail chip for the dense drop');
  const denseSource = denseChip.id;
  await showRows([clusterDriver.id]);
  for (let attempt = 1; attempt <= 3; attempt++) {
    const before = await currentSolution(pid);
    const order = orderOf(before, clusterDriver.id);
    const at = order.indexOf(member);
    const edge = attempt % 2 ? 'before' : 'after';
    await browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${clusterDriver.id}"]');
      const b=[...row.querySelectorAll('.cluster-badge')].find(x=>+x.textContent>=3);if(b)b.click();})()`);
    await wait(() => browser(`!!document.querySelector('.cluster-popover .cluster-item[data-visit-id="${member}"]')`), 'popover member ' + member);
    const stillOpen = await browser("!!document.querySelector('.cluster-popover')");
    assert(stillOpen, 'the popover survives the drag press');
    const edgeBox = await browser(`(()=>{const row=[...document.querySelectorAll('.cluster-popover .cluster-row')]
        .find(r=>r.querySelector('.cluster-item').dataset.visitId==='${member}');
      const e=row.querySelectorAll('.cluster-edge')[${edge === 'before' ? 0 : 1}];const r=e.getBoundingClientRect();
      return {x:r.left+r.width/2,y:r.top+r.height/2,label:e.textContent.trim()};})()`);
    const source = await wait(() => chipBox(denseSource), 'dense source chip');
    const preview = await dragPreview(source, edgeBox, `07-dense-${attempt}-before-release`);
    const after = await wait(async () => { const s = await currentSolution(pid); return s.id !== before.id ? s : null; }, 'dense version ' + attempt);
    const actual = orderOf(after, clusterDriver.id);
    const rest = order.filter(id => id !== denseSource);
    const index = rest.indexOf(member) + (edge === 'after' ? 1 : 0);
    const expected = [...rest.slice(0, index), denseSource, ...rest.slice(index)];
    const hit = JSON.stringify(actual) === JSON.stringify(expected);
    result.dense.push({attempt, edge, member, moving: denseSource, expected, actual, preview: preview.overlay, firstHit: hit});
    assert(hit, `dense attempt ${attempt} (${edge} ${member}): expected ${JSON.stringify(expected)} got ${JSON.stringify(actual)}`);
    assert.equal(after.version_no, before.version_no + 1, `dense attempt ${attempt}: one version`);
    await undoTo(pid, before.id);
    await sleep(250);
  }
  assert.equal(result.dense.filter(r => r.firstHit).length, 3, 'dense popover drop 3/3 on first release');
  await saveJson('07-dense.json', result.dense);
  console.log('DENSE OK', JSON.stringify(result.dense.map(r => ({attempt: r.attempt, edge: r.edge, hit: r.firstHit}))));

  // ===== INS-08 dropping back in place and cancelling create no version =====
  result.stage = 'no-op';
  await clearSelection();
  plan = await currentSolution(pid);
  let noopDriver = null, noopBox = null, noopVid = null, cancelTo = null;
  for (const d of loaded(plan, 4)) {
    await showRows([d.id]);
    const exposed = [];
    for (const vid of orderOf(plan, d.id)) {
      const b = await blockBox(vid, 0.5);
      if (b?.exposed && b.sole === 1) exposed.push({vid, b});
      if (exposed.length >= 2) break;
    }
    if (exposed.length >= 2) {
      noopDriver = d; noopVid = exposed[0].vid; noopBox = exposed[0].b;
      cancelTo = await blockBox(exposed[1].vid, 0.75);
      if (cancelTo?.exposed && cancelTo.sole === 1) break;
      cancelTo = null;
    }
  }
  assert(noopDriver && cancelTo, 'two exposed blocks for the no-op and cancel drags');
  const noopOrder = orderOf(plan, noopDriver.id);
  await drag(noopBox, noopBox);
  await sleep(600);
  assert.equal((await currentSolution(pid)).id, plan.id, 'dropping a stop back on itself creates no version');
  const cancelFrom = await blockBox(noopVid, 0.5);
  assert(cancelFrom?.exposed, 'cancel drag source exposed');
  await approach(cancelFrom, cancelTo);
  await cdp('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await cdp('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  await sleep(200);
  const cancelled = await hoverState();
  await mouse('mouseReleased', cancelTo.x, cancelTo.y, 0);
  await sleep(600);
  assert.equal((await currentSolution(pid)).id, plan.id, 'Escape cancels the drag without a version');
  assert.equal(cancelled.line, null, 'cancel clears the insertion preview');
  assert.equal(cancelled.overlay, null, 'cancel clears the drag overlay');
  result.noop = {selfDrop: true, escapeCancel: true, solutionId: plan.id};
  console.log('NO-OP OK', JSON.stringify(result.noop));

  // ===== INS-09 view filters never change the server position semantics =====
  // Fixed ids: a visible draggable X on one car, the A/B gap on another, an emptied row the filter
  // drops, and a hidden route whose stops must keep their order on the server.
  result.stage = 'filters';
  const preFilter = await currentSolution(pid);
  const filterCars = loaded(preFilter, 1);
  const filterVictim = filterCars[filterCars.length - 1];
  plan = await moveOut(pid, orderOf(preFilter, filterVictim.id));
  await clearSelection();
  const hiddenRoute = loaded(plan, 3).find(d => d.id !== filterVictim.id);
  assert(hiddenRoute, 'a loaded route to hide');
  await browser(`document.querySelector('.gantt-row[data-driver-id="${hiddenRoute.id}"] .driver-eye:not(.route-lock)').click()`);
  await sleep(300);
  assert.equal(await browser(`document.querySelector('.gantt-row[data-driver-id="${hiddenRoute.id}"]').classList.contains('row-hidden')`), true, 'the eye toggle hides the route');
  const hiddenOrder = orderOf(plan, hiddenRoute.id);
  const rowsBefore = await browser("document.querySelectorAll('.gantt-row').length");
  const toggleEmpty = checked => browser(`(()=>{const c=[...document.querySelectorAll('.plan-footer input[type=checkbox]')].find(i=>i.closest('label')?.textContent.includes('隐藏空车'));if(c&&c.checked!==${checked})c.click();})()`);
  await toggleEmpty(true);
  await sleep(400);
  const filteredRows = await browser("document.querySelectorAll('.gantt-row').length");
  assert.equal(filteredRows, loaded(plan, 1).length, 'only loaded cars survive the empty-car filter');
  assert(filteredRows < rowsBefore, 'the filter actually removed rows');
  assert.equal(await browser(`!!document.querySelector('.gantt-row[data-driver-id="${filterVictim.id}"]')`), false, 'the emptied row is filtered out');
  let fx = null;
  for (const target of loaded(plan, 3)) {
    if (target.id === hiddenRoute.id) continue;
    const tOrder = orderOf(plan, target.id);
    for (const source of loaded(plan, 2)) {
      if (source.id === target.id || source.id === hiddenRoute.id) continue;
      const sOrder = orderOf(plan, source.id);
      const rows = await showRows([source.id, target.id]);
      if (!rows.every(r => r.visible)) continue;
      const pair = await pickPair(tOrder);
      if (!pair) continue;
      for (const vid of sOrder) {
        const b = await blockBox(vid, 0.5);
        if (!b?.exposed || b.sole !== 1) continue;
        const drag = await browser(`(()=>{const e=document.querySelector('.gantt-block[data-visit-id="${vid}"]');
          return {roledescription:e.getAttribute('aria-roledescription'),disabled:e.getAttribute('aria-disabled'),hiddenRow:e.closest('.gantt-row').classList.contains('row-hidden')};})()`);
        if (drag.roledescription === 'draggable' && drag.disabled === 'false' && !drag.hiddenRow) { fx = {target, source, tOrder, sOrder, pair, moving: vid, from: b, drag}; break; }
      }
      if (fx) break;
    }
    if (fx) break;
  }
  assert(fx, 'under the filter: a visible draggable source and an exposed A/B gap on another car');
  const {target: fTarget, source: fSource, tOrder, sOrder, pair: fPair, moving: fMoving, from: fFrom} = fx;
  const filterBefore = await currentSolution(pid);
  const othersBefore = Object.fromEntries(filterBefore.drivers.map(d => [d.id, visitIds(d)]));
  const filterPreview = await dragPreview(fFrom, fPair.box, '08-filter-before-release');
  assert.equal(filterPreview.line?.driverId, fTarget.id, 'the filtered preview names the target row');
  assert(filterPreview.overlay?.includes(`在 ${nameOf(filterBefore, fPair.a)}、${nameOf(filterBefore, fPair.b)} 之间`), `filtered preview label: ${filterPreview.overlay}`);
  assert.deepEqual(filterPreview.edges, [{id: fPair.a, cls: 'before'}, {id: fPair.b, cls: 'after'}], 'the filtered preview marks both neighbours');
  const filterAfter = await wait(async () => { const s = await currentSolution(pid); return s.id !== filterBefore.id ? s : null; }, 'filtered version');
  const filterExpected = [...tOrder.slice(0, fPair.index), fMoving, ...tOrder.slice(fPair.index)];
  const filterActual = orderOf(filterAfter, fTarget.id);
  assert.deepEqual(filterActual, filterExpected, `filtered read-back must be A -> X -> B: ${JSON.stringify(filterExpected)} got ${JSON.stringify(filterActual)}`);
  assert.deepEqual(orderOf(filterAfter, fSource.id), sOrder.filter(id => id !== fMoving), 'the source route lost only X');
  const othersUnchanged = filterAfter.drivers.filter(d => d.id !== fTarget.id && d.id !== fSource.id)
    .every(d => JSON.stringify(visitIds(d)) === JSON.stringify(othersBefore[d.id]));
  assert(othersUnchanged, 'every other route keeps its order, including the filtered and hidden ones');
  assert.deepEqual(orderOf(filterAfter, hiddenRoute.id), hiddenOrder, 'the hidden route keeps its stops in order');
  assert.equal(filterAfter.version_no, filterBefore.version_no + 1, 'one release, one version under the filter');
  await snapshot('08-filter-after');
  result.filters = {rowsShown: filteredRows, rowsBefore, moving: fMoving, sourceDriver: fSource.id, targetDriver: fTarget.id,
    anchorA: fPair.a, anchorB: fPair.b, hiddenRoute: hiddenRoute.id, hiddenRouteOrder: hiddenOrder, filteredOutRow: filterVictim.id,
    sourceDraggable: fx.drag, expected: filterExpected, actual: filterActual, othersUnchanged,
    preview: filterPreview.overlay, versionNo: [filterBefore.version_no, filterAfter.version_no]};
  await saveJson('08-filter.json', result.filters);
  const filterUndone = await undoTo(pid, filterBefore.id);
  assert.deepEqual(orderOf(filterUndone, fTarget.id), tOrder, 'Undo restores the target route under the filter');
  assert.deepEqual(orderOf(filterUndone, fSource.id), sOrder, 'Undo restores the source route under the filter');
  await toggleEmpty(false);
  await sleep(300);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${hiddenRoute.id}"] .driver-eye:not(.route-lock)').click()`);
  await sleep(250);
  await undoTo(pid, preFilter.id);
  console.log('FILTERS OK', JSON.stringify({moving: fMoving, from: fSource.id, to: fTarget.id, anchors: [fPair.a, fPair.b], rowsShown: filteredRows, othersUnchanged}));

  // ===== INS-10 a second window wins the version; the preview clears and the plan reloads =====
  result.stage = 'conflict';
  await clearSelection();
  plan = await currentSolution(pid);
  let conflictDriver = null, conflictFrom = null, conflictTo = null;
  for (const d of loaded(plan, 4)) {
    await showRows([d.id]);
    const exposed = [];
    for (const vid of orderOf(plan, d.id)) {
      const b = await blockBox(vid, 0.5);
      if (b?.exposed && b.sole === 1) exposed.push({vid, b});
      if (exposed.length >= 2) break;
    }
    if (exposed.length < 2) continue;
    const to = await blockBox(exposed[1].vid, 0.75);
    if (to?.exposed && to.sole === 1) { conflictDriver = d; conflictFrom = exposed[0].b; conflictTo = to; break; }
  }
  assert(conflictDriver, 'conflict drag blocks exposed');
  const conflictOrder = orderOf(plan, conflictDriver.id);
  const otherWindow = await readApi(`/projects/${pid}`);
  const winner = await sendApi(`/solutions/${otherWindow.current_solution}/steps`, 'PATCH',
    {moves: [{visit_id: conflictOrder[conflictOrder.length - 1], driver_id: conflictDriver.id, position: 1}], optimize: false}, otherWindow.version);
  await approach(conflictFrom, conflictTo);
  const duringConflict = await hoverState();
  await mouse('mouseReleased', conflictTo.x, conflictTo.y, 0);
  const alert = await wait(() => browser("document.querySelector('[role=alert] p')?.textContent??null"), 'conflict message');
  await sleep(900);
  const cleared = await hoverState();
  const reloaded = await browser(`(()=>{const b=document.querySelector('.gantt-block[data-visit-id="${conflictOrder[conflictOrder.length - 1]}"]');
    const row=b?.closest('.gantt-row');return {driverId:row?+row.dataset.driverId:null,seq:b?.querySelector('strong')?.textContent??null};})()`);
  assert.equal(alert, '方案已被其他窗口修改', `conflict message: ${alert}`);
  assert.equal(cleared.line, null, 'conflict clears the insertion line');
  assert.equal(cleared.overlay, null, 'conflict clears the drag overlay');
  const serverNow = await currentSolution(pid);
  assert.equal(serverNow.id, winner.id, 'the browser reloaded the winning version');
  assert.equal(orderOf(serverNow, conflictDriver.id)[0], conflictOrder[conflictOrder.length - 1], 'the other window move is what the browser now shows');
  await snapshot('09-conflict');
  result.conflict = {staleSolutionId: plan.id, winnerId: winner.id, message: alert, previewDuring: duringConflict.overlay, cleared: cleared.line === null && cleared.overlay === null, reloaded};
  await saveJson('09-conflict.json', result.conflict);
  console.log('CONFLICT OK', JSON.stringify({message: alert, winner: winner.id}));

  result.stage = 'map-gantt-follow';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1560, height: 980, deviceScaleFactor: 1, mobile: false});
  await reload();
  await wait(()=>browser("document.querySelectorAll('.map-stop').length>=79"), 'map stops after reload');
  await browser(`document.querySelector('button[title="切换全览与两倍缩放"]').click()`);
  await browser("document.querySelector('.gantt-scroll').scrollTo(100000,100000)");
  await sleep(400);
  const mapClick = await browser(`(()=>{
    const colors = getComputedStyle(document.documentElement);
    const palette = Array.from({length:24}, (_,i)=>colors.getPropertyValue('--d'+(i+1)).trim());
    const normalize = color => {const el=document.createElement('span');el.style.color=color;return el.style.color;};
    const scroller = document.querySelector('.gantt-scroll');
    const bounds = scroller.getBoundingClientRect();
    const candidates=[];
    for(const pin of document.querySelectorAll('.dispatch-marker:has(.map-stop)')){
      const block=document.querySelector('.gantt-block[data-visit-id="'+pin.dataset.visitId+'"]');
      const row=block?.closest('.gantt-row');
      if(!row) continue;
      const rb=row.getBoundingClientRect(), bb=block.getBoundingClientRect(), mb=pin.getBoundingClientRect();
      const x=mb.left+mb.width/2,y=mb.top+mb.height/3;
      const dot=getComputedStyle(row.querySelector('.driver-dot')).backgroundColor;
      const marker=getComputedStyle(pin.querySelector('.map-stop')).backgroundColor;
      const offRow=rb.bottom<=bounds.top+28||rb.top>=bounds.bottom;
      const offTime=bb.right<=bounds.left+220||bb.left>=bounds.right;
      if(offRow&&document.elementFromPoint(x,y)?.closest('.dispatch-marker')===pin){
        candidates.push({id:+pin.dataset.visitId,driverId:+row.dataset.driverId,x,y,offTime,
          left:scroller.scrollLeft,top:scroller.scrollTop,colorMatches:normalize(marker)===normalize(dot)});
      }
    }
    candidates.sort((a,b)=>Number(b.offTime)-Number(a.offTime));
    return {target:candidates[0],distinct:palette.every(Boolean)?new Set(palette).size:0};
  })()`);
  assert.equal(mapClick.distinct, 24);
  assert(mapClick.target?.colorMatches, 'a clickable offscreen route with matching map and timeline colors');
  const mapTarget = mapClick.target;
  await click(mapTarget.x, mapTarget.y);
  const focused = await wait(()=>browser(`(()=>{
    const scroller=document.querySelector('.gantt-scroll');
    const row=scroller.querySelector('.gantt-row[data-driver-id="${mapTarget.driverId}"]');
    const block=row.querySelector('.gantt-block.visit-selected[data-visit-id="${mapTarget.id}"]');
    if(!block||!document.querySelector('.stop-details')) return null;
    const r=row.getBoundingClientRect(),b=block.getBoundingClientRect(),s=scroller.getBoundingClientRect();
    const x=b.left+b.width/2,y=b.top+b.height/2;
    if(r.top<s.top+27||r.bottom>s.bottom+1||x<s.left+220||x>=s.right||
       document.elementFromPoint(x,y)?.closest('.gantt-block')!==block) return null;
    return {left:scroller.scrollLeft,top:scroller.scrollTop};
  })()`), 'map click reveals and highlights the requested stop');
  assert.notEqual(focused.top,mapTarget.top);
  if(mapTarget.offTime) assert.notEqual(focused.left,mapTarget.left);
  const layout = [];
  for(const width of [1560,1033,820]){
    await cdp('Emulation.setDeviceMetricsOverride',{width,height:width===1560?980:648,deviceScaleFactor:1,mobile:false});
    await sleep(300);
    const measured=await browser(`(()=>{
      const rect=selector=>document.querySelector(selector).getBoundingClientRect();
      const strip=rect('.plan-history'),map=rect('.map-half'),timeline=rect('.timeline-half');
      const first=rect('.plan-history button:first-child'),last=rect('.plan-history button:last-child');
      return {width:innerWidth,delta:(first.left+last.right-strip.left-strip.right)/2,
        ordered:map.bottom<=strip.top+1&&strip.bottom<=timeline.top+1,
        cardAtTop:Math.abs(rect('.stop-details').top-map.top)<2,
        toolbarClear:!document.querySelector('.timeline-toolbar .plan-history')};
    })()`);
    assert(Math.abs(measured.delta)<1 && measured.ordered && measured.cardAtTop && measured.toolbarClear,JSON.stringify(measured));
    layout.push(measured);
    await snapshot('10-map-gantt-'+width);
  }
  result.mapGantt = {mapClick,focused,layout};
  console.log('MAP GANTT OK',JSON.stringify(result.mapGantt));

  result.passed = true; result.stage = 'done';
} catch (failure) {
  result.passed = false; result.error = {stage: result.stage, message: String(failure?.message || failure), stack: failure?.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at', result.stage, ':', result.error.message);
} finally {
  await saveJson('result.json', result); socket.close();
}
if (!result.passed) process.exitCode = 1;
