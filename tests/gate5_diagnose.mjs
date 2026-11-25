// Diagnostic-only three-way comparison. NOT the formal acceptance harness.
// Usage: node tests/gate5_diagnose.mjs BASE DEBUG_PORT LOAD_DIR OUT DIAG MODE
//   DIAG = none | hide-gantt | hide-map   (visibility isolation, full DOM/lasso semantics kept)
//   MODE = frames | light | full          (frames = rAF gaps only, no CDP tracing overhead)
// Same build, same 300/10 data, same operation sequence as the formal run.
import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {observeBrowser, exerciseMap, frameStats, phaseFor, summarize} from './gate5_performance.mjs';

const [base, debugPort, load, out, diag = 'none', mode = 'light'] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1');
assert(['none', 'hide-gantt', 'hide-map'].includes(diag));
assert(['frames', 'light', 'full'].includes(mode));
await mkdir(out, {recursive:true});

const tabs = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
const requests = new Map();
const listeners = new Map();
let sequence = 0;
socket.onmessage = ({data}) => {
  const message = JSON.parse(data);
  requests.get(message.id)?.(message);
  listeners.get(message.method)?.(message.params);
};
function once(method) {
  return new Promise(resolve => {
    listeners.set(method, params => { listeners.delete(method); resolve(params); });
  });
}
function cdp(method, params = {}) {
  return new Promise((ok, fail) => {
    const id = ++sequence;
    requests.set(id, message => {
      requests.delete(id);
      if (message.error) fail(Error(JSON.stringify(message.error)));
      else ok(message.result);
    });
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function browser(expression) {
  const value = await cdp('Runtime.evaluate', {expression, returnByValue:true, awaitPromise:true});
  if (value.exceptionDetails) throw Error(value.exceptionDetails.exception?.description ?? expression);
  return value.result.value;
}
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
async function wait(fn, label, limit = 7000) {
  const end = performance.now() + limit;
  while (performance.now() < end) {
    const result = await fn();
    if (result) return result;
    await sleep(70);
  }
  throw Error(`Timed out: ${label}`);
}
const button = label => `[...document.querySelectorAll('button:enabled')].find(b=>b.textContent.trim()===${JSON.stringify(label)})`;
async function press(label) {
  await wait(() => browser(`!!${button(label)}`), label);
  await browser(`${button(label)}.click()`);
}
async function readApi(path) {
  const response = await fetch(base + '/api' + path, {signal:AbortSignal.timeout(8000)});
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
async function upload(kind, path) {
  await press('Upload');
  await wait(() => browser("!!document.querySelector('input[type=file]')"), 'upload input');
  await browser(`(()=>{const field=document.querySelector('.actions select');field.value='${kind}';field.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  const {root} = await cdp('DOM.getDocument');
  const {nodeId} = await cdp('DOM.querySelector', {nodeId:root.nodeId, selector:'input[type=file]'});
  await cdp('DOM.setFileInputFiles', {nodeId, files:[resolve(path)]});
  await press('确认入库');
}
async function create(name, dir, visits, drivers) {
  await cdp('Page.navigate', {url:base});
  await press('Create');
  await browser(`(()=>{const f=document.querySelector('.project-form');f.querySelector('[name=name]').value='${name}';f.querySelector('[name=date]').value='2026-11-17';f.requestSubmit()})()`);
  await wait(() => browser("!!document.querySelector('nav button:nth-of-type(4):enabled')"), 'project page');
  await upload('drivers', resolve(dir, 'drivers.xlsx'));
  await wait(() => browser("document.querySelectorAll('tbody>tr').length===" + drivers), 'driver rows');
  await upload('visits', resolve(dir, 'stops.xlsx'));
  await wait(() => browser("!!document.querySelector('input[aria-label=\"Search stops\"]')"), 'stop list after import');
  const project = await wait(async () => (await readApi('/projects')).items.find(p =>
    p.name === name && p.visit_count === visits && p.driver_count === drivers), 'imported counts');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===" + drivers), 'draft timeline');
  return project;
}

async function collectTrace(once, out, run) {
  const complete = once('Tracing.tracingComplete');
  await cdp('Tracing.end');
  const {stream} = await complete;
  const sections = [];
  for (;;) {
    const part = await cdp('IO.read', {handle:stream});
    sections.push(part.base64Encoded ? Buffer.from(part.data,'base64').toString('utf8') : part.data);
    if (part.eof) break;
  }
  await cdp('IO.close', {handle:stream});
  const raw = sections.join('');
  const name = 'run-' + run + '.trace.json';
  await writeFile(resolve(out, name), raw);
  return {name, events:JSON.parse(raw).traceEvents};
}

function framesOnly(state) {
  const marks = state.markers;
  const durations = {solve:[], firstPaint:[], afterPaint:[]};
  const longFrames = [];
  for (let i = 1; i < state.frames.length; i++) {
    const start = state.frames[i-1], end = state.frames[i];
    if (start < marks.started || end > marks.ended) continue;
    const phase = phaseFor(start, end, marks);
    durations[phase].push(end - start);
    if (end - start > 100) longFrames.push({phase, duration:end-start, fromSolveFinish:start-marks.solveFinished});
  }
  const phases = Object.fromEntries(Object.entries(durations).map(([name, frames]) => [name, frameStats(frames)]));
  const interaction = frameStats([...durations.solve, ...durations.afterPaint]);
  const solveMs = marks.solveFinished - marks.started;
  const firstPaintMs = marks.painted - marks.returned;
  const statusPainted = state.statusFrames.some(frame => frame >= marks.returned && frame < marks.painted);
  const interactionPassed = [phases.solve, phases.afterPaint].every(stats =>
    stats.frames > 0 && stats.p95 <= 50 && stats.max <= 150 && stats.blocked === 0);
  return {trace:null, solveMs, returnAfterSolveMs:marks.returned-marks.solveFinished, firstPaintMs,
    paintMaxTask:null, statusPainted, phases, interaction, topTasks:[], longFrames,
    frames:frameStats(Object.values(durations).flat()),
    passed:interactionPassed && firstPaintMs <= 800 && statusPainted && solveMs <= 90000};
}

try {
  await cdp('Page.enable');
  await cdp('Network.enable');
  await cdp('Network.setBlockedURLs', {urls:['https://*']});
  await cdp('Emulation.setDeviceMetricsOverride', {width:1400, height:980, deviceScaleFactor:1, mobile:false});
  const project = await create('Diag ' + diag + ' ' + mode + ' ' + Date.now(), load, 300, 10);
  if (diag !== 'none') await browser(`document.body.classList.add('diag-${diag}')`);
  await wait(() => browser("document.querySelectorAll('.map-stop.unassigned-marker').length===300"), '300 draft markers');
  await press('Reoptimize');
  await wait(() => browser("!!document.querySelector('form[role=dialog] button.primary:enabled')"), 'solver dialog');
  await sleep(250);
  const tracing = mode !== 'frames';
  if (tracing) {
    const categories = ['devtools.timeline','blink.user_timing','toplevel'];
    if (mode === 'full') categories.push('disabled-by-default-devtools.timeline','v8','disabled-by-default-v8.cpu_profiler');
    await cdp('Tracing.start', {transferMode:'ReturnAsStream', categories:categories.join(',')});
  }
  let trace;
  try {
    await browser(`(${observeBrowser.toString()})(${project.id})`);
    await browser("window.gate5.mark('started');document.querySelector('form[role=dialog] button.primary').click()");
    await wait(() => browser(`!!localStorage.getItem('solve-${project.id}')`), 'active solve');
    const drawButton = "document.querySelector('.map-tools button')";
    await browser(`${drawButton}.click()`);
    assert.equal(await browser(`${drawButton}.getAttribute('aria-pressed')`), 'true');
    await browser(`${drawButton}.click()`);
    await wait(() => browser("window.gate5.markers.painted && !!document.querySelector('.reoptimize:enabled')"), 'painted solution', 110000);
    await sleep(250);
    const lassoSelected = await exerciseMap({browser, cdp, sleep, wait});
    await sleep(320);
    const state = await browser("window.gate5.mark('ended');window.gate5.stop();window.gate5");
    if (tracing) trace = await collectTrace(once, out, 1);
    await writeFile(resolve(out, 'run-1.frames.json'), JSON.stringify(state, null, 2));
    const plan = await readApi('/solutions/' + state.solutionId);
    assert.equal(plan.status, 'solved');
    assert.equal(plan.drivers.flatMap(d => d.steps).filter(s => s.visit_id != null).length, 300);
    const summary = tracing ? summarize(state, trace) : framesOnly(state);
    const result = {diag, mode, lassoSelected, ...summary};
    await writeFile(resolve(out, 'result.json'), JSON.stringify(result, null, 2));
    const {longFrames, topTasks, ...brief} = result;
    console.log(JSON.stringify(brief));
  } finally {
    if (tracing && !trace) await collectTrace(once, out, 1).catch(() => {});
  }
} catch (failure) {
  const shot = await cdp('Page.captureScreenshot', {format:'png'}).catch(() => null);
  if (shot) await writeFile(resolve(out, 'failure.png'), Buffer.from(shot.data, 'base64'));
  throw failure;
} finally {
  socket.close();
}