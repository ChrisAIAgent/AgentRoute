// Usage: node tests/acceptance_gate5.mjs BASE DEBUG_PORT DEMO_DIR LOAD_DIR OUT
// Use a clean local server and an isolated headless Chrome instance.
import assert from 'node:assert/strict';
import {mkdir, readFile, readdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {profileGate5} from './gate5_performance.mjs';

const [base, debugPort, demo, load, out, mode, count = '3'] = process.argv.slice(2);
assert(new URL(base).hostname === '127.0.0.1');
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
    listeners.set(method, params => {
      listeners.delete(method);
      resolve(params);
    });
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
async function snapshot(name) {
  const shot = await cdp('Page.captureScreenshot', {format:'png'});
  await writeFile(resolve(out, name + '.png'), Buffer.from(shot.data, 'base64'));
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
  const project = await wait(async () => (await readApi('/projects')).items.find(p=>
    p.name === name && p.visit_count === visits && p.driver_count === drivers), 'imported counts');
  await browser("document.querySelectorAll('nav button')[3].click()");
  await wait(() => browser("document.querySelectorAll('.gantt-row').length===" + drivers), 'draft timeline');
  return project;
}
async function solve(project) {
  await press('Reoptimize');
  await wait(() => browser("!!document.querySelector('form[role=dialog] button.primary:enabled')"), 'optimize');
  const start = performance.now();
  await browser("document.querySelector('form[role=dialog] button.primary').click()");
  const plan = await wait(async () => {
    const info = await readApi(`/projects/${project.id}`);
    if (info.current_solution !== project.current_solution) return readApi(`/solutions/${info.current_solution}`);
  }, 'solved plan', 90000);
  const elapsedMs = Math.round(performance.now() - start);
  assert.equal(plan.status,'solved');
  await wait(() => browser("!!document.querySelector('.reoptimize:enabled')"), 'solved Timeline');
  return {plan, elapsedMs};
}

async function demoWorkflow() {
  const run = Date.now();
  const demoProject = await create('Portable Demo ' + run, demo, 12, 3);
  const small = await solve(demoProject);
  assert.equal(small.plan.unserved.length, 0);
  await browser("document.querySelector('.map-tools button').click()");
  const point = await browser(`(()=>{
    const points=[...document.querySelectorAll('.map-stop')].map(e=>{
      const r=e.getBoundingClientRect();
      return {id:+e.closest('[data-visit-id]').dataset.visitId,x:r.x+r.width/2,y:r.y+r.height/2};
    });
    const map=document.querySelector('.map-canvas').getBoundingClientRect();
    return points.find(p=>p.x>map.left+100&&p.x<map.right-520&&p.y>map.top+65&&p.y<map.bottom-40
      &&points.every(other=>p===other||Math.abs(p.x-other.x)>36||Math.abs(p.y-other.y)>36)
      &&[-28,28].every(dx=>[-28,28].every(dy=>document.elementFromPoint(p.x+dx,p.y+dy)?.closest('.map-canvas'))));
  })()`);
  assert(point, 'isolated demo marker');
  for (const [dx,dy] of [[-28,-28],[28,-28],[28,28],[-28,28],[-28,-28]]) {
    for (const type of ['mousePressed','mouseReleased']) {
      await cdp('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,x:point.x+dx,y:point.y+dy});
    }
  }
  assert.deepEqual(await browser("[...document.querySelectorAll('.map-selected')].map(e=>+e.dataset.visitId)"),[point.id]);
  const target = small.plan.drivers.find(d=>!d.steps.some(s=>s.visit_id===point.id));
  await browser("document.querySelector('.assign-driver-trigger').click()");
  const option = `.assign-driver-option[data-driver-id="${target.id}"]`;
  await wait(() => browser(`!!document.querySelector(${JSON.stringify(option)})`), 'driver picker option');
  await browser(`document.querySelector(${JSON.stringify(option)}).click()`);
  await press('Assign');
  const edited = await wait(async()=>{
    const p=await readApi(`/projects/${demoProject.id}`);
    return p.current_solution!==small.plan.id && readApi(`/solutions/${p.current_solution}`);
  },'persisted lasso adjustment');
  assert(edited.drivers.find(d=>d.id===target.id).steps.some(s=>s.visit_id===point.id));
  await wait(()=>browser("!!document.querySelector('.reoptimize:enabled')"), 'edited timeline');
  await snapshot('timeline');
  await press('Download');
  for (const kind of ['solution','summary']) {
    const selector = `a[download][href$="/export/${kind}"]`;
    await wait(() => browser(`!!document.querySelector('${selector}')`), kind);
    await browser(`document.querySelector('${selector}').click()`);
    const path = await wait(async () => (await readdir(out)).find(name=>name.includes(kind)&&name.endsWith('.csv')), kind);
    const lines = (await readFile(resolve(out,path),'utf8')).split('\r\n').filter(Boolean);
    assert.equal(lines.length-1, kind==='solution'?18:3);
    assert.equal(lines[0].split(',').length, kind==='solution'?31:4);
  }
  return {elapsedMs:small.elapsedMs,solutionRows:18,summaryRows:3};
}

try {
  await cdp('Page.enable');
  await cdp('Network.enable');
  await cdp('Network.setBlockedURLs', {urls:['https://*']});
  await cdp('Page.bringToFront');
  await cdp('Emulation.setDeviceMetricsOverride', {width:1400,height:980,deviceScaleFactor:1,mobile:false});
  await cdp('Page.setDownloadBehavior', {behavior:'allow', downloadPath:resolve(out)});
  const demoResult = mode ? undefined : await demoWorkflow();
  const runs = mode ? Number(count) : 1;
  assert(Number.isInteger(runs) && runs > 0);
  const result = {demo:demoResult, stress:[]};
  for (let run = 1; run <= runs; run++) {
    const project = await create('Performance 300 ' + Date.now(), load, 300, 10);
    const profile = await profileGate5({browser, cdp, once, wait, press, sleep, readApi, project, out, run});
    result.stress.push(profile);
    await writeFile(resolve(out,'result.json'), JSON.stringify(result,null,2));
    const {longFrames, topTasks, ...summary} = profile;
    console.log(JSON.stringify(summary));
    if (mode !== '--observe') assert(profile.passed, 'ADR-020 performance budget');
  }
  await snapshot('300-stops');
} catch (failure) {
  await snapshot('failure').catch(()=>{});
  throw failure;
} finally {
  socket.close();
}
