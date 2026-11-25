import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const budget = {p95:50, max:150, blocked:200, paint:800, solve:90_000};

export function observeBrowser(projectId) {
  const state = {frames:[], statusFrames:[], markers:{}};
  window.gate5 = state;
  const mark = (key, at = performance.now()) => {
    state.markers[key] = at;
    performance.mark('gate5:' + key, {startTime:at});
  };
  state.mark = mark;
  const tick = time => {
    state.frames.push(time);
    if (document.querySelector('[role=status]')?.textContent.includes('渲染中')) {
      state.statusFrames.push(time);
    }
    state.raf = requestAnimationFrame(tick);
  };
  state.raf = requestAnimationFrame(tick);

  const originalFetch = window.fetch;
  window.fetch = async (...args) => {
    const response = await originalFetch(...args);
    const path = new URL(response.url).pathname;
    if (!path.startsWith('/api/jobs/') && !path.startsWith('/api/solutions/')) return response;
    const read = response.json.bind(response);
    response.json = async () => {
      const body = await read();
      if (body.project_id === projectId && body.state === 'succeeded' && !state.solutionId) {
        state.solutionId = body.result.solution_id;
        mark('solveFinished', Date.parse(body.updated_at) - performance.timeOrigin);
        mark('jobSeen');
      }
      if (path === '/api/solutions/' + state.solutionId && !state.markers.returned) {
        const resource = performance.getEntriesByName(response.url,'resource').at(-1);
        mark('returned', resource?.responseEnd || performance.now());
        mark('decoded');
        function detect() {
          const assigned = document.querySelectorAll('.map-stop:not(.unassigned-marker)').length;
          if (assigned !== 300 || !document.querySelector('.gantt-block[data-step-id]')) return;
          observer.disconnect();
          requestAnimationFrame(() => requestAnimationFrame(() => mark('painted')));
        }
        const observer = new MutationObserver(detect);
        observer.observe(document.querySelector('main') ?? document.body, {childList:true, subtree:true});
        detect();
      }
      return body;
    };
    return response;
  };
  state.stop = () => {
    window.fetch = originalFetch;
    cancelAnimationFrame(state.raf);
  };
}

async function collectTrace(cdp, once, out, run) {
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
  await writeFile(resolve(out,name), raw);
  return {name, events:JSON.parse(raw).traceEvents};
}

export function frameStats(values) {
  const sorted = values.toSorted((a,b) => a-b);
  const quantile = q => sorted[Math.max(0,Math.ceil(q*sorted.length)-1)] ?? null;
  return {
    frames:sorted.length, p50:quantile(.5), p95:quantile(.95), max:sorted.at(-1) ?? null,
    over100:sorted.filter(v=>v>100).length, over200:sorted.filter(v=>v>200).length,
    over400:sorted.filter(v=>v>400).length, blocked:sorted.filter(v=>v>=budget.blocked).length,
  };
}

export function phaseFor(start, end, marks) {
  const overlap = (from,to) => Math.max(0,Math.min(to,end)-Math.max(from,start));
  return [
    ['solve',overlap(marks.started,marks.returned)],
    ['firstPaint',overlap(marks.returned,marks.painted)],
    ['afterPaint',overlap(marks.painted,marks.ended)],
  ].sort((a,b)=>b[1]-a[1])[0][0];
}

function category(name) {
  if (/^(Layout|UpdateLayoutTree|RecalculateStyles|ScheduleStyleRecalculation|HitTest|Layerize|UpdateLayerTree)$/.test(name)) return 'Rendering';
  if (/^(PrePaint|Paint|PaintImage|RasterTask|CompositeLayers)$/.test(name)) return 'Painting';
  if (/^(FunctionCall|EvaluateScript|RunMicrotasks|EventDispatch|v8\.compile|V8\.GC|V8\.Execute|TimerFire|FireAnimationFrame|XHR|V8\.MinorGC|V8\.MajorGC)/.test(name)) return 'Scripting';
  return null;
}

