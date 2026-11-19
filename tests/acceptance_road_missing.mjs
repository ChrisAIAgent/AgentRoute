// Usage: node tests/acceptance_road_missing.mjs BASE DEBUG_PORT OUT PID
// Missing-coordinate acceptance: view a normal driver -> a driver whose middle stop has no
// coordinate in the saved snapshot -> back to the normal driver. The gap must surface as an
// explicit unavailable status (no OSRM request, no whole-route km/min, road layer cleared),
// while the geometric plan distance stays labelled. Version, stop order and both CSVs unchanged.
// Run against tests/seed_road_missing.py output. Pre-fix runs fail at the missing-status assert
// and leave 02-missing.png / 02-missing.json proving the skipped-stop route was shown as complete.
import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';

const [base, debugPort, out, pidArg] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && out && pidArg, 'args: BASE DEBUG_PORT OUT PID');
const pid = Number(pidArg);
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
async function wait(fn, label, limit = 30000) {
  const end = performance.now() + limit; let last;
  while (performance.now() < end) { last = await fn(); if (last) return last; await sleep(90); }
  throw Error(`Timed out: ${label} (last=${JSON.stringify(last)})`);
}
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(20000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
async function exportCsv(kind, dir) {
  await mkdir(dir, {recursive: true});
  const r = await fetch(`${base}/api/projects/${pid}/export/${kind}`, {signal: AbortSignal.timeout(20000)});
  if (!r.ok) throw Error(`export ${kind} -> ${r.status}: ${await r.text()}`);
  const buf = Buffer.from(await r.arrayBuffer());
  await writeFile(resolve(dir, kind + '.csv'), buf);
  return {bytes: buf.length, sha256: createHash('sha256').update(buf).digest('hex')};
}
const roadState = () => browser(`(()=>{const p=document.querySelector('.map-road-panel');
  const line=document.querySelector('.road-route-line');
  return {present:!!p, header:p?.querySelector('header strong')?.textContent??null,
    rows:p?[...p.querySelectorAll('dl div')].map(d=>({k:d.querySelector('dt')?.textContent,v:d.querySelector('dd')?.textContent})):null,
    missingItems:p?[...p.querySelectorAll('.road-missing li')].map(li=>li.textContent):null,
    text:p?p.textContent.replace(/\\s+/g,' ').trim():null,
    loading:p?.querySelector('p[role=status]')?.textContent??null,
    roadLine:!!line, linePoints:line?line.getAttribute('d')?.length??0:0};})()`);
async function openRoad(driverId) {
  await browser("document.querySelector('.stop-details header button')?.click()");
  await sleep(200);
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driverId}"] .driver-menu').click()`);
  await wait(() => browser("!!document.querySelector('.route-menu')"), 'route menu for ' + driverId);
  await browser(`[...document.querySelectorAll('.route-menu button')].find(b=>b.textContent.trim()==='查看道路路线').click()`);
  await sleep(400);
}
async function waitRoad(driverId, sid) {
  return wait(async () => {
    const st = await roadState();
    if (!st.present || st.loading) return null;
    const api = await readApi(`/solutions/${sid}/drivers/${driverId}/road-route`);
    return {st, api};
  }, 'road panel settled for driver ' + driverId);
}
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
async function currentSolution() { const p = await readApi(`/projects/${pid}`); return readApi(`/solutions/${p.current_solution}`); }

