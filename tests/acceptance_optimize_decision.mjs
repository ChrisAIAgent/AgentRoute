// Usage: node tests/acceptance_optimize_decision.mjs BASE DEBUG_PORT OUT PID GEO_SID ROAD_SID TARGET OTHER PENDING LOCKED
// B3 browser/Agent acceptance. The seed persists two versions with IDENTICAL stop orders:
// v1 geometric, v2 road (OSRM) -> fixed-order measurement comparison. Then single-car Optimize
// on the road baseline keeps the target stop ID set (no dup/removal) and shows late count/min/return;
// other cars (normal, 挂单号, locked) per-stop identical; refresh read-back; cross-river road map;
// one Undo restores the road baseline; 挂单号 optimizes as a normal car; Agent calls the SAME
// optimize-routes service, reads version/source/mileage/late/return and exports the same version
// byte-identical to the page export; a full road solve samples compute time.
import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const [base, debugPort, out, pidArg, geoSidArg, roadSidArg, targetArg, otherArg, pendingArg, lockedArg] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && out && pidArg && geoSidArg && roadSidArg && targetArg && otherArg && pendingArg && lockedArg,
  'args: BASE DEBUG_PORT OUT PID GEO_SID ROAD_SID TARGET OTHER PENDING LOCKED');