function breakdown(events, task) {
  const bounds = [];
  for (const event of events) {
    const kind = category(event.name);
    if (!kind || !event.dur || event.ts >= task.ts + task.dur || event.ts + event.dur <= task.ts) continue;
    bounds.push([Math.max(event.ts,task.ts),true,event,kind]);
    bounds.push([Math.min(event.ts+event.dur,task.ts+task.dur),false,event,kind]);
  }
  bounds.sort((a,b)=>a[0]-b[0]);
  const active = new Map();
  const totals = {Scripting:0,Rendering:0,Painting:0};
  let last = task.ts;
  for (const [time,begin,event,kind] of bounds) {
    const innermost = [...active.values()].sort((a,b)=>a.event.dur-b.event.dur)[0];
    if (innermost) totals[innermost.kind] += (time-last)/1000;
    if (begin) active.set(event,{event,kind});
    else active.delete(event);
    last = time;
  }
  return totals;
}

function scriptSamples(events) {
  const profiles = new Map();
  const samples = [];
  for (const event of events) {
    const data = event.args?.data;
    if (event.name === 'Profile') {
      profiles.set(event.id ?? event.id2?.local, {time:data.startTime,nodes:new Map()});
      continue;
    }
    if (event.name !== 'ProfileChunk') continue;
    const profile = profiles.get(event.id ?? event.id2?.local);
    if (!profile || !data.cpuProfile) continue;
    for (const node of data.cpuProfile.nodes ?? []) profile.nodes.set(node.id,node);
    (data.cpuProfile.samples ?? []).forEach((id,index)=>{
      profile.time += data.timeDeltas[index];
      samples.push({profile,id,ts:profile.time});
    });
  }
  return samples;
}

function stackForTask(events, samples, task) {
  const childEvents = events.filter(event=>event.ts>=task.ts && event.ts<task.ts+task.dur);
  const entry = childEvents.find(event=>event.name==='ThreadControllerImpl::RunTask' && event.args?.src_func);
  const longestRendering = childEvents.filter(event=>category(event.name)==='Rendering' && event.dur)
    .toSorted((a,b)=>b.dur-a.dur)[0];
  const native = {
    entry:entry?.args.src_func ?? null,
    rendering:longestRendering ? {name:longestRendering.name,duration:longestRendering.dur/1000} : null,
  };
  const hot = new Map();
  for (const sample of samples) {
    if (sample.ts < task.ts || sample.ts >= task.ts+task.dur) continue;
    const stack = [];
    let node = sample.profile.nodes.get(sample.id);
    while (node) {
      const frame = node.callFrame;
      if (frame?.url && frame.functionName) {
        stack.push(frame.functionName + ':' + (frame.lineNumber+1) + ':' + (frame.columnNumber+1));
      }
      node = sample.profile.nodes.get(node.parent);
    }
    if (stack.length) hot.set(stack.join(' ← '),(hot.get(stack.join(' ← ')) ?? 0)+1);
  }
  const hottest = [...hot].sort((a,b)=>b[1]-a[1])[0];
  if (hottest) return {native,sampleCount:hottest[1],stack:hottest[0].split(' ← ').slice(0,8)};
  const call = childEvents.find(e=>e.name==='FunctionCall' && e.args?.data?.functionName);
  return {native,sampleCount:0,stack:call ? [call.args.data.functionName] : []};
}

