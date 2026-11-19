// Usage: node tests/acceptance_road_matrix.mjs BASE DEBUG_PORT OUT PID DID SID OFFLINE_BASE OFFLINE_PID PERF_PID
// B2 browser acceptance: geometric baseline -> road mode (chip/metrics/provenance), footer km ==
// plan km == summary CSV km (panel route km within OSRM snapping residual), per-leg ceil(/table
// seconds) and ceil(seconds/1.3) at 130%, early-arrival wait increase, frozen saved exports,
// offline degrade chip+warning+CSV consistency, switch back to geometric, Undo/Redo/refresh
// provenance, 150-point/6-car road solve <=30s end-to-end + in-process matrix cold/hit split.
import assert from 'node:assert/strict';
import {mkdir, writeFile, readFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const [base, debugPort, out, pidArg, didArg, sidArg, offlineBase, offlinePidArg, perfPidArg] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1' && new URL(offlineBase).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && out && pidArg && didArg && sidArg && offlineBase && offlinePidArg && perfPidArg,
  'args: BASE DEBUG_PORT OUT PID DID SID OFFLINE_BASE OFFLINE_PID PERF_PID');
const pid = Number(pidArg), did = Number(didArg), sid = Number(sidArg);
const offlinePid = Number(offlinePidArg), perfPid = Number(perfPidArg);
await mkdir(out, {recursive: true});
for (const dir of ['export-v1', 'export-v1-refrozen', 'export-v2', 'export-v3', 'export-v4-reversed', 'export-v5', 'export-offline-v1', 'export-offline-v2'])
  await mkdir(resolve(out, dir), {recursive: true});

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
const button = label => `[...document.querySelectorAll('button:enabled')].find(b=>b.textContent.trim()===${JSON.stringify(label)})`;
async function press(label) { await wait(() => browser(`!!${button(label)}`), 'button ' + label); await browser(`${button(label)}.click()`); await sleep(350); }
async function snapshot(name) { const s = await cdp('Page.captureScreenshot', {format: 'png'}); await writeFile(resolve(out, name + '.png'), Buffer.from(s.data, 'base64')); }
async function saveJson(name, data) { await writeFile(resolve(out, name), JSON.stringify(data, null, 2)); }
async function readApi(path, b = base) { const r = await fetch(b + '/api' + path, {signal: AbortSignal.timeout(20000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function exportCsv(kind, dir, b = base, p = pid) {
  const r = await fetch(`${b}/api/projects/${p}/export/${kind}`, {signal: AbortSignal.timeout(20000)});
  assert.equal(r.status, 200, `export ${kind} -> ${r.status}`);
  const bytes = Buffer.from(await r.arrayBuffer());
  await writeFile(resolve(out, dir, kind + '.csv'), bytes);
  return bytes;
}
const NAV = {projects: 0, stops: 1, drivers: 2, plan: 3, settings: 4};
const navTo = async key => { await browser(`document.querySelectorAll('nav button')[${NAV[key]}].click()`); await sleep(500); };
async function coldLink(url) {
  await cdp('Page.navigate', {url: 'about:blank'});
  await wait(() => browser("location.href==='about:blank'"), 'blank document');
  await cdp('Page.navigate', {url});
  const hash = url.slice(url.indexOf('#'));
  await wait(() => browser(`location.hash===${JSON.stringify(hash)}`), 'address ' + hash);
}
const setInput = (selector, value) => browser(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});
  const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
  set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));return el.value;})()`);
const setSelect = (labelText, value) => browser(`(()=>{const l=[...document.querySelectorAll('.settings-form label')].find(l=>l.textContent.includes(${JSON.stringify(labelText)}));
  const el=l.querySelector('select');const set=Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype,'value').set;
  set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('change',{bubbles:true}));return el.value;})()`);
const currentSolution = async (b = base, p = pid) => {
  const proj = await readApi(`/projects/${p}`, b);
  if (!proj.current_solution) return null;
  // Tolerate the prune window: project.current_solution may briefly name a version that a
  // concurrent full solve just pruned; retry instead of failing the poll.
  const r = await fetch(`${b}/api/solutions/${proj.current_solution}`, {signal: AbortSignal.timeout(20000)});
  if (r.status === 404) return null;
  if (!r.ok) throw Error(`API /solutions/${proj.current_solution} -> ${r.status}: ${await r.text()}`);
  return r.json();
};
async function patchSettings(mode, b = base, p = pid) {
  const version = (await readApi(`/projects/${p}`, b)).version;
  const r = await fetch(`${b}/api/projects/${p}/settings`, {method: 'PATCH', signal: AbortSignal.timeout(20000),
    headers: {'Content-Type': 'application/json', 'If-Match': String(version)}, body: JSON.stringify({matrix_mode: mode})});
  assert.equal(r.status, 200, `settings ${mode} -> ${r.status}: ${await r.text()}`);
}
async function activate(sid, b = base, p = pid) {
  const version = (await readApi(`/projects/${p}`, b)).version;
  const r = await fetch(`${b}/api/solutions/${sid}/activate`, {method: 'POST', signal: AbortSignal.timeout(20000),
    headers: {'If-Match': String(version)}});
  assert.equal(r.status, 200, `activate ${sid} -> ${r.status}: ${await r.text()}`);
}
const syncDom = async s => { const ids = s.drivers.flatMap(d => d.steps.map(x => x.id));
  await wait(() => browser(`[...document.querySelectorAll('.gantt-block[data-step-id]')].some(b=>${JSON.stringify(ids)}.includes(+b.dataset.stepId))`), 'DOM shows solution ' + s.id); };
async function resolveToNew(previousId, b = base, p = pid) {
  await press('Reoptimize');
  await wait(() => browser(`!!document.querySelector('form[aria-label="重新优化设置"] button.primary:enabled')`), 'optimize dialog');
  await browser(`document.querySelector('form[aria-label="重新优化设置"] button.primary').click()`);
  const solved = await wait(async () => { const s = await currentSolution(b, p); return s && s.id !== previousId ? s : null; }, 're-solved', 180000);
  await syncDom(solved);
  return solved;
}
const chip = () => browser("document.querySelector('.footer-metrics .mode-chip')?.textContent??null");
const footerKm = () => browser("document.querySelector('.footer-metrics span[title=\"方案总里程\"]')?.textContent??null");
const parse = bytes => bytes.toString('utf8').trim().split(/\r?\n/).map(line => line.split(','));
const summaryTotal = bytes => { const [head, ...rows] = parse(bytes); const col = head.indexOf('Distance(km)');
  return rows.reduce((sum, row) => sum + Number(row[col]), 0); };
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const legs = d => d.steps.slice(1).map((s, i) => s.arrival_min - (i === 0 ? d.steps[0].arrival_min : d.steps[i].finish_min));
const OSRM = 'http://127.0.0.1:5000';
async function tableSeconds(route) {
  const pts = route.steps.map(s => s.visit ? [s.visit.lat, s.visit.lng] : [45.40021, -73.51757]);
  const path = pts.map(([lat, lng]) => `${lng.toFixed(6)},${lat.toFixed(6)}`).join(';');
  const r = await fetch(`${OSRM}/table/v1/driving/${path}?sources=all&destinations=all&annotations=distance,duration`, {signal: AbortSignal.timeout(20000)});
  const body = await r.json();
  assert.equal(body.code, 'Ok', 'OSRM table for leg verification');
  return pts.slice(0, -1).map((_, i) => body.durations[i][i + 1]);
}
const MODAL = 'form[aria-label="司机约束"]';
async function openEdit() {
  await browser(`[...document.querySelectorAll('table.roster tbody tr')].find(tr=>tr.textContent.includes('RM-1')).querySelector('button').click()`);
  await wait(() => browser(`!!document.querySelector('${MODAL}')`), 'driver edit modal');
}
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
async function closeRoad() { await browser("document.querySelector('.map-road-panel header button')?.click()"); await sleep(300); }
async function solveTimed(p, options) {
  const started = Date.now();
  const r = await fetch(`${base}/api/projects/${p}/solve`, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({options}), signal: AbortSignal.timeout(20000)});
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

const result = {pid, did, sid, offlinePid, perfPid, checks: []};
const check = (name, ok, detail) => { result.checks.push({name, ok: Boolean(ok), detail}); assert.ok(ok, `${name}: ${JSON.stringify(detail)}`); };

try {
  // RM-01 geometric baseline v1: chip, metrics and footer km == summary CSV km; exports frozen.
  await coldLink(`${base}/#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'baseline gantt');
  const v1 = await readApi(`/solutions/${sid}`);
  assert.equal(v1.version_no, 1);
  const v1Solution = await exportCsv('solution', 'export-v1');
  const v1Summary = await exportCsv('summary', 'export-v1');
  check('RM-01 baseline chip geometric', await chip() === '几何估算', {chip: await chip()});
  check('RM-01 baseline metrics geometric', v1.metrics.matrix_mode === 'geometric' && v1.metrics.distance_source === 'geometric', v1.metrics);
  check('RM-01 footer km == summary CSV km', await footerKm() === `${summaryTotal(v1Summary).toFixed(2)} km`,
    {footer: await footerKm(), csv: summaryTotal(v1Summary)});
  await saveJson('v1.json', {metrics: v1.metrics, provenance: v1.matrix_provenance});

  // RM-02 settings toggle to road (UI select + save), API read-back.
  await navTo('settings');
  await wait(() => browser("[...document.querySelectorAll('.settings-form label')].some(l=>l.textContent.includes('距离/ETA 基准'))"), 'matrix_mode field');
  assert.equal(await setSelect('距离/ETA 基准', 'road'), 'road');
  await press('保存设置');
  await wait(() => browser("[...document.querySelectorAll('p[role=status]')].some(p=>p.textContent.includes('已保存'))"), 'settings saved');
  check('RM-02 settings road persisted', (await readApi(`/projects/${pid}/settings`)).settings.matrix_mode === 'road', null);
  await snapshot('01-settings-road');

  // RM-03 full re-solve in road mode: chip/metrics/provenance all OSRM.
  await navTo('plan');
  const v2 = await resolveToNew(v1.id);
  assert.equal(v2.version_no, 2);
  check('RM-03 road chip', await chip() === '路网OSRM', {chip: await chip()});
  check('RM-03 road metrics', v2.metrics.matrix_mode === 'road' && v2.metrics.distance_source === 'osrm'
    && v2.metrics.fallback_cells === 0 && !v2.metrics.degraded, v2.metrics);
  check('RM-03 provenance osrm', v2.matrix_provenance?.distance_source === 'osrm' && v2.matrix_provenance?.matrix_mode === 'road', v2.matrix_provenance);
  await snapshot('02-plan-road'); await saveJson('v2.json', {metrics: v2.metrics, provenance: v2.matrix_provenance});
  const v2Solution = await exportCsv('solution', 'export-v2');
  const v2Summary = await exportCsv('summary', 'export-v2');

  // RM-04 mileage consistency: footer == CSV == plan km (exact); panel road km within OSRM
  // snapping residual (route vs table snap independently, <=50m on this sample); per-leg
  // minutes are ceil of the authoritative /table seconds.
  const road = await openRoad(did, v2.id);
  const roadRow = road.rows.find(r => r.k === '路网预计里程');
  const planRow = road.rows.find(r => r.k === '当前方案里程');
  check('RM-04 panel road km == API', roadRow?.v === `${road.api.road_km.toFixed(2)} km`, {roadRow, api: road.api.road_km});
  check('RM-04 panel plan km == solved road km', planRow?.v === `${road.api.plan_distance_km.toFixed(2)} km`
    && road.api.plan_distance_km === v2.metrics.total_distance_km, {plan: road.api.plan_distance_km, metrics: v2.metrics.total_distance_km});
  check('RM-04 route/table snapping residual <= 50m', Math.abs(road.api.road_km - road.api.plan_distance_km) <= 0.05,
    {routeKm: road.api.road_km, tableKm: road.api.plan_distance_km});
  check('RM-04 footer == plan == CSV', await footerKm() === `${road.api.plan_distance_km.toFixed(2)} km`
    && Math.abs(summaryTotal(v2Summary) - road.api.plan_distance_km) < 0.005,
    {footer: await footerKm(), plan: road.api.plan_distance_km, csv: summaryTotal(v2Summary)});
  const route2 = v2.drivers.find(d => d.id === did);
  const seconds2 = await tableSeconds(route2);
  const expected2 = seconds2.map(s => Math.ceil(s / 60));
  check('RM-04 each leg = ceil(table seconds/60)', JSON.stringify(legs(route2)) === JSON.stringify(expected2),
    {actual: legs(route2), expected: expected2, seconds: seconds2});
  await snapshot('03-road-panel-match');
  await saveJson('03-road-panel-match.json', {api: {road_km: road.api.road_km, plan_distance_km: road.api.plan_distance_km,
    legs: road.api.legs, status: road.api.status, source: road.api.source}, rows: road.rows, legs: legs(route2), expected: expected2, tableSeconds: seconds2});
  await closeRoad();

  // RM-05 lock order, set 130%, re-solve: travel scales on road seconds, service/km unchanged, wait grows.
  await navTo('drivers');
  await press('全部锁定');
  check('RM-05 driver locked', (await readApi(`/projects/${pid}/drivers`)).items.find(d => d.id === did).locked === 1, null);
  await openEdit();
  await setInput(`${MODAL} input[name=speed_factor_pct]`, '130');
  await browser(`document.querySelector('${MODAL} button.primary').click()`);
  await wait(() => browser(`!document.querySelector('${MODAL}')`), 'modal saved');
  await navTo('plan');
  const v3 = await resolveToNew(v2.id);
  assert.equal(v3.version_no, 3);
  const route3 = v3.drivers.find(d => d.id === did);
  check('RM-05 locked order preserved', JSON.stringify(visitIds(route2)) === JSON.stringify(visitIds(route3)),
    {before: visitIds(route2), after: visitIds(route3)});
  check('RM-05 km unchanged', v3.metrics.total_distance_km === v2.metrics.total_distance_km
    && route3.steps.every((s, i) => s.distance_m === route2.steps[i].distance_m),
    {before: v2.metrics.total_distance_km, after: v3.metrics.total_distance_km});
  const serviceSame = route2.steps.slice(1, -1).every((s, i) =>
    s.finish_min - s.start_min === route3.steps[i + 1].finish_min - route3.steps[i + 1].start_min);
  check('RM-05 service unchanged', serviceSame, null);
  const seconds3 = await tableSeconds(route3);
  const expected3 = seconds3.map(s => Math.ceil(s / 1.3 / 60));
  check('RM-05 each leg = ceil(table seconds/1.3/60)', JSON.stringify(legs(route3)) === JSON.stringify(expected3),
    {actual: legs(route3), expected: expected3, seconds: seconds3});
  const waitVisit = v1.drivers.find(d => d.id === did).steps.find(s => s.visit?.tw_start === 900);
  const stop2 = route2.steps.find(s => s.visit_id === waitVisit.visit_id);
  const stop3 = route3.steps.find(s => s.visit_id === waitVisit.visit_id);
  check('RM-05 early arrival waits longer at 130%', stop2.start_min === 900 && stop3.start_min === 900
    && stop3.idle_min > stop2.idle_min, {slow: {start: stop2.start_min, idle: stop2.idle_min}, fast: {start: stop3.start_min, idle: stop3.idle_min}});
  check('RM-05 return earlier, total time lower', route3.steps.at(-1).arrival_min < route2.steps.at(-1).arrival_min
    && v3.metrics.total_time_min < v2.metrics.total_time_min,
    {before: {returned: route2.steps.at(-1).arrival_min, time: v2.metrics.total_time_min},
     after: {returned: route3.steps.at(-1).arrival_min, time: v3.metrics.total_time_min}});
  check('RM-05 speed_sources factor', v3.speed_sources[String(did)].effective === 'factor', v3.speed_sources);
  await snapshot('04-plan-130');
  await saveJson('04-plan-130.json', {v2: v2.metrics, v3: v3.metrics, legs2: legs(route2), legs3: legs(route3),
    expected3, seconds: seconds3, wait: {slow: stop2, fast: stop3}, speed_sources: v3.speed_sources});
  const v3Solution = await exportCsv('solution', 'export-v3');
  const v3Summary = await exportCsv('summary', 'export-v3');

  // RM-06 frozen prune contract: a second full solve drops the intermediate solved version,
  // so Undo is disabled across the gap; a manual edit (edited status, retained) restores a
  // contiguous chain and must keep the road provenance of the saved snapshot.
  const pruned = await fetch(`${base}/api/solutions/${v2.id}`, {signal: AbortSignal.timeout(20000)});
  check('RM-06 intermediate solved version pruned', pruned.status === 404, {status: pruned.status});
  check('RM-06 undo disabled across prune gap', v3.can_undo === false && v3.can_revert === true,
    {can_undo: v3.can_undo, can_revert: v3.can_revert});
  await browser(`document.querySelector('.gantt-row[data-driver-id="${did}"] .driver-menu').click()`);
  await wait(() => browser("!!document.querySelector('.route-menu')"), 'route menu');
  await browser(`[...document.querySelectorAll('.route-menu button')].find(b=>b.textContent.includes('反序')).click()`);
  const v4 = await wait(async () => { const s = await currentSolution(); return s && s.id !== v3.id ? s : null; }, 'reversed edited version');
  await syncDom(v4);
  check('RM-06 edited version keeps road provenance', await chip() === '路网OSRM'
    && v4.matrix_provenance?.distance_source === 'osrm' && v4.metrics.matrix_mode === 'road',
    {chip: await chip(), provenance: v4.matrix_provenance});
  await exportCsv('solution', 'export-v4-reversed');
  await exportCsv('summary', 'export-v4-reversed');
  await press('Undo');
  const undone = await wait(async () => { const s = await currentSolution(); return s && s.id === v3.id ? s : null; }, 'undo to v3');
  await syncDom(undone);
  check('RM-06 undo chip road', await chip() === '路网OSRM', {chip: await chip()});
  check('RM-06 undo provenance osrm', undone.matrix_provenance?.distance_source === 'osrm', undone.matrix_provenance);
  check('RM-06 v3 solution CSV byte-identical', Buffer.compare(await exportCsv('solution', 'export-v3'), v3Solution) === 0, null);
  check('RM-06 v3 summary CSV byte-identical', Buffer.compare(await exportCsv('summary', 'export-v3'), v3Summary) === 0, null);
  await snapshot('05-undo-road-v3');
  await press('Redo');
  const redone = await wait(async () => { const s = await currentSolution(); return s && s.id === v4.id ? s : null; }, 'redo to v4');
  await syncDom(redone);
  check('RM-06 redo chip road', await chip() === '路网OSRM', {chip: await chip()});

  // RM-07 offline server: road mode degrades visibly; chip + MATRIX_DEGRADED warning + CSV == footer.
  await coldLink(`${offlineBase}/#/p/${offlinePid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'offline baseline gantt');
  const offV1 = await currentSolution(offlineBase, offlinePid);
  const offV1Summary = await exportCsv('summary', 'export-offline-v1', offlineBase, offlinePid);
  await patchSettings('road', offlineBase, offlinePid);
  const offV2 = await resolveToNew(offV1.id, offlineBase, offlinePid);
  check('RM-07 degraded chip', await chip() === '路网降级·几何', {chip: await chip()});
  check('RM-07 degraded metrics', offV2.metrics.matrix_mode === 'road' && offV2.metrics.distance_source === 'geometric'
    && Boolean(offV2.metrics.degraded), offV2.metrics);
  await browser("document.querySelector('button.footer-warnings').click()");
  const popText = await wait(() => browser("document.querySelector('.warning-pop')?.textContent??null"), 'warning pop');
  check('RM-07 MATRIX_DEGRADED warning visible', popText.includes('MATRIX_DEGRADED') && popText.includes('几何估算'), popText);
  await snapshot('06-degraded-warnings');
  await browser("document.querySelector('.warning-pop header button')?.click()");
  const offV2Summary = await exportCsv('summary', 'export-offline-v2', offlineBase, offlinePid);
  // The degraded full re-solve may reorder stops, so its geometric km need not equal the seed
  // byte-for-byte; it must stay in the geometric band (far from the online road mileage).
  check('RM-07 degraded footer == CSV, geometric caliber', await footerKm() === `${summaryTotal(offV2Summary).toFixed(2)} km`
    && Math.abs(summaryTotal(offV2Summary) - summaryTotal(offV1Summary)) < 0.01
    && Math.abs(summaryTotal(offV2Summary) - summaryTotal(v2Summary)) > 1,
    {footer: await footerKm(), degradedCsv: summaryTotal(offV2Summary), geometricCsv: summaryTotal(offV1Summary), roadCsv: summaryTotal(v2Summary)});
  await saveJson('06-degraded.json', {metrics: offV2.metrics, provenance: offV2.matrix_provenance, warnings: offV2.warnings, popText});
  await snapshot('07-degraded-plan');

  // RM-08 back online, switch to geometric: chip geometric, 31-column contract, km differs from road.
  await coldLink(`${base}/#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'online gantt');
  await navTo('settings');
  await wait(() => browser("[...document.querySelectorAll('.settings-form label')].some(l=>l.textContent.includes('距离/ETA 基准'))"), 'matrix_mode field');
  await setSelect('距离/ETA 基准', 'geometric');
  await press('保存设置');
  await wait(() => browser("[...document.querySelectorAll('p[role=status]')].some(p=>p.textContent.includes('已保存'))"), 'settings saved');
  await navTo('plan');
  const v5 = await resolveToNew(v4.id);
  assert.equal(v5.version_no, 5);
  check('RM-08 geometric chip', await chip() === '几何估算', {chip: await chip()});
  check('RM-08 geometric metrics', v5.metrics.matrix_mode === 'geometric' && v5.metrics.distance_source === 'geometric', v5.metrics);
  const v5Solution = await exportCsv('solution', 'export-v5');
  const v5Summary = await exportCsv('summary', 'export-v5');
  check('RM-08 solution CSV 31 columns', parse(v5Solution)[0].length === 31, {columns: parse(v5Solution)[0].length});
  check('RM-08 geometric km != road km', Math.abs(summaryTotal(v5Summary) - summaryTotal(v2Summary)) > 0.01,
    {geometric: summaryTotal(v5Summary), road: summaryTotal(v2Summary)});
  // Project export always reads the ACTIVE solution; temporarily activate v1 to prove its
  // frozen bytes survive every road-mode operation, then restore v5 for RM-09.
  await activate(v1.id);
  const refrozenSolution = await exportCsv('solution', 'export-v1-refrozen');
  const refrozenSummary = await exportCsv('summary', 'export-v1-refrozen');
  await activate(v5.id);
  check('RM-08 v1 geometric export still frozen', Buffer.compare(refrozenSolution, v1Solution) === 0
    && Buffer.compare(refrozenSummary, v1Summary) === 0,
    {solutionBytes: refrozenSolution.length, summaryBytes: refrozenSummary.length});
  await snapshot('08-plan-geometric'); await saveJson('v5.json', {metrics: v5.metrics, provenance: v5.matrix_provenance});

  // RM-09 refresh keeps the active version; Undo reads the edited road version's own provenance.
  await coldLink(`${base}/#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'refresh gantt');
  check('RM-09 refresh keeps geometric v5', await chip() === '几何估算' && (await currentSolution()).id === v5.id, {chip: await chip()});
  await press('Undo');
  const back = await wait(async () => { const s = await currentSolution(); return s && s.id === v4.id ? s : null; }, 'undo to edited road v4 after refresh');
  await syncDom(back);
  check('RM-09 undo reads road provenance', await chip() === '路网OSRM' && back.matrix_provenance?.distance_source === 'osrm',
    {chip: await chip(), provenance: back.matrix_provenance});
  await snapshot('09-refresh-undo');

  // RM-10 perf: 150 points / 6 cars, road mode. Production spawns a FRESH solver subprocess per
  // job (jobs.py _worker), so the in-memory matrix cache never crosses jobs: both API solves are
  // end-to-end cold walls (must be <=30s). The cache-empty vs cache-hit MATRIX split is measured
  // in-process by tests/perf_road_matrix.py -> perf-inprocess.json (run before this harness).
  await patchSettings('road', base, perfPid);
  const solve1 = await solveTimed(perfPid, {time_limit_s: 10});
  const solve2 = await solveTimed(perfPid, {time_limit_s: 10});
  const perfPlan = await readApi(`/solutions/${solve1.job.result.solution_id}`);
  check('RM-10 solve wall #1 <= 30s', solve1.wall_ms <= 30000, {wall_ms: solve1.wall_ms, solve_ms: perfPlan.metrics.solve_ms});
  check('RM-10 solve wall #2 <= 30s', solve2.wall_ms <= 30000, {wall_ms: solve2.wall_ms});
  check('RM-10 perf road source', perfPlan.metrics.distance_source === 'osrm' && perfPlan.metrics.matrix_mode === 'road', perfPlan.metrics);
  const assigned = perfPlan.drivers.reduce((sum, d) => sum + d.steps.filter(s => s.visit_id != null).length, 0);
  check('RM-10 150 stops accounted', assigned + perfPlan.unserved.length === 150 && perfPlan.drivers.length <= 6,
    {assigned, unserved: perfPlan.unserved.length, cars: perfPlan.drivers.length});
  const matrixInprocess = JSON.parse(await readFile(resolve(out, 'perf-inprocess.json'), 'utf-8'));
  check('RM-10 matrix cache hit faster than cold (in-process)', matrixInprocess.hot_ms < matrixInprocess.cold_ms
    && matrixInprocess.mode === 'road' && matrixInprocess.source === 'osrm' && matrixInprocess.fallback_cells === 0, matrixInprocess);
  result.perf = {solve1_wall_ms: solve1.wall_ms, solve2_wall_ms: solve2.wall_ms, solve_ms: perfPlan.metrics.solve_ms,
    metrics: perfPlan.metrics, assigned, unserved: perfPlan.unserved.length, matrix_inprocess: matrixInprocess};
  await saveJson('perf.json', result.perf);

  result.passed = true;
} catch (error) {
  result.passed = false;
  result.error = String(error?.stack ?? error);
  await snapshot('failure').catch(() => {});
}
await saveJson('result.json', result);
console.log(JSON.stringify({passed: result.passed, checks: result.checks.length, error: result.error ?? null}));
process.exit(result.passed ? 0 : 1);