const result = {passed: false, pid, stage: 'init', normal: null, missing: null, back: null, csv: null};
try {
  await cdp('Page.enable'); await cdp('Page.bringToFront');
  await cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await cdp('Emulation.setDeviceMetricsOverride', {width: 1280, height: 800, deviceScaleFactor: 1, mobile: false});
  await cdp('Page.navigate', {url: 'about:blank'});
  await wait(() => browser("location.href==='about:blank'"), 'blank document');
  await cdp('Page.navigate', {url: `${base}/#/p/${pid}/plan`});
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'plan blocks');
  await sleep(600);
  const solved = await currentSolution();
  const normal = solved.drivers.find(d => d.name === 'NORMAL-3');
  const missing = solved.drivers.find(d => d.name === 'MISSING-3');
  assert(normal && missing, 'seeded drivers present');
  const orderBefore = {normal: visitIds(normal), missing: visitIds(missing)};
  const csvBefore = {solution: await exportCsv('solution', resolve(out, 'export-before')), summary: await exportCsv('summary', resolve(out, 'export-before'))};

  result.stage = 'normal';
  await openRoad(normal.id);
  const first = await waitRoad(normal.id, solved.id);
  assert.equal(first.api.status, 'ok', 'normal driver routes ok');
  assert(first.api.geometry && first.api.geometry.coordinates.length > 2, 'normal geometry present');
  assert.equal(first.st.roadLine, true, 'normal road line drawn');
  await snapshot('01-normal');
  await saveJson('01-normal.json', {api: first.api, panel: first.st});
  result.normal = {driver: normal.id, status: first.api.status, roadKm: first.api.road_km, linePoints: first.st.linePoints};

  result.stage = 'missing';
  await openRoad(missing.id);
  const gap = await waitRoad(missing.id, solved.id);
  await snapshot('02-missing');
  await saveJson('02-missing.json', {api: gap.api, panel: gap.st});
  result.missing = {driver: missing.id, status: gap.api.status, source: gap.api.source, reason: gap.api.reason,
    missing: gap.api.missing ?? null, order: gap.api.order, roadKm: gap.api.road_km, panelRows: gap.st.rows,
    panelMissingItems: gap.st.missingItems, roadLine: gap.st.roadLine};
  assert.equal(gap.api.status, 'missing_coords', 'missing coordinate must NOT be served as a complete route');
  assert.equal(gap.api.source, 'offline', 'no OSRM source claimed for an incomplete route');
  assert.equal(gap.api.road_km, null, 'no whole-route road km');
  assert.equal(gap.api.base_drive_min, null, 'no whole-route drive minutes');
  assert.equal(gap.api.geometry, null, 'no road geometry');
  assert.deepEqual(gap.api.order, orderBefore.missing, 'full planned order still reported (gap included)');
  assert(Array.isArray(gap.api.missing) && gap.api.missing.length === 1, 'one missing entry');
  assert.equal(gap.api.missing[0].index, 2, 'gap is stop 2');
  assert.equal(gap.api.missing[0].visit_id, orderBefore.missing[1], 'gap visit id');
  assert.equal(gap.api.missing[0].name, 'E', 'gap order number');
  assert(gap.api.reason.includes('第 2 站') && gap.api.reason.includes('E'), 'reason names stop 2 E');
  assert.equal(gap.st.roadLine, false, 'previous driver road layer cleared');
  assert(gap.st.missingItems && gap.st.missingItems.length === 1, 'panel lists the missing stop');
  assert(gap.st.rows.some(r => r.k === '当前方案里程'), 'geometric plan distance kept with its label');
  assert(!gap.st.rows.some(r => r.k === '路网预计里程' || r.k === '基准行驶'), 'no road km / drive time rows');
  assert(gap.st.header.includes('MISSING-3'), 'panel belongs to the missing driver');

  result.stage = 'back';
  await openRoad(normal.id);
  const back = await waitRoad(normal.id, solved.id);
  assert.equal(back.api.status, 'ok', 'switching back restores the normal route');
  assert.equal(back.api.road_km, first.api.road_km, 'same road km as before the gap driver');
  assert.equal(back.st.roadLine, true, 'road line redrawn for the normal driver');
  assert(back.st.header.includes('NORMAL-3'), 'panel belongs to the normal driver again');
  await snapshot('03-back-normal');
  await saveJson('03-back-normal.json', {api: back.api, panel: back.st});
  result.back = {driver: normal.id, status: back.api.status, roadKm: back.api.road_km, roadLine: back.st.roadLine};

  result.stage = 'contract';
  const after = await currentSolution();
  assert.equal(after.id, solved.id, 'viewing road routes must not create a version');
  assert.equal(after.version_no, solved.version_no, 'version_no unchanged');
  assert.deepEqual(visitIds(after.drivers.find(d => d.id === normal.id)), orderBefore.normal, 'normal order unchanged');
  assert.deepEqual(visitIds(after.drivers.find(d => d.id === missing.id)), orderBefore.missing, 'missing order unchanged');
  const csvAfter = {solution: await exportCsv('solution', resolve(out, 'export-after')), summary: await exportCsv('summary', resolve(out, 'export-after'))};
  assert.deepEqual(csvAfter, csvBefore, 'solution+summary CSV byte-identical');
  result.csv = {...csvAfter, byteIdentical: true};
  result.passed = true; result.stage = 'done';
} catch (error) {
  result.error = String(error && error.message || error);
  await snapshot('failure').catch(() => {});
}
await saveJson('result.json', result);
console.log('RESULT', JSON.stringify(result));
socket.close();
process.exit(result.passed ? 0 : 1);