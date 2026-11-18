// Usage: node tests/acceptance_m6.mjs BASE DEBUG_PORT LOAD_DIR OUT
// M6-01/02/03 acceptance: fixed 1033x648 workbench (no page scroll, frozen header,
// constant 45px rows, one-screen time axis), overlap-cluster independent access,
// and gantt drag landing verified by stop ID at the runtime scale. Read-only against app/web.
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
const requests = new Map(); const listeners = new Map(); let sequence = 0;
socket.onmessage = ({data}) => { const m = JSON.parse(data); requests.get(m.id)?.(m); listeners.get(m.method)?.(m.params); };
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
  const r = await fetch(base + '/api' + path, {method, headers, body: body == null ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(20000)});
  if (!r.ok) throw Error(`API ${method} ${path} -> ${r.status}: ${await r.text()}`); return r.json();
}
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
    if (info.current_solution !== project.current_solution) return readApi(`/solutions/${info.current_solution}`); }, 'solved plan', 120000);
  assert.equal(plan.status, 'solved');
  await wait(() => browser(`!!${button('Reoptimize')}`), 'solved timeline');
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'gantt blocks painted');
  return plan;
}
async function openTimeline(projectId) {
  await cdp('Page.navigate', {url: base});
  await wait(() => browser("document.querySelectorAll('tbody tr').length>0"), 'project list');
  await browser(`(()=>{const tr=[...document.querySelectorAll('tbody tr')].find(tr=>tr.querySelector('button'));const b=[...tr.querySelectorAll('button')].find(x=>x.textContent.trim()==='打开');b.click();})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project reopened');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length>0"), 'timeline');
}
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const mouse = (type, x, y, buttons = 0) => cdp('Input.dispatchMouseEvent', {type, x: Math.round(x), y: Math.round(y), button: type === 'mouseMoved' ? 'none' : 'left', buttons, clickCount: 1});
async function drag(fromX, fromY, toX, toY) {
  await mouse('mousePressed', fromX, fromY, 1);
  await mouse('mouseMoved', fromX + 6, fromY + 2, 1); await sleep(40);
  const steps = 8;
  for (let i = 1; i <= steps; i++) { await mouse('mouseMoved', fromX + (toX - fromX) * i / steps, fromY + (toY - fromY) * i / steps, 1); await sleep(25); }
  await sleep(120); await mouse('mouseReleased', toX, toY, 0); await sleep(250);
}

const result = {passed: false, stage: 'init', layout: null, cluster: null, drag: null};
const stamp = new Date().toISOString().replace(/[:.]/g, '-');
try {
  await cdp('Page.enable'); await cdp('Network.enable');
  await cdp('Page.bringToFront');
  await cdp('Network.setBlockedURLs', {urls: ['https://*']});
  await cdp('Page.setDownloadBehavior', {behavior: 'allow', downloadPath: resolve(out)});

  // ===== Part A: fixed workbench @1033x648 on a solved 300/10 plan =====
  result.stage = 'layout';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1033, height: 648, deviceScaleFactor: 1, mobile: false});
  const project = await create('M6 Layout ' + stamp, load, 300, 10);
  const plan = await solve(project);
  await wait(() => browser("document.querySelectorAll('.map-stop:not(.unassigned-marker)').length===300"), '300 assigned markers', 30000);
  await sleep(400);
  const layout = await browser(`(()=>{
    const de=document.documentElement;
    const gs=document.querySelector('.gantt-scroll');
    const rows=[...document.querySelectorAll('.gantt-row')].map(r=>Math.round(r.getBoundingClientRect().height));
    const axis=document.querySelector('.gantt-axis').getBoundingClientRect();
    const driver=document.querySelector('.gantt-driver').getBoundingClientRect();
    const map=document.querySelector('.map-canvas').getBoundingClientRect();
    const footer=document.querySelector('.plan-footer').getBoundingClientRect();
    const rail=document.querySelector('.unserved-rail').getBoundingClientRect();
    const driverLines=[...document.querySelectorAll('.gantt-driver')].map(e=>{
      const r=e.getBoundingClientRect();const name=e.querySelector('.driver-name').getBoundingClientRect();
      return {height:Math.round(r.height), nameFits:name.right<=r.right+0.5, pills:e.querySelectorAll('.pill').length,
        capacity:!!e.querySelector('.pill-capacity'), time:!!e.querySelector('.pill-time'), overflow:e.scrollWidth>e.clientWidth+1};
    });
    const blocks=[...document.querySelectorAll('.gantt-block[data-step-id]')];
    const track=document.querySelector('.gantt-track').getBoundingClientRect();
    const tl=${JSON.stringify({start: plan.timeline.start_min})};
    const sample=blocks.slice(0,40).map(b=>{const r=b.getBoundingClientRect();const start=+b.dataset.startMin;
      return {scale:(r.left-track.left)/Math.max(1,start-tl.start)};}).filter(x=>x.scale>0);
    const scales=sample.map(x=>x.scale);
    return {
      scrollHeight:de.scrollHeight, clientHeight:de.clientHeight, bodyScroll:document.body.scrollHeight,
      ganttScrollWidth:gs.scrollWidth, ganttClientWidth:gs.clientWidth,
      rowHeights:[...new Set(rows)], rowCount:rows.length,
      axisTop:axis.top, driverLeft:driver.left, mapHeight:map.height, footerBottom:footer.bottom,
      blockCount:blocks.length, badgeCount:document.querySelectorAll('.cluster-badge').length,
      scaleMin:Math.min(...scales), scaleMax:Math.max(...scales),
      mapVisible:map.height>40, footerVisible:footer.bottom<=de.clientHeight+1,
      footerHeight:Math.round(footer.height), railWidth:Math.round(rail.width),
      railLeftOfGantt:rail.right<=gs.getBoundingClientRect().left+1,
      distanceLabels:document.querySelectorAll('.drive-segment small').length,
      driverLines, driverOverflow:driverLines.filter(d=>d.overflow||!d.nameFits).length,
      driverPillsOk:driverLines.every(d=>d.pills===2&&d.capacity&&d.time),
      footerSingleRow:(()=>{const m=document.querySelector('.footer-metrics');
        const centres=[...m.querySelectorAll(':scope>span')].map(s=>{const r=s.getBoundingClientRect();return r.top+r.height/2;});
        return centres.length>0&&Math.max(...centres)-Math.min(...centres)<2&&m.scrollHeight<=m.clientHeight+1;})()
    };
  })()`);
  await saveJson('layout-before-scroll.json', layout);
  await snapshot('timeline-1033-after');
  assert.equal(layout.scrollHeight, layout.clientHeight, `no page scroll: scrollHeight ${layout.scrollHeight} != clientHeight ${layout.clientHeight}`);
  assert(layout.ganttScrollWidth <= layout.ganttClientWidth * 1.05, `one-screen axis: ${layout.ganttScrollWidth} > ${layout.ganttClientWidth}*1.05`);
  assert.deepEqual(layout.rowHeights, [45], `constant 45px rows, got ${layout.rowHeights}`);
  assert.equal(layout.rowCount, 10, 'one row per driver');
  assert(layout.mapVisible && layout.footerVisible, 'map and footer both on screen');
  assert(Math.abs(layout.scaleMax - layout.scaleMin) < 0.05, `ticks/blocks share one scale: ${layout.scaleMin}..${layout.scaleMax}`);
  // M6-04/05/06/07: single-line driver cell, no default mileage text, rail left of the gantt, one-row footer
  assert.equal(layout.driverOverflow, 0, `driver cell must stay one line without clipping: ${JSON.stringify(layout.driverLines)}`);
  assert(layout.driverPillsOk, `every driver row shows Capacity + Time pills: ${JSON.stringify(layout.driverLines)}`);
  assert.equal(layout.distanceLabels, 0, 'mileage labels are off by default (M6-05)');
  assert(layout.railWidth > 0 && layout.railWidth <= 40 && layout.railLeftOfGantt, `unserved rail is a narrow strip left of the gantt: ${layout.railWidth}`);
  assert.equal(layout.footerHeight, 53, `footer is one 53px bar, got ${layout.footerHeight}`);
  assert(layout.footerSingleRow, 'footer metrics stay on one row');
  // frozen header + sticky driver column under vertical scroll
  await browser("document.querySelector('.gantt-scroll').scrollBy(0,200)"); await sleep(200);
  const scrolled = await browser(`(()=>{const gs=document.querySelector('.gantt-scroll');
    const axis=document.querySelector('.gantt-axis').getBoundingClientRect();
    const driver=document.querySelector('.gantt-driver').getBoundingClientRect();
    const gsRect=gs.getBoundingClientRect();
    return {scrollTop:gs.scrollTop, axisTop:axis.top, gsTop:gsRect.top, driverLeft:driver.left, gsLeft:gsRect.left};})()`);
  await snapshot('timeline-1033-scrolled');
  assert(scrolled.scrollTop > 0, 'gantt scrolls vertically');
  assert(Math.abs(scrolled.axisTop - scrolled.gsTop) < 2, `header frozen: axis ${scrolled.axisTop} vs container ${scrolled.gsTop}`);
  assert(Math.abs(scrolled.driverLeft - scrolled.gsLeft) < 2, `driver column sticky: ${scrolled.driverLeft} vs ${scrolled.gsLeft}`);
  await browser("document.querySelector('.gantt-scroll').scrollTo(0,0)");
  result.layout = {...layout, scrolled};
  console.log('LAYOUT OK', JSON.stringify({sh: layout.scrollHeight, ch: layout.clientHeight, gw: layout.ganttScrollWidth, gc: layout.ganttClientWidth, rows: layout.rowHeights, scale: [layout.scaleMin, layout.scaleMax], badges: layout.badgeCount}));

  // ===== Part C: gantt drag landing verified by stop ID + undo (same solved project) =====
  result.stage = 'drag';
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1400, height: 980, deviceScaleFactor: 1, mobile: false});
  await sleep(300);
  const dragPlan = await readApi(`/solutions/${(await readApi(`/projects/${project.id}`)).current_solution}`);
  const target = dragPlan.drivers.filter(d => visitIds(d).length >= 4).sort((a, b) => visitIds(b).length - visitIds(a).length)[0];
  assert(target, 'a driver with >=4 stops for drag test');
  const beforeOrder = visitIds(target);
  const movingId = beforeOrder[1], anchorId = beforeOrder[3];
  const rects = await browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${target.id}"]');
    const g=id=>{const b=row.querySelector('.gantt-block[data-visit-id="'+id+'"]');const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,left:r.left,width:r.width};};
    return {moving:g(${movingId}), anchor:g(${anchorId})};})()`);
  // drop moving block onto anchor's left quarter -> after=false -> insert before anchor (deterministic)
  await drag(rects.moving.x, rects.moving.y, rects.anchor.left + Math.max(1, rects.anchor.width * 0.25), rects.anchor.y);
  const afterDrag = await wait(async () => { const p = await readApi(`/projects/${project.id}`);
    const s = await readApi(`/solutions/${p.current_solution}`);
    const d = s.drivers.find(x => x.id === target.id);
    return JSON.stringify(visitIds(d)) !== JSON.stringify(beforeOrder) ? s : null; }, 'drag persisted', 15000);
  const afterOrder = visitIds(afterDrag.drivers.find(d => d.id === target.id));
  const expected = beforeOrder.filter(id => id !== movingId);
  expected.splice(expected.indexOf(anchorId), 0, movingId);
  await saveJson('drag-before.json', {driverId: target.id, order: beforeOrder, movingId, anchorId});
  await saveJson('drag-after.json', {driverId: target.id, order: afterOrder, expected});
  assert.deepEqual(afterOrder, expected, `drag landing by stop ID: got ${afterOrder} expected ${expected}`);
  // undo restores
  await press('Undo');
  const afterUndo = await wait(async () => { const p = await readApi(`/projects/${project.id}`);
    const s = await readApi(`/solutions/${p.current_solution}`);
    const d = s.drivers.find(x => x.id === target.id);
    return JSON.stringify(visitIds(d)) === JSON.stringify(beforeOrder) ? s : null; }, 'undo restored', 15000);
  assert.deepEqual(visitIds(afterUndo.drivers.find(d => d.id === target.id)), beforeOrder, 'undo restores original order');
  result.drag = {driverId: target.id, driverName: target.name, movingId, anchorId, beforeOrder, afterOrder, expected, undoRestored: true};
  console.log('DRAG OK', JSON.stringify({movingId, anchorId, beforeOrder, afterOrder, undoRestored: true}));

  // ===== Part B: overlap cluster -> every stop independently selectable / openable / draggable =====
  result.stage = 'cluster';
  const cproject = await create('M6 Cluster ' + stamp, load, 300, 10);
  const cinfo = await readApi(`/projects/${cproject.id}`);
  const draft = await readApi(`/solutions/${cinfo.current_solution}`);
  const three = draft.unserved.slice(0, 3).map(u => u.visit_id);
  const coord = draft.unserved[0].visit;
  let version = cinfo.version;
  for (const vid of three) { const r = await sendApi(`/visits/${vid}`, 'PATCH', {duration_min: 1, lat: coord.lat, lng: coord.lng}, version); version = r.version ?? (await readApi(`/projects/${cproject.id}`)).version; }
  const driver0 = draft.drivers.find(d => !d.is_placeholder) ?? draft.drivers[0];
  // visit edits bump version and may refresh current_solution; re-read both right before moving steps
  const fresh = await readApi(`/projects/${cproject.id}`);
  await sendApi(`/solutions/${fresh.current_solution}/steps`, 'PATCH', {moves: three.map((vid, i) => ({visit_id: vid, driver_id: driver0.id, position: i + 1})), optimize: false}, fresh.version);
  const cplan = await readApi(`/solutions/${(await readApi(`/projects/${cproject.id}`)).current_solution}`);
  const cdriver = cplan.drivers.find(d => d.id === driver0.id);
  const csteps = cdriver.steps.filter(s => three.includes(s.visit_id));
  await saveJson('cluster-fixture.json', {driverId: driver0.id, three, steps: csteps.map(s => ({visit_id: s.visit_id, start_min: s.start_min, finish_min: s.finish_min, duration_min: s.duration_min}))});
  await openTimeline(cproject.id);
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1400, height: 980, deviceScaleFactor: 1, mobile: false});
  await wait(() => browser(`!!document.querySelector('.gantt-row[data-driver-id="${driver0.id}"]')`), 'cluster driver row');
  await sleep(300);
  const badge = await wait(() => browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${driver0.id}"]');
    const b=[...row.querySelectorAll('.cluster-badge')].find(x=>+x.textContent>=3);if(!b)return null;const r=b.getBoundingClientRect();
    return {count:+b.textContent,x:r.x+r.width/2,y:r.y+r.height/2};})()`), 'cluster badge >=3', 10000);
  await browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${driver0.id}"]');[...row.querySelectorAll('.cluster-badge')].find(x=>+x.textContent>=3).click();})()`);
  await wait(() => browser("document.querySelectorAll('.cluster-popover .cluster-item').length>=3"), 'cluster popover items');
  const popoverIds = await browser("[...document.querySelectorAll('.cluster-popover .cluster-item')].map(e=>+e.dataset.visitId)");
  await snapshot('cluster-popover');
  assert.deepEqual([...popoverIds].sort((a, b) => a - b), [...three].sort((a, b) => a - b), `popover lists exactly the 3 occluded stops: ${popoverIds}`);
  const nameOf = Object.fromEntries(draft.unserved.filter(u => three.includes(u.visit_id)).map(u => [u.visit_id, u.visit?.name]));
  // each stop: click -> details opens with THAT visit's name (independent, reproducible)
  const detailsChecks = [];
  for (const vid of three) {
    await browser(`(()=>{if(!document.querySelector('.cluster-popover')){const row=document.querySelector('.gantt-row[data-driver-id="${driver0.id}"]');[...row.querySelectorAll('.cluster-badge')].find(x=>+x.textContent>=3).click();}})()`);
    await wait(() => browser(`!!document.querySelector('.cluster-popover .cluster-item[data-visit-id="${vid}"]')`), 'popover item ' + vid);
    await browser(`document.querySelector('.cluster-popover .cluster-item[data-visit-id="${vid}"]').click()`);
    const detail = await wait(() => browser(`(()=>{const d=document.querySelector('.stop-details');return d?{text:d.querySelector('header strong')?.textContent||''}:null;})()`), 'stop details ' + vid, 6000).catch(() => null);
    detailsChecks.push({vid, expectedName: nameOf[vid], detailOpened: !!detail, detailText: detail?.text, nameMatch: detail?.text === nameOf[vid]});
    await browser(`(()=>{const b=document.querySelector('.stop-details header button');if(b)b.click();})()`);
    await sleep(150);
  }
  // drag one occluded stop from the popover to a different driver row -> cross-car move persists
  const moveVid = three[0];
  // taller viewport so a drop row sits clear of both the popover and the scroll edge (no auto-scroll shift)
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1400, height: 1400, deviceScaleFactor: 1, mobile: false});
  await sleep(250);
  await browser(`(()=>{const row=document.querySelector('.gantt-row[data-driver-id="${driver0.id}"]');[...row.querySelectorAll('.cluster-badge')].find(x=>+x.textContent>=3).click();})()`);
  await wait(() => browser("document.querySelectorAll('.cluster-popover .cluster-item').length>=3"), 'popover for drag');
  const itemRect = await browser(`(()=>{const items=[...document.querySelectorAll('.cluster-popover .cluster-item')];const it=items.find(e=>+e.dataset.visitId===${moveVid})||items[0];const r=it.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  // drop on a real driver row clearly below the popover and mid-track, so the cross-car move is unambiguous
  const realIds = cplan.drivers.filter(d => !d.is_placeholder && d.id !== driver0.id).map(d => d.id);
  const rowRect = await browser(`(()=>{const pop=document.querySelector('.cluster-popover').getBoundingClientRect();
    const gs=document.querySelector('.gantt-scroll').getBoundingClientRect();
    const ok=new Set(${JSON.stringify(realIds)});
    const rows=[...document.querySelectorAll('.gantt-row')].map(r=>({id:+r.dataset.driverId,t:r.querySelector('.gantt-track').getBoundingClientRect()}))
      .filter(o=>ok.has(o.id)&&o.t.top>pop.bottom+4&&o.t.bottom<gs.bottom-80);
    const o=rows[Math.floor(rows.length/2)];if(!o)return null;return {driverId:o.id,x:o.t.left+o.t.width*0.5,y:o.t.top+o.t.height/2};})()`);
  assert(rowRect, 'a real driver row clear of the popover exists');
  const otherDriver = cplan.drivers.find(d => d.id === rowRect.driverId);
  const beforeOther = visitIds(otherDriver);
  await drag(itemRect.x, itemRect.y, rowRect.x, rowRect.y);
  const afterMove = await wait(async () => { const p = await readApi(`/projects/${cproject.id}`); const s = await readApi(`/solutions/${p.current_solution}`);
    const od = s.drivers.find(d => d.id === otherDriver.id); return visitIds(od).includes(moveVid) ? s : null; }, 'popover drag cross-car', 15000);
  const afterOther = visitIds(afterMove.drivers.find(d => d.id === otherDriver.id));
  assert(afterOther.includes(moveVid), `occluded stop ${moveVid} draggable from popover to driver ${otherDriver.id}`);
  await snapshot('cluster-after-drag');
  result.cluster = {driverId: driver0.id, three, badgeCount: badge.count, popoverCount: popoverIds.length,
    detailsChecks, dragMoved: {moveVid, from: driver0.id, to: otherDriver.id, beforeOther, afterOther},
    allDetailsOpened: detailsChecks.every(c => c.detailOpened && c.nameMatch)};
  assert(result.cluster.allDetailsOpened, `every occluded stop opens its own details: ${JSON.stringify(detailsChecks)}`);
  console.log('CLUSTER OK', JSON.stringify({badge: badge.count, three, details: detailsChecks.map(c => c.detailOpened), dragMoved: moveVid}));

  result.passed = true; result.stage = 'done';
} catch (failure) {
  result.passed = false; result.error = {stage: result.stage, message: String(failure?.message || failure), stack: failure?.stack};
  await snapshot('failure').catch(() => {});
  console.error('FAILED at', result.stage, ':', result.error.message);
} finally {
  await saveJson('result.json', result); socket.close();
}
if (!result.passed) process.exitCode = 1;
console.log('RESULT', JSON.stringify({passed: result.passed, stage: result.stage, layout: result.layout && {sh: result.layout.scrollHeight, ch: result.layout.clientHeight, rows: result.layout.rowHeights}, cluster: result.cluster && {badge: result.cluster.badgeCount, allDetailsOpened: result.cluster.allDetailsOpened}, drag: result.drag && {undoRestored: result.drag.undoRestored}}));