export function summarize(state, trace) {
  const marks = state.markers;
  const anchor = trace.events.find(e=>e.name==='gate5:started' && e.cat.includes('blink.user_timing'));
  assert(anchor,'Chrome user timing mark');
  const thread = trace.events.filter(e=>e.pid===anchor.pid && e.tid===anchor.tid);
  const delay = ts => (ts-anchor.ts)/1000 + marks.started;
  const allTasks = thread.filter(e=>e.name==='RunTask' && e.ph==='X' && delay(e.ts)>=marks.started && delay(e.ts)<marks.ended);
  const samples = scriptSamples(thread);
  const topTasks = allTasks.toSorted((a,b)=>b.dur-a.dur).slice(0,3).map(task=>{
    const time = delay(task.ts);
    const costs = breakdown(thread,task);
    const fact = Object.entries(costs).sort((a,b)=>b[1]-a[1])[0];
    return {duration:task.dur/1000, phase:phaseFor(time,time+task.dur/1000,marks),
      fromSolveFinish:time-marks.solveFinished, fromReturn:time-marks.returned,
      cause:fact[1] ? fact[0] : 'Unattributed', costs, ...stackForTask(thread,samples,task)};
  });
  const frameDurations = {solve:[],firstPaint:[],afterPaint:[]};
  const longFrames = [];
  for (let i=1;i<state.frames.length;i++) {
    const start = state.frames[i-1], end = state.frames[i];
    if (start<marks.started || end>marks.ended) continue;
    const phase = phaseFor(start,end,marks);
    frameDurations[phase].push(end-start);
    if (end-start>100) longFrames.push({phase,duration:end-start,fromSolveFinish:start-marks.solveFinished,untilSolveFinish:end-marks.solveFinished});
  }
  const phases = Object.fromEntries(Object.entries(frameDurations).map(([name,frames])=>[name,frameStats(frames)]));
  const interaction = frameStats([...frameDurations.solve,...frameDurations.afterPaint]);
  const solveMs = marks.solveFinished-marks.started;
  const firstPaintMs = marks.painted-marks.returned;
  const paintMaxTask = Math.max(0,...allTasks.filter(task=>{
    const t=delay(task.ts);
    return phaseFor(t,t+task.dur/1000,marks)==='firstPaint';
  }).map(task=>task.dur/1000));
  const statusPainted = state.statusFrames.some(frame=>frame>=marks.returned && frame<marks.painted);
  const interactionPassed = [phases.solve,phases.afterPaint].every(stats=>
    stats.frames>0 && stats.p95<=budget.p95 && stats.max<=budget.max && stats.blocked===0);
  return {trace:trace.name, solveMs, returnAfterSolveMs:marks.returned-marks.solveFinished,
    firstPaintMs, paintMaxTask, statusPainted, phases, interaction, topTasks, longFrames,
    frames:frameStats(Object.values(frameDurations).flat()),
    passed:interactionPassed && firstPaintMs<=budget.paint && paintMaxTask<=budget.paint && statusPainted && solveMs<=budget.solve};
}