const pid = Number(pidArg), geoSid = Number(geoSidArg), roadSid = Number(roadSidArg);
const target = Number(targetArg), other = Number(otherArg), pending = Number(pendingArg), locked = Number(lockedArg);
await mkdir(out, {recursive: true});
for (const dir of ['export-v2', 'export-agent', 'export-agent-page']) await mkdir(resolve(out, dir), {recursive: true});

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
  while (performance.now() < end) { last = await fn(); if (last) return last; await sleep(120); }
  throw Error(`Timed out: ${label} (last=${JSON.stringify(last)})`);
}
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(20000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function exportCsv(kind, dir, p = pid) {
  const r = await fetch(`${base}/api/projects/${p}/export/${kind}`, {signal: AbortSignal.timeout(20000)});
  assert.equal(r.status, 200, `export ${kind} -> ${r.status}`);
  const bytes = Buffer.from(await r.arrayBuffer());
  await writeFile(resolve(out, dir, kind + '.csv'), bytes);
  return bytes;
}
const projectVersion = async () => (await readApi(`/projects/${pid}`)).version;
async function patchSettings(mode) {
  const r = await fetch(`${base}/api/projects/${pid}/settings`, {method: 'PATCH', signal: AbortSignal.timeout(20000),
    headers: {'Content-Type': 'application/json', 'If-Match': String(await projectVersion())}, body: JSON.stringify({matrix_mode: mode})});
  assert.equal(r.status, 200, `settings ${mode} -> ${r.status}: ${await r.text()}`);
}
async function getSolution(id) { return readApi(`/solutions/${id}`); }
async function currentSolution() {
  const proj = await readApi(`/projects/${pid}`);
  if (!proj.current_solution) return null;
  const r = await fetch(`${base}/api/solutions/${proj.current_solution}`, {signal: AbortSignal.timeout(20000)});
  if (r.status === 404) return null;
  if (!r.ok) throw Error(`API /solutions/${proj.current_solution} -> ${r.status}: ${await r.text()}`);
  return r.json();
}
// Same service the page button calls (Timeline.tsx onOptimize -> plan.write('optimize-routes')).
async function optimizeRoutes(solutionId, driverIds) {
  const r = await fetch(`${base}/api/solutions/${solutionId}/optimize-routes`, {method: 'POST', signal: AbortSignal.timeout(60000),
    headers: {'Content-Type': 'application/json', 'If-Match': String(await projectVersion())}, body: JSON.stringify({driver_ids: driverIds})});
  const text = await r.text();
  assert.equal(r.status, 200, `optimize-routes -> ${r.status}: ${text}`);
  return JSON.parse(text);
}
async function navigate(solutionId, action) {
  const r = await fetch(`${base}/api/solutions/${solutionId}/${action}`, {method: 'POST', signal: AbortSignal.timeout(20000),
    headers: {'If-Match': String(await projectVersion())}});
  const text = await r.text();
  assert.equal(r.status, 200, `${action} -> ${r.status}: ${text}`);
  return JSON.parse(text);
}
async function activate(id) {
  const r = await fetch(`${base}/api/solutions/${id}/activate`, {method: 'POST', signal: AbortSignal.timeout(20000),
    headers: {'If-Match': String(await projectVersion())}});
  assert.equal(r.status, 200, `activate ${id} -> ${r.status}: ${await r.text()}`);
}
async function solveRoad() {
  const started = Date.now();
  const r = await fetch(`${base}/api/projects/${pid}/solve`, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({options: {}}), signal: AbortSignal.timeout(20000)});
  const text = await r.text();
  assert.equal(r.status, 202, `solve -> ${r.status}: ${text}`);
  const key = JSON.parse(text).job_id;
  for (;;) {
    const job = await readApi(`/jobs/${key}`);
    if (job.state === 'succeeded') return {wall_ms: Date.now() - started, job};
    if (job.state !== 'running' && job.state !== 'queued') throw Error(`solve ${key} -> ${job.state}: ${JSON.stringify(job.error)}`);
    assert(Date.now() - started < 120000, 'solve job exceeded 120s');
    await sleep(200);
  }
}
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const car = (s, id) => s.drivers.find(d => d.id === id);
// Per-stop identity = the canonical business fields; each version mints new id/solution_id rows.
const STEP_FIELDS = ['visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load'];
const stepsJson = (s, id) => JSON.stringify(car(s, id).steps.map(st => STEP_FIELDS.map(k => st[k])));
const sameSet = (a, b) => JSON.stringify([...a].sort((x, y) => x - y)) === JSON.stringify([...b].sort((x, y) => x - y));
const ordersOf = s => ({target: visitIds(car(s, target)), other: visitIds(car(s, other)), pending: visitIds(car(s, pending)), locked: visitIds(car(s, locked))});
async function coldLink(url) {
  await cdp('Page.navigate', {url: 'about:blank'});
  await wait(() => browser("location.href==='about:blank'"), 'blank document');
  await cdp('Page.navigate', {url});
  const hash = url.slice(url.indexOf('#'));
  await wait(() => browser(`location.hash===${JSON.stringify(hash)}`), 'address ' + hash);
}
const syncDom = async s => { const ids = s.drivers.flatMap(d => d.steps.map(x => x.id));
  await wait(() => browser(`[...document.querySelectorAll('.gantt-block[data-step-id]')].some(b=>${JSON.stringify(ids)}.includes(+b.dataset.stepId))`), 'DOM shows solution ' + s.id); };
// API-driven mutations don't push the page's own solve flow; reload so the DOM reads the persisted current version.
async function reloadPlan() { await coldLink(`${base}/#/p/${pid}/plan`); await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'gantt after reload'); }
async function openRoad(driverId, solutionId) {
  await browser(`document.querySelector('.gantt-row[data-driver-id="${driverId}"] .driver-menu').click()`);
  await wait(() => browser("!!document.querySelector('.route-menu')"), 'route menu');
  await browser(`[...document.querySelectorAll('.route-menu button')].find(b=>b.textContent.trim()==='查看道路路线').click()`);
  return wait(async () => {
    const present = await browser("!!document.querySelector('.map-road-panel') && !document.querySelector('.map-road-panel p[role=status]')");
    if (!present) return null;
    const api = await readApi(`/solutions/${solutionId}/drivers/${driverId}/road-route`);
    const rows = await browser(`[...document.querySelectorAll('.map-road-panel dl div')].map(d=>({k:d.querySelector('dt')?.textContent,v:d.querySelector('dd')?.textContent}))`);
    return {api, rows};
  }, 'road panel settled', 60000);
}

