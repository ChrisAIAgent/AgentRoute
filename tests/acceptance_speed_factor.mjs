// Usage: node tests/acceptance_speed_factor.mjs BASE DEBUG_PORT OUT PID DRIVER_ID SOLUTION_ID
// B1 browser acceptance: driver edit (default 100% / set 130% / conflict hint / range guard),
// import preview conflict warning with row+field, locked re-solve ETA scaling (travel only),
// saved-version fidelity (Undo restores v1 steps and byte-identical CSV), Redo back to v2.
import assert from 'node:assert/strict';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const [base, debugPort, out, pidArg, driverArg, solutionArg] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1', 'BASE must be 127.0.0.1');
assert(base && debugPort && out && pidArg && driverArg && solutionArg,
  'args: BASE DEBUG_PORT OUT PID DRIVER_ID SOLUTION_ID');
const pid = Number(pidArg), did = Number(driverArg), sid = Number(solutionArg);
await mkdir(out, {recursive: true});
await mkdir(resolve(out, 'export-before'), {recursive: true});
await mkdir(resolve(out, 'export-after'), {recursive: true});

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
async function readApi(path) { const r = await fetch(base + '/api' + path, {signal: AbortSignal.timeout(20000)}); if (!r.ok) throw Error(`API ${path} -> ${r.status}: ${await r.text()}`); return r.json(); }
async function exportCsv(kind, dir) {
  const r = await fetch(`${base}/api/projects/${pid}/export/${kind}`, {signal: AbortSignal.timeout(20000)});
  assert.equal(r.status, 200, `export ${kind} -> ${r.status}`);
  const bytes = Buffer.from(await r.arrayBuffer());
  await writeFile(resolve(out, dir, kind + '.csv'), bytes);
  return bytes;
}
const NAV = {projects: 0, stops: 1, drivers: 2, plan: 3, settings: 4};
const navTo = async key => { await browser(`document.querySelectorAll('nav button')[${NAV[key]}].click()`); await sleep(500); };
async function coldLink(hash) {
  await cdp('Page.navigate', {url: 'about:blank'});
  await wait(() => browser("location.href==='about:blank'"), 'blank document');
  await cdp('Page.navigate', {url: base + '/' + hash});
  await wait(() => browser(`location.hash===${JSON.stringify(hash)}`), 'address ' + hash);
}
const setInput = (selector, value) => browser(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});
  const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
  set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));return el.value;})()`);
const MODAL = 'form[aria-label="司机约束"]';
const openEdit = async () => {
  await browser(`[...document.querySelectorAll('table.roster tbody tr')].find(tr=>tr.textContent.includes('SPEED-1')).querySelector('button').click()`);
  await wait(() => browser(`!!document.querySelector('${MODAL}')`), 'driver edit modal');
};
const modalValues = () => browser(`(()=>{const f=document.querySelector('${MODAL}');
  return {kmh:f.querySelector('input[name=speed_kmh]').value,pct:f.querySelector('input[name=speed_factor_pct]').value,
    hint:[...f.querySelectorAll('p')].map(p=>p.textContent).find(t=>t.includes('优先'))??null};})()`);
const saveModal = async () => { await browser(`document.querySelector('${MODAL} button.primary').click()`);
  await wait(() => browser(`!document.querySelector('${MODAL}')`), 'modal saved and closed'); };
const driverItem = async () => (await readApi(`/projects/${pid}/drivers`)).items.find(d => d.id === did);
const currentSolution = async () => { const p = await readApi(`/projects/${pid}`); return p.current_solution ? readApi(`/solutions/${p.current_solution}`) : null; };
const visitIds = d => d.steps.filter(s => s.visit_id != null).map(s => s.visit_id);
const legs = d => d.steps.slice(1).map((s, i) => s.arrival_min - (i === 0 ? d.steps[0].arrival_min : d.steps[i].finish_min));

const result = {pid, did, sid, checks: []};
const check = (name, ok, detail) => { result.checks.push({name, ok: Boolean(ok), detail}); assert.ok(ok, `${name}: ${JSON.stringify(detail)}`); };

try {
  // SF-01 baseline: v1 active at 100%, export bytes frozen for later comparison.
  await coldLink(`#/p/${pid}/plan`);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'baseline gantt');
  const baseline = await readApi(`/solutions/${sid}`);
  assert.equal(baseline.version_no, 1);
  await saveJson('baseline-v1.json', baseline);
  const beforeSolution = await exportCsv('solution', 'export-before');
  const beforeSummary = await exportCsv('summary', 'export-before');

  // SF-02 edit modal defaults: empty km/h, factor 100%.
  await navTo('drivers');
  await wait(() => browser("[...document.querySelectorAll('table.roster tbody tr')].some(tr=>tr.textContent.includes('SPEED-1'))"), 'roster row');
  await openEdit();
  const defaults = await modalValues();
  check('edit defaults 100% and empty km/h', defaults.kmh === '' && defaults.pct === '100', defaults);
  await snapshot('01-edit-default'); await saveJson('01-edit-default.json', defaults);

  // SF-03 set 130% and save; API read-back carries speed_factor (Agent-visible field).
  await setInput(`${MODAL} input[name=speed_factor_pct]`, '130');
  await snapshot('02-edit-130');
  await saveModal();
  const after130 = await driverItem();
  check('saved speed_factor 1.3, km/h stays null', after130.speed_factor === 1.3 && after130.speed_kmh === null,
    {speed_factor: after130.speed_factor, speed_kmh: after130.speed_kmh});
  await saveJson('03-driver-after-130.json', after130);

  // SF-04 conflict hint when both speeds are filled; clearing km/h keeps the factor.
  await openEdit();
  await setInput(`${MODAL} input[name=speed_kmh]`, '52');
  const conflict = await wait(async () => { const v = await modalValues(); return v.hint ? v : null; }, 'conflict hint');
  check('conflict hint mentions km/h precedence', conflict.hint.includes('优先'), conflict);
  await snapshot('04-conflict-hint'); await saveJson('04-conflict-hint.json', conflict);
  await setInput(`${MODAL} input[name=speed_kmh]`, '');
  await saveModal();
  const cleared = await driverItem();
  check('cleared km/h keeps factor 1.3', cleared.speed_factor === 1.3 && cleared.speed_kmh === null, cleared);

  // SF-05 range guard: 250% cannot be submitted (client max 190, backend 0.1–1.9 in pytest).
  await openEdit();
  await setInput(`${MODAL} input[name=speed_factor_pct]`, '250');
  await browser(`document.querySelector('${MODAL} button.primary').click()`);
  await sleep(400);
  const guard = await browser(`(()=>{const f=document.querySelector('${MODAL}');
    return {open:!!f,overflow:f?f.querySelector('input[name=speed_factor_pct]').validity.rangeOverflow:false};})()`);
  check('250% blocked by range guard', guard.open && guard.overflow, guard);
  await snapshot('05-range-guard'); await saveJson('05-range-guard.json', guard);
  await setInput(`${MODAL} input[name=speed_factor_pct]`, '130');
  await browser(`[...document.querySelectorAll('${MODAL} button')].find(b=>b.textContent.trim()==='取消').click()`);
  await wait(() => browser(`!document.querySelector('${MODAL}')`), 'modal cancelled');

  // SF-06 import preview conflict warning with original row number and field; nothing committed.
  await browser("document.querySelector('.nav-upload').click()");
  await wait(() => browser("!!document.querySelector('input[type=file]')"), 'upload input');
  await browser(`(()=>{const s=document.querySelector('.actions select');s.value='drivers';s.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const {root} = await cdp('DOM.getDocument');
  const {nodeId} = await cdp('DOM.querySelector', {nodeId: root.nodeId, selector: 'input[type=file]'});
  await cdp('DOM.setFileInputFiles', {nodeId, files: [resolve('tests/fixtures/speed-conflict.csv')]});
  await wait(() => browser("[...document.querySelectorAll('p[role=status]')].some(p=>p.textContent.trim()==='Uploaded')"), 'preview ready', 60000);
  const report = await browser(`(()=>{const rows=[...document.querySelectorAll('.report table tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent.trim()));
    return {summary:document.querySelector('.report p').textContent,rows,
      commitEnabled:!!([...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='确认入库'&&!b.disabled))};})()`);
  const warningRow = report.rows.find(r => r[0] === '2' && r[2] === 'driving_speed_ratio' && r[3].includes('优先'));
  check('preview warns row 2 driving_speed_ratio', Boolean(warningRow) && report.summary.includes('0 阻断') && report.summary.includes('1 警告') && report.commitEnabled, report);
  await snapshot('06-upload-conflict'); await saveJson('06-upload-conflict.json', report);
  await navTo('drivers');
  check('preview did not commit drivers', (await readApi(`/projects/${pid}/drivers`)).items.length === 1, null);

  // SF-07 lock the driver so the re-solve keeps the exact stop order, then Reoptimize at 130%.
  await press('全部锁定');
  check('driver locked', (await driverItem()).locked === 1, null);
  await navTo('plan');
  await press('Reoptimize');
  await wait(() => browser("!!document.querySelector('form[aria-label=\"重新优化设置\"] button.primary:enabled')"), 'optimize dialog');
  await browser("document.querySelector('form[aria-label=\"重新优化设置\"] button.primary').click()");
  const fast = await wait(async () => { const s = await currentSolution(); return s && s.id !== sid ? s : null; }, 're-solved v2', 120000);
  await wait(() => browser("document.querySelectorAll('.gantt-block[data-step-id]').length>0"), 'v2 gantt');
  assert.equal(fast.version_no, 2);
  const slowRoute = baseline.drivers.find(d => d.id === did), fastRoute = fast.drivers.find(d => d.id === did);
  check('locked order preserved', JSON.stringify(visitIds(slowRoute)) === JSON.stringify(visitIds(fastRoute)),
    {before: visitIds(slowRoute), after: visitIds(fastRoute)});
  const serviceSame = slowRoute.steps.slice(1, -1).every((s, i) =>
    s.finish_min - s.start_min === fastRoute.steps[i + 1].finish_min - fastRoute.steps[i + 1].start_min);
  const distanceSame = slowRoute.steps.every((s, i) => s.distance_m === fastRoute.steps[i].distance_m);
  check('service durations unchanged', serviceSame, null);
  check('leg distances unchanged', distanceSame && fast.metrics.total_distance_km === baseline.metrics.total_distance_km,
    {before: baseline.metrics.total_distance_km, after: fast.metrics.total_distance_km});
  const slowLegs = legs(slowRoute), fastLegs = legs(fastRoute);
  const expected = fastRoute.steps.slice(1).map(s => Math.ceil((s.distance_m / 1.5) * 1.3 / 1000 / 40 * 60 / 1.3));
  check('each leg = ceil(base/1.3)', JSON.stringify(fastLegs) === JSON.stringify(expected), {slowLegs, fastLegs, expected});
  check('return earlier, total time lower', fastRoute.steps.at(-1).arrival_min < slowRoute.steps.at(-1).arrival_min
    && fast.metrics.total_time_min < baseline.metrics.total_time_min,
    {before: {returned: slowRoute.steps.at(-1).arrival_min, time: baseline.metrics.total_time_min},
     after: {returned: fastRoute.steps.at(-1).arrival_min, time: fast.metrics.total_time_min}});
  check('speed_sources records factor', fast.speed_sources[String(did)].effective === 'factor'
    && fast.speed_sources[String(did)].speed_factor === 1.3, fast.speed_sources);
  await snapshot('07-plan-130'); await saveJson('07-plan-130.json', {baseline: baseline.metrics, fast: fast.metrics, slowLegs, fastLegs, expected, speed_sources: fast.speed_sources});
  const afterSolution = await exportCsv('solution', 'export-after');
  const afterSummary = await exportCsv('summary', 'export-after');

  // SF-08 CSV contract: distance/duration/order columns identical, only times move.
  const parse = bytes => bytes.toString('utf8').trim().split(/\r?\n/).map(line => line.split(','));
  const [headA, ...rowsA] = parse(beforeSolution), [headB, ...rowsB] = parse(afterSolution);
  check('solution CSV header unchanged', JSON.stringify(headA) === JSON.stringify(headB), null);
  const col = name => headA.indexOf(name);
  const fixedCols = ['Driver Name', 'Stop Number', 'Visit Name', 'Duration', 'Distance(km)', 'Load'];
  const sameFixed = rowsA.length === rowsB.length && rowsA.every((row, i) =>
    fixedCols.every(name => row[col(name)] === rowsB[i][col(name)]));
  check('CSV order/duration/distance columns identical', sameFixed, {fixedCols});
  const [sumHeadA, ...sumRowsA] = parse(beforeSummary), [sumHeadB, ...sumRowsB] = parse(afterSummary);
  const sumCol = name => sumHeadA.indexOf(name);
  check('summary distance identical, time lower',
    JSON.stringify(sumHeadA) === JSON.stringify(sumHeadB)
    && sumRowsA.every((row, i) => row[sumCol('Distance(km)')] === sumRowsB[i][sumCol('Distance(km)')])
    && Number(sumRowsB[0][sumCol('Time(min)')]) < Number(sumRowsA[0][sumCol('Time(min)')]),
    {before: sumRowsA[0], after: sumRowsB[0]});

  // SF-09 Undo restores v1 exactly: steps, speed_sources and byte-identical exports.
  await press('Undo');
  const undone = await wait(async () => { const s = await currentSolution(); return s && s.id === sid ? s : null; }, 'undo to v1');
  check('undo restores v1 steps', JSON.stringify(undone.drivers) === JSON.stringify(baseline.drivers), null);
  check('v1 speed_sources still default', undone.speed_sources[String(did)].effective === 'default', undone.speed_sources);
  check('v1 solution CSV byte-identical', Buffer.compare(await exportCsv('solution', 'export-before'), beforeSolution) === 0, null);
  check('v1 summary CSV byte-identical', Buffer.compare(await exportCsv('summary', 'export-before'), beforeSummary) === 0, null);
  await snapshot('08-undo-v1');

  // SF-10 Redo returns to the 130% version with its recorded source.
  await press('Redo');
  const redone = await wait(async () => { const s = await currentSolution(); return s && s.id === fast.id ? s : null; }, 'redo to v2');
  check('redo restores factor source', redone.speed_sources[String(did)].effective === 'factor', redone.speed_sources);
  await snapshot('09-redo-v2');
  await saveJson('redo-v2.json', {id: redone.id, version_no: redone.version_no, speed_sources: redone.speed_sources});

  result.passed = true;
} catch (error) {
  result.passed = false;
  result.error = String(error?.stack ?? error);
  await snapshot('failure').catch(() => {});
}
await saveJson('result.json', result);
console.log(JSON.stringify({passed: result.passed, checks: result.checks.length, error: result.error ?? null}));
process.exit(result.passed ? 0 : 1);