export async function exerciseMap({browser,cdp,sleep,wait}) {
  const drawing = "document.querySelector('.map-tools button')";
  const point = await browser(`(()=>{
    const r=document.querySelector('.map-canvas').getBoundingClientRect();
    return {x:Math.round(r.left+r.width*.36),y:Math.round(r.top+r.height*.45)};
  })()`);
  const mouse = (type,x,y,pressed=false,other={})=>cdp('Input.dispatchMouseEvent',{
    type,x,y,buttons:pressed?1:0,button:type==='mouseMoved'||type==='mouseWheel'?'none':'left',clickCount:1,...other,
  });
  await mouse('mousePressed',point.x,point.y,true);
  for (let i=1;i<=8;i++) {
    await mouse('mouseMoved',point.x+4*i,point.y+2*i,true);
    await sleep(18);
  }
  await sleep(120);
  await mouse('mouseReleased',point.x+32,point.y+16);
  await sleep(240);
  await browser("document.querySelector('.leaflet-control-zoom-in').click()");
  await sleep(650);
  await browser(`${drawing}.click()`);
  // The drawing workspace expands the map before Leaflet recalculates its
  // screen coordinates. Sample a pin only after its screen position settles.
  let prior='';
  await wait(async()=>{
    const position=await browser("(()=>{const e=document.querySelector('.map-stop');if(!e)return '';const r=e.getBoundingClientRect();return [r.x,r.y,document.querySelector('.map-canvas').clientHeight].join(',')})()");
    const stable=position && position===prior;
    prior=position;
    if(!stable)await sleep(120);
    return stable;
  },'drawing workspace settled');
  const shape = await browser(`(()=>{
    const map=document.querySelector('.map-canvas').getBoundingClientRect();
    const markers=[...document.querySelectorAll('.map-stop')].map(e=>{
      const r=e.getBoundingClientRect();
      return {x:Math.round(r.x+r.width/2),y:Math.round(e.closest('.dispatch-marker').getBoundingClientRect().bottom)};
    });
    return markers.find(p=>p.x>map.left+80 && p.x<map.right-42 && p.y>map.top+95 && p.y<map.bottom-42
      && [-32,32].every(dx=>[-32,32].every(dy=>{
        const hit=document.elementFromPoint(p.x+dx,p.y+dy);
        return hit?.closest('.map-canvas') && !hit.closest('.leaflet-control');
      })));
  })()`);
  assert(shape,'visible stop for lasso after pan and zoom');
  for (const [dx,dy] of [[-32,-32],[32,-32],[32,32],[-32,32],[-32,-32]]) {
    await mouse('mousePressed',shape.x+dx,shape.y+dy,true);
    await mouse('mouseReleased',shape.x+dx,shape.y+dy);
    await sleep(30);
  }
  const selected = await wait(()=>browser("document.querySelectorAll('.map-selected').length"),'lasso selected stops');
  await browser(`${drawing}.click()`);
  return selected;
}

export async function profileGate5({browser,cdp,once,wait,press,sleep,readApi,project,out,run}) {
  await wait(()=>browser("document.querySelectorAll('.map-stop.unassigned-marker').length===300"),'300 draft markers',45000);
  await press('Reoptimize');
  await wait(()=>browser("!!document.querySelector('form[role=dialog] button.primary:enabled')"),'solver dialog');
  await sleep(250);
  const lightTrace = process.env.GATE5_TRACE_MODE === 'light';
  const categories = ['devtools.timeline','blink.user_timing','toplevel'];
  if (!lightTrace) categories.push('disabled-by-default-devtools.timeline','v8','disabled-by-default-v8.cpu_profiler');
  await cdp('Tracing.start',{transferMode:'ReturnAsStream',categories:categories.join(',')});
  let trace;
  try {
    await browser(`(${observeBrowser.toString()})(${project.id})`);
    await browser("window.gate5.mark('started');document.querySelector('form[role=dialog] button.primary').click()");
    await wait(()=>browser(`!!localStorage.getItem('solve-${project.id}')`),'active solve');
    const drawButton = "document.querySelector('.map-tools button')";
    await browser(`${drawButton}.click()`);
    assert.equal(await browser(`${drawButton}.getAttribute('aria-pressed')`),'true');
    await browser(`${drawButton}.click()`);
    await wait(()=>browser("window.gate5.markers.painted && !!document.querySelector('.reoptimize:enabled')"),
      'painted solution',110_000);
    await sleep(250);
    const lassoSelected = await exerciseMap({browser,cdp,sleep,wait});
    await sleep(320);
    const state = await browser("window.gate5.mark('ended');window.gate5.stop();window.gate5");
    trace = await collectTrace(cdp,once,out,run);
    await writeFile(resolve(out,'run-'+run+'.frames.json'),JSON.stringify(state,null,2));
    const plan = await readApi('/solutions/'+state.solutionId);
    assert.equal(plan.status,'solved');
    assert.equal(plan.drivers.length,10);
    assert.equal(plan.unserved.length,0);
    assert.equal(plan.drivers.flatMap(driver=>driver.steps).filter(step=>step.visit_id!=null).length,300);
    return {run, traceMode:lightTrace?'light':'full', lassoSelected, ...summarize(state,trace)};
  } finally {
    if (!trace) await collectTrace(cdp,once,out,run).catch(()=>{});
  }
}