const result = {pid, geoSid, roadSid, target, other, pending, locked, checks: []};
const check = (name, ok, detail) => { result.checks.push({name, ok: Boolean(ok), detail}); assert.ok(ok, `${name}: ${JSON.stringify(detail)}`); };

try {
  await coldLink(`${base}/#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'baseline gantt');
  const v1 = await getSolution(geoSid);
  check('OD-01 seed v1 geometric', v1.metrics.matrix_mode === 'geometric', v1.metrics);

  // OD-02 road baseline v2 carries the SAME orders as v1 (fixed-order measurement comparison).
  const v2 = await getSolution(roadSid);
  await reloadPlan();
  await syncDom(v2);
  const o1 = ordersOf(v1), o2 = ordersOf(v2);
  check('OD-02 road baseline source osrm', v2.metrics.distance_source === 'osrm' && v2.metrics.matrix_mode === 'road', v2.metrics);
  check('OD-02 fixed-order identical to geometric', JSON.stringify(o1) === JSON.stringify(o2), {geo: o1, road: o2});
  check('OD-02 road measurement differs from geometric', v2.metrics.total_distance_km !== v1.metrics.total_distance_km,
    {geo_km: v1.metrics.total_distance_km, road_km: v2.metrics.total_distance_km,
     geo_min: v1.metrics.total_time_min, road_min: v2.metrics.total_time_min,
     geo_late: v1.metrics.late_minutes, road_late: v2.metrics.late_minutes});
  await saveJson('v2.json', {geo_metrics: v1.metrics, road_metrics: v2.metrics, provenance: v2.matrix_provenance, orders: o2});
  await exportCsv('solution', 'export-v2'); await exportCsv('summary', 'export-v2');
  await snapshot('01-road-baseline');

  // OD-03 single-car Optimize on target via the SAME service the page uses.
  const v3 = await optimizeRoutes(v2.id, [target]);
  await reloadPlan();
  await syncDom(v3);
  const t2 = car(v2, target), t3 = car(v3, target);
  check('OD-03 target stop set preserved', sameSet(visitIds(t2), visitIds(t3)), {before: visitIds(t2), after: visitIds(t3)});
  check('OD-03 no duplicate', visitIds(t3).length === new Set(visitIds(t3)).size, visitIds(t3));
  check('OD-03 other car per-stop identical', stepsJson(v3, other) === stepsJson(v2, other), {other});
  check('OD-03 挂单号 car per-stop identical', stepsJson(v3, pending) === stepsJson(v2, pending), {pending});
  check('OD-03 locked car per-stop identical', stepsJson(v3, locked) === stepsJson(v2, locked), {locked});
  check('OD-03 late metrics present', typeof v3.metrics.late_minutes === 'number' && typeof t3.steps.at(-1).arrival_min === 'number',
    {late_minutes: v3.metrics.late_minutes, late_count: v3.metrics.late_count,
     target_returned: t3.steps.at(-1).arrival_min, target_order: visitIds(t3)});
  await saveJson('v3.json', {metrics: v3.metrics, provenance: v3.matrix_provenance,
    target_order_before: visitIds(t2), target_order_after: visitIds(t3), target_returned: t3.steps.at(-1).arrival_min,
    late_minutes: v3.metrics.late_minutes, late_count: v3.metrics.late_count});

  // OD-04 refresh read-back: the persisted version reports road provenance + metrics.
  const reread = await getSolution(v3.id);
  check('OD-04 refresh read-back provenance', reread.matrix_provenance?.distance_source === 'osrm' && reread.metrics.matrix_mode === 'road',
    {provenance: reread.matrix_provenance, metrics: reread.metrics});
  check('OD-04 read-back matches', JSON.stringify(reread.drivers) === JSON.stringify(v3.drivers), null);

  // OD-05 cross-river road map of the optimized target (captured before Undo truncates v3).
  await activate(v3.id);
  const v3cur = await currentSolution(); await reloadPlan(); await syncDom(v3cur);
  const road = await openRoad(target, v3.id);
  check('OD-05 road route ok', road.api.status === 'ok' && road.api.road_km > 0, {status: road.api.status, road_km: road.api.road_km});
  await snapshot('02-cross-river-road');
  await saveJson('cross-river.json', {driver: target, road_km: road.api.road_km, plan_km: v3.metrics.total_distance_km,
    panel: road.rows, target_order: visitIds(car(v3, target))});

  // OD-06 one Undo restores the road baseline v2 exactly.
  const undone = await navigate(v3.id, 'undo');
  check('OD-06 undo restores v2', undone.id === v2.id && JSON.stringify(undone.drivers) === JSON.stringify(v2.drivers),
    {undone: undone.id, v2: v2.id});
  await reloadPlan();
  await syncDom(undone);

  // OD-07 挂单号 optimizes as a normal car (ADR-021): preserves its stops, others unchanged.
  const v4 = await optimizeRoutes(v2.id, [pending]);
  check('OD-07 挂单号 stop set preserved', sameSet(visitIds(car(v2, pending)), visitIds(car(v4, pending))),
    {before: visitIds(car(v2, pending)), after: visitIds(car(v4, pending))});
  check('OD-07 挂单号 has stops (normal car)', visitIds(car(v4, pending)).length > 0, visitIds(car(v4, pending)));
  check('OD-07 target unchanged when 挂单号 optimized', stepsJson(v4, target) === stepsJson(v2, target), null);

  // OD-08 Agent export same version byte-identical to page export + read-back.
  await activate(v4.id);
  const agentSol = await exportCsv('solution', 'export-agent');
  const agentSum = await exportCsv('summary', 'export-agent');
  const pageSol = await exportCsv('solution', 'export-agent-page');
  const pageSum = await exportCsv('summary', 'export-agent-page');
  check('OD-08 agent solution CSV byte-identical', agentSol.equals(pageSol), {agent: agentSol.length, page: pageSol.length});
  check('OD-08 agent summary CSV byte-identical', agentSum.equals(pageSum), {agent: agentSum.length, page: pageSum.length});
  const v4read = await getSolution(v4.id);
  await saveJson('agent-readback.json', {version_no: v4read.version_no, metrics: v4read.metrics, provenance: v4read.matrix_provenance,
    pending_order: visitIds(car(v4read, pending)), pending_returned: car(v4read, pending).steps.at(-1).arrival_min});
  check('OD-08 agent reads version/source/mileage/late/return',
    v4read.version_no > 0 && v4read.matrix_provenance?.distance_source === 'osrm' && typeof v4read.metrics.total_distance_km === 'number'
    && typeof v4read.metrics.late_minutes === 'number' && typeof car(v4read, pending).steps.at(-1).arrival_min === 'number',
    {version_no: v4read.version_no, provenance: v4read.matrix_provenance});

  // OD-09 full road solve compute-time sample (reassigns; measured after all invariant checks).
  await patchSettings('road');
  const solved = await solveRoad();
  check('OD-09 road solve <=30s', solved.wall_ms <= 30000, {wall_ms: solved.wall_ms});
  await saveJson('solve-time.json', {wall_ms: solved.wall_ms, metrics: solved.job?.result?.metrics ?? null});

  result.passed = true; result.stage = 'done';
} catch (err) {
  result.passed = false; result.stage = result.checks.length ? 'check-' + result.checks.length : 'setup';
  result.error = String(err?.message ?? err);
  await snapshot('failure').catch(() => {});
} finally {
  await saveJson('result.json', result);
  console.log('RESULT', JSON.stringify(result));
  socket.close();
  process.exit(result.passed ? 0 : 1);
}