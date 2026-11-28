import TacModelSettings from './TacModelSettings';
import {FormEvent, KeyboardEvent, PointerEvent, useEffect, useLayoutEffect, useRef, useState} from 'react';
import {Bot, Check, ChevronDown, CircleHelp, Hand, LoaderCircle, MapPin, MoveUpRight, Send, X} from 'lucide-react';
import tacAvatar from '../assets/tac-companion.png';
import {api, ApiError} from '../api';
import {resolveTacDriver} from '../lib/tac';
import type {PlannedDriver, Project} from '../types';
import type {TacAnalysis, TacChoiceReason, TacRouteChoice, TacEvent, TacMessage, TacSnapshot, TacStatus} from '../types/tac';

interface Props {
  project: Project;
  solutionId: number;
  drivers: PlannedDriver[];
  preferredDriverId: number | null;
  assignmentSequence: number;
  onLocateStop?: (visitId: number) => void;
  onLocateRoute?: (driverId: number) => void;
  onPreview?: (driverId: number, order: number[]) => void;
  onClearPreview?: () => void;
  onApplied?: () => void;
}

type PanelSize = {width: number; height: number};

const PANEL_SIZE_KEY = 'chrisdispatch.tac.panelSize';

function savedPanelSize(): PanelSize | null {
  try {
    const size = JSON.parse(localStorage.getItem(PANEL_SIZE_KEY) ?? 'null');
    if (size && Number.isFinite(size.width) && Number.isFinite(size.height) && size.width > 0 && size.height > 0) {
      return {width: size.width, height: size.height};
    }
  } catch {
    // Storage can be unavailable. The panel still resizes for this session.
  }
  return null;
}

function fitPanelSize(size: PanelSize, bounds: PanelSize): PanelSize {
  return {
    width: Math.min(bounds.width, Math.max(280, size.width)),
    height: Math.min(bounds.height, Math.max(250, size.height)),
  };
}

const PHASE_TEXT: Record<string, string> = {
  accepted: '已接单',
  reading_context: '正在读取当前路线',
  evaluating: '正在比较候选站序',
  model_review: '正在核对规则与候选',
  writing: '正在写回并核对',
  completed: '路线分析完成',
  needs_input: '需要选择司机或确认规则',
  failed: '任务失败',
  interrupted: '任务已中断',
  taken_over: '已停止分析',
  paused: '已暂停',
};

const TASK_STAGES = ['accepted', 'reading_context', 'evaluating', 'model_review', 'writing'];

function TaskProgress({phase, label}: {phase: string; label: string}) {
  const step = TASK_STAGES.indexOf(phase);
  return <div className="tac-task-progress" role="status">
    <strong>{label || '正在处理任务'}</strong>
    <progress aria-label="任务阶段" aria-valuetext={label} max={TASK_STAGES.length + 1} value={step < 0 ? undefined : step + 1}/>
  </div>;
}

function phaseFromSnapshot(snapshot: TacSnapshot | null): string {
  if (!snapshot) return 'idle';
  if (snapshot.run.state === 'failed') return snapshot.run.error?.detail?.stale ? 'interrupted' : 'failed';
  if (snapshot.run.state === 'taken_over') return 'taken_over';
  return snapshot.run.phase;
}

function minuteLabel(minute: number) {
  const time = minute % 1440;
  const display = `${String(Math.floor(time / 60)).padStart(2, '0')}:${String(time % 60).padStart(2, '0')}`;
  return minute >= 1440 ? `${display} +${Math.floor(minute / 1440)}天` : display;
}

const CHOICE_REASONS: Record<TacChoiceReason, string> = {
  avoid_wait: '少等开门',
  less_distance: '少开里程',
  fewer_crossings: '少过桥',
  keep_order: '保持站序',
};

function ResultCard({analysis, choice, applied, applying, blockedReason, explanation, onChoose, onPreview, onLocateStop, onLocateRoute}: {
  analysis: TacAnalysis; choice?: TacRouteChoice | null; applied?: string; applying: boolean; blockedReason: string;
  explanation?: string;
  onChoose: (candidateId: string | null, reason: TacChoiceReason | null) => void; onPreview?: Props['onPreview'];
  onLocateStop?: Props['onLocateStop']; onLocateRoute?: Props['onLocateRoute'];
}) {
  const [selectedReason, setSelectedReason] = useState<TacChoiceReason | null>(null);
  const road = analysis.measurement.source === 'osrm' && !analysis.measurement.degraded && !analysis.measurement.fallback_cells;
  const baseline = analysis.baseline;
  const preference = analysis.preference;
  const preferredId = preference?.candidate_id;
  const recommendationId = choice?.candidate_id ?? applied ?? preferredId ?? analysis.best_candidate_id;
  const candidate = analysis.candidates.find(item => item.candidate_id === recommendationId) ?? baseline;
  const timing = candidate.timing;
  const originalTiming = baseline.timing;
  const increasedWait = timing?.waiting_stops.map(stop => ({
    ...stop,
    original: originalTiming?.waiting_stops.find(item => item.visit_id === stop.visit_id)?.wait_min ?? 0,
  })).filter(stop => stop.wait_min > stop.original);
  const unchanged = candidate.order.join(',') === baseline.order.join(',');
  const extraTime = candidate.duration_min - baseline.duration_min;
  const savedKm = baseline.distance_km - candidate.distance_km;
  const ruleBlocked = analysis.pipeline_version ? (!unchanged && !analysis.auto_apply_allowed)
    : !candidate.capacity_ok || candidate.group_violations.length > 0
    || candidate.bank_transitions > 2 || candidate.late_min > baseline.late_min
    || candidate.overtime_min > baseline.overtime_min;
  const reason = blockedReason || (analysis.rules.locked ? '目标司机已锁定。' : '')
    || (!road ? '路网降级，请恢复 OSRM 后重新分析。' : '')
    || (ruleBlocked ? '候选未通过容量、整组、跨河或时效校验。' : '');
  const changes = candidate.operational && baseline.operational ? [
    (baseline.operational.street_gaps + baseline.operational.local_gaps > candidate.operational.street_gaps + candidate.operational.local_gaps) && '同街或相邻停点更集中',
    ((baseline.reversals ?? 0) + baseline.operational.street_reversals > (candidate.reversals ?? 0) + candidate.operational.street_reversals) && '减少中途折返',
    baseline.operational.tight_window_risk > candidate.operational.tight_window_risk && '部分紧窗停点获得更多余量',
    Boolean(originalTiming && timing && originalTiming.wait_min > timing.wait_min) && '减少等开门时间',
  ].filter(Boolean) : [];
  return <section className="tac-result" aria-label="路线分析结果">
    <header>
      <div><strong>{analysis.driver_name}</strong><span>{baseline.order.length} 站 · {road ? 'OSRM 路网' : '路网降级／估算'}</span></div>
      <button type="button" onClick={() => onLocateRoute?.(analysis.driver_id)}><MapPin size={13}/> 查看当前路线</button>
    </header>
    {blockedReason && !choice && !applied && <p className="tac-result-note">{blockedReason}</p>}
    {choice ? <p className="tac-recommendation" role="status">
      {choice.kind === 'keep' ? '已记录：保留原路线' : '已记录本次采纳'}
      {choice.reason && ` · ${CHOICE_REASONS[choice.reason]}`}
    </p> : !applied && <div className="tac-choice-controls">
      <div className="tac-option-actions" role="group" aria-label="选择原因，可选">
        {(Object.keys(CHOICE_REASONS) as TacChoiceReason[]).map(reason =>
          <button type="button" key={reason} aria-pressed={selectedReason === reason} disabled={applying || Boolean(blockedReason)}
            onClick={() => setSelectedReason(selectedReason === reason ? null : reason)}>{CHOICE_REASONS[reason]}</button>)}
      </div>
      <button className="tac-keep" type="button" disabled={applying || Boolean(blockedReason)}
        title={blockedReason || '保存选择，保持当前站序'}
        onClick={() => onChoose(null, selectedReason)}>保留原路线</button>
    </div>}
      <div className="tac-result tac-option">
        <strong>{unchanged ? '原路线' : '推荐站序'}</strong>
        {explanation && <p className="tac-result-note" aria-label="路线说明">{explanation}</p>}
        {changes.length > 0 && <p className="tac-result-note">{changes.join(' · ')}</p>}
        {Boolean(candidate.late_stops?.length) && <div className="tac-segments">
          <span>预计迟到的停点</span>
          {candidate.late_stops?.map(stop => <button type="button" key={stop.visit_id} onClick={() => onLocateStop?.(stop.visit_id)}>
            <span>{stop.name}{stop.unavoidable_at_departure && ' · 从仓直达也无法准时'}</span><small>晚 {stop.late_min} 分钟</small>
          </button>)}
        </div>}
        {preference && preferredId === recommendationId && <p className="tac-preference">根据历史选择优先推荐 · 参考 {preference.plan_date} 的相似路线
          {preference.reason && ` · ${CHOICE_REASONS[preference.reason]}`}
        </p>}
        {savedKm >= .005 && extraTime > 0 && <p className="tac-error">
          里程减少 {savedKm.toFixed(2)} km，全程增加 {extraTime} 分钟
          {originalTiming && timing && timing.wait_min > originalTiming.wait_min
            ? `（等待增加 ${timing.wait_min - originalTiming.wait_min} 分钟）` : ''}。
        </p>}
        <div className="tac-result-metrics">
          <div><span>全程用时</span><strong>{baseline.duration_min} → {candidate.duration_min} 分钟</strong></div>
          <div><span>全程里程</span><strong>{baseline.distance_km.toFixed(2)} → {candidate.distance_km.toFixed(2)} km</strong></div>
          <div><span>迟到</span><strong>{baseline.late_min} → {candidate.late_min} 分钟</strong></div>
          <div><span>河岸切换／方向折返</span><strong>{baseline.bank_transitions} → {candidate.bank_transitions} 次／{baseline.reversals ?? '—'} → {candidate.reversals ?? '—'} 次</strong></div>
        </div>
        {candidate.risk && baseline.risk && <>
          <div className="tac-result-metrics" aria-label="关窗风险回算">
            <div><span>最低关窗余量</span><strong>{baseline.risk.minimum_close_slack ?? '—'} → {candidate.risk.minimum_close_slack ?? '—'} 分钟</strong></div>
            <div><span>新增红线站</span><strong>{candidate.risk.new_red_count ?? candidate.risk.new_red.length} 站</strong></div>
            <div><span>可避免迟到</span><strong>{baseline.risk.avoidable_late_min} → {candidate.risk.avoidable_late_min} 分钟</strong></div>
            {candidate.risk.unavoidable_late_min != null &&
              <div><span>不可避免迟到</span><strong>{candidate.risk.unavoidable_late_min} 分钟</strong></div>}
          </div>
          {candidate.risk.unavoidable.length > 0 && <div className="tac-segments">
            <span>从仓直达也无法避免的迟到</span>
            {candidate.risk.unavoidable.map(stop => <button type="button" key={stop.visit_id} onClick={() => onLocateStop?.(stop.visit_id)}>
              <span>{stop.name}</span><small>{stop.minutes} 分钟</small>
            </button>)}
          </div>}
        </>}
        {timing && originalTiming ? <>
          <div className="tac-result-metrics" aria-label="用时明细">
            {([
              ['行驶（含回仓）', 'drive_min'], ['等开门', 'wait_min'],
              ['服务', 'service_min'], ['休息造成的延时', 'break_min'],
            ] as const).map(([label, field]) => <div key={field}>
              <span>{label}</span><strong>{originalTiming[field]} → {timing[field]} 分钟</strong>
            </div>)}
          </div>
          {Boolean(increasedWait?.length) && <div className="tac-segments">
            <span>等待增加的停点</span>
            {increasedWait?.map(stop => <button type="button" key={stop.visit_id} onClick={() => onLocateStop?.(stop.visit_id)}>
              <span>{stop.name}{stop.arrival_min != null && stop.opening_min != null && <><br/>{minuteLabel(stop.arrival_min)} 到达 · {minuteLabel(stop.opening_min)} 开门</>}</span><small>{stop.original} → {stop.wait_min} 分钟</small>
            </button>)}
          </div>}
        </> : <p className="tac-result-note">重新分析可查看行驶、等待、服务和休息用时。</p>}
        {unchanged ? <p className="tac-recommendation">
          建议保留原路线{analysis.decision_reason === 'keep_current' && (baseline.late_min > 0
            ? '。当前有预计迟到，暂未找到符合约束的替代站序。'
            : '。候选路线的改善未达到调整条件。')}
        </p> : <div className="tac-option-actions">
          <button type="button" onClick={() => onPreview?.(analysis.driver_id, candidate.order)}>预览站序</button>
          <button type="button" className="primary" disabled={Boolean(reason || applied || choice) || applying} onClick={() => onChoose(candidate.candidate_id, selectedReason)}>
            {applied === recommendationId ? '已采纳' : applying ? '正在写回…' : '采纳此方案'}
          </button>
        </div>}
        {!unchanged && !applied && !choice && reason && !blockedReason && <p className="tac-result-note">{reason}</p>}
      </div>
    {!road && <p className="tac-result-note">路网降级，恢复 OSRM 后可重新分析并采纳。</p>}
    {analysis.findings.length > 0 && <ul className="tac-findings">{analysis.findings.map((item, index) => <li key={index}>{item.code}</li>)}</ul>}
    {analysis.detour_segments.length > 0 && <div className="tac-segments">
      <span>当前路线较长站段</span>
      {analysis.detour_segments.slice(0, 3).map((segment, index) => <button key={index} type="button" onClick={() => onLocateStop?.(segment.to_visit_id)}>
        <span>{segment.from_name} → {segment.to_name}</span><small>{segment.distance_km.toFixed(2)} km</small>
      </button>)}
    </div>}
    <footer>已评估 {analysis.rules.evaluated_orders ?? analysis.candidates.length} 组站序</footer>
  </section>;
}

export default function TacAssistant({project, solutionId, drivers, preferredDriverId, assignmentSequence, onLocateStop, onLocateRoute, onPreview, onClearPreview, onApplied}: Props) {
  const [open, setOpen] = useState(false);
  const [driverId, setDriverId] = useState<number | null>(null);
  const [input, setInput] = useState('');
  const [phase, setPhase] = useState('idle');
  const [configOpen,setConfigOpen] = useState(false);
  const [configError,setConfigError] = useState('');
  const [status, setStatus] = useState<TacStatus | null>(null);
  const [snapshot, setSnapshot] = useState<TacSnapshot | null>(null);
  const [pendingText, setPendingText] = useState('');
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const [bounds, setBounds] = useState<{size: PanelSize; zoom: number} | null>(null);
  const [panelSize, setPanelSize] = useState(savedPanelSize);
  const resize = useRef<{pointerId: number; originX: number; originY: number; start: PanelSize; latest: PanelSize | null} | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const lastAssignment = useRef(assignmentSequence);
  const lastSeq = useRef(0);
  const source = useRef<EventSource | null>(null);
  const runKey = `chrisdispatch.tacRun.${project.id}`;
  const running = ['queued', 'running'].includes(snapshot?.run.state ?? '') || ['accepted', 'reading_context', 'evaluating', 'model_review', 'writing'].includes(phase);
  const driver = drivers.find(item => item.id === driverId);
  const stopCount = driver?.number_of_stops ?? driver?.steps.filter(step => step.visit_id != null).length ?? 0;
  const phaseText = phase === 'evaluating' && driver ? `正在比较 ${driver.name} 的候选站序` : PHASE_TEXT[phase] ?? '';

  useEffect(() => {
    if (running) return;
    const assigned = lastAssignment.current !== assignmentSequence;
    lastAssignment.current = assignmentSequence;
    setDriverId(current => resolveTacDriver(drivers, assigned ? preferredDriverId : null, current));
  }, [preferredDriverId, assignmentSequence, drivers, running]);

  useEffect(() => {
    let active = true;
    api<TacStatus>(`/projects/${project.id}/tac/status`).then(value => {
      if (active) setStatus(value);
    }).catch(value => {
      if (active) setError(value instanceof Error ? value.message : String(value));
    });
    const saved = localStorage.getItem(runKey);
    if (saved) {
      api<TacSnapshot>(`/projects/${project.id}/tac/runs/${saved}`).then(value => {
        if (!active) return;
        setSnapshot(value);
        setPhase(phaseFromSnapshot(value));
        lastSeq.current = value.events.at(-1)?.seq ?? 0;
      }).catch(() => localStorage.removeItem(runKey));
    }
    return () => {active = false;};
  }, [project.id, runKey]);

  useLayoutEffect(() => {
    const host = root.current?.closest('.map-panel');
    const shell = root.current?.closest('.app-shell');
    if (!host || !shell) return;
    const selection = host.querySelector('.map-selection-panel');
    const split = host.closest('.map-split');
    const measure = () => {
      const element = root.current;
      if (!element) return;
      const zoom = parseFloat(getComputedStyle(shell).zoom) || 1;
      const map = host.getBoundingClientRect();
      const rootLeft = element.getBoundingClientRect().left;
      const bar = selection?.getBoundingClientRect();
      const inset = (bar ? map.bottom - bar.top : 0) + 10;
      const details = split?.querySelector('.stop-details');
      const right = Math.min(map.right, details?.getBoundingClientRect().left ?? map.right, window.innerWidth);
      const top = Math.max(map.top + 6, 0, document.querySelector('.navigation')?.getBoundingClientRect().bottom ?? 0);
      const size = {width: Math.max(1, right - rootLeft - 8), height: Math.max(1, map.bottom - inset - top)};
      setBounds(current => current?.zoom === zoom && current.size.width === size.width && current.size.height === size.height
        ? current : {size, zoom});
      element.style.setProperty('--tac-bottom', `${inset / zoom}px`);
      element.style.setProperty('--tac-scale', String(1 / zoom));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    if (selection) observer.observe(selection);
    const layoutObserver = new MutationObserver(measure);
    layoutObserver.observe(shell, {attributes: true, attributeFilter: ['style']});
    if (split) layoutObserver.observe(split, {attributes: true, attributeFilter: ['class'], childList: true});
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      layoutObserver.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [open]);

  const displayedSize = bounds && fitPanelSize(panelSize ?? {width: 460, height: bounds.size.height}, bounds.size);

  function rememberSize(size: PanelSize) {
    setPanelSize(size);
    try {
      localStorage.setItem(PANEL_SIZE_KEY, JSON.stringify(size));
    } catch {
      // The live size remains usable without storage.
    }
  }

  function beginResize(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || resize.current) return;
    const panel = event.currentTarget.closest('.tac-panel')?.getBoundingClientRect();
    if (!panel) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    resize.current = {pointerId: event.pointerId, originX: event.clientX, originY: event.clientY,
      start: {width: panel.width, height: panel.height}, latest: null};
  }

  function moveResize(event: PointerEvent<HTMLButtonElement>) {
    const active = resize.current;
    if (!bounds || active?.pointerId !== event.pointerId) return;
    active.latest = fitPanelSize({
      width: active.start.width + event.clientX - active.originX,
      height: active.start.height - event.clientY + active.originY,
    }, bounds.size);
    setPanelSize(active.latest);
  }

  function endResize(event: PointerEvent<HTMLButtonElement>) {
    if (resize.current?.pointerId !== event.pointerId) return;
    if (resize.current.latest) rememberSize(resize.current.latest);
    resize.current = null;
  }

  function resizeWithKeys(event: KeyboardEvent<HTMLButtonElement>) {
    const direction = {ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, 16], ArrowDown: [0, -16]}[event.key];
    const panel = event.currentTarget.closest('.tac-panel')?.getBoundingClientRect();
    if (!direction || !panel || !bounds) return;
    event.preventDefault();
    rememberSize(fitPanelSize({width: panel.width + direction[0], height: panel.height + direction[1]}, bounds.size));
  }

  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(() => inputRef.current?.focus({preventScroll: true}));
    const keydown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('keydown', keydown);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('keydown', keydown);
    };
  }, [open]);

  useEffect(() => {
    source.current?.close();
    source.current = null;
    const runId = snapshot?.run.run_id;
    if (!runId || !['queued', 'running'].includes(snapshot.run.state)) return;
    let disposed=false;
    let polling=false;
    let pollAttempts=0;
    let pollTimer:ReturnType<typeof setTimeout>|undefined;
    const stream = new EventSource(`/api/projects/${project.id}/tac/runs/${runId}/events?after=${lastSeq.current}`);
    source.current = stream;
    const fail=(value:unknown)=>{
      if(disposed)return;
      disposed=true;
      stream.close();
      if(pollTimer)clearTimeout(pollTimer);
      setError(value instanceof ApiError?`${value.code}: ${value.message}`:value instanceof Error?value.message:String(value));
      setPhase('failed');
      setPendingText('');
    };
    const poll=()=>{
      if(disposed)return;
      pollAttempts+=1;
      void refresh(runId).then(value=>{
        if(disposed)return;
        if(['completed','failed','taken_over','interrupted'].includes(value.run.state))return;
        if(pollAttempts>=60){fail(new Error('状态查询超时，请刷新页面后重试'));return;}
        pollTimer=setTimeout(poll,1000);
      }).catch(fail);
    };
    stream.onerror=()=>{
      if(disposed||polling)return;
      polling=true;
      stream.close();
      poll();
    };
    stream.onmessage = message => {
      const event = JSON.parse(message.data) as TacEvent;
      if (event.seq <= lastSeq.current) return;
      lastSeq.current = event.seq;
      setPhase(event.phase);
      setSnapshot(current => current ? {...current, events: [...current.events.filter(item => item.seq !== event.seq), event].sort((a, b) => a.seq - b.seq)} : current);
      if (['completed', 'failed', 'taken_over', 'interrupted'].includes(event.phase)) {
        stream.close();
        void refresh(runId).catch(fail);
      }
    };
    return () => {disposed=true;stream.close();if(pollTimer)clearTimeout(pollTimer);};
  }, [project.id, snapshot?.run.run_id, snapshot?.run.state]);

  async function refresh(runId: string) {
    const value = await api<TacSnapshot>(`/projects/${project.id}/tac/runs/${runId}`);
    setSnapshot(value);
    setPhase(phaseFromSnapshot(value));
    lastSeq.current = value.events.at(-1)?.seq ?? 0;
    setPendingText('');
    return value;
  }

  async function send(text = input) {
    const value = text.trim();
    if (!value || running) return;
    onClearPreview?.();
    if (!driver) {
      setPhase('needs_input');
      setError('请先选择目标司机。');
      return;
    }
    if (!status?.configured) {
      setError('调度助手模型尚未配置。请点击助手右上角「配置 LLM」。');
      return;
    }
    setError('');
    setPendingText(value);
    setInput('');
    setPhase('accepted');
    try {
      const response = await api<{run_id: string; run: TacSnapshot}>(`/projects/${project.id}/tac/runs`, 'POST', {
        driver_id: driver.id, instruction: value, solution_id: solutionId,
      }, undefined, {'X-TAC-User': 'local', 'Idempotency-Key': crypto.randomUUID()});
      localStorage.setItem(runKey, response.run_id);
      setSnapshot(response.run);
      setPhase('accepted');
      lastSeq.current = response.run.events.at(-1)?.seq ?? 0;
    } catch (value) {
      setPendingText('');
      setPhase('failed');
      setError(value instanceof ApiError ? `${value.code}: ${value.message}` : value instanceof Error ? value.message : String(value));
    }
  }

  async function choose(candidateId: string | null, reason: TacChoiceReason | null) {
    const runId = snapshot?.run.run_id;
    if (!runId || applying) return;
    setApplying(true);
    setError('');
    try {
      const path = `/projects/${project.id}/tac/runs/${runId}`;
      const headers = {'X-TAC-User': 'local', 'Idempotency-Key': crypto.randomUUID()};
      const payload = {if_match: project.version, reason};
      const updated = candidateId
        ? (await api<{run: TacSnapshot}>(`${path}/apply`, 'POST', {...payload, candidate_id: candidateId}, undefined, headers)).run
        : await api<TacSnapshot>(`${path}/keep`, 'POST', payload, undefined, headers);
      setSnapshot(updated);
      setPhase(phaseFromSnapshot(updated));
      lastSeq.current = updated.events.at(-1)?.seq ?? 0;
      onClearPreview?.();
      if (candidateId) onApplied?.();
    } catch (value) {
      setError(value instanceof ApiError ? `${value.code}: ${value.message}` : value instanceof Error ? value.message : String(value));
    } finally {
      setApplying(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send();
  }

  async function takeover() {
    const runId = snapshot?.run.run_id;
    if (!runId) return;
    try {
      const value = await api<TacSnapshot>(`/projects/${project.id}/tac/runs/${runId}/takeover`, 'POST', undefined, undefined, {'X-TAC-User': 'local'});
      setSnapshot(value);
      setPhase('taken_over');
      lastSeq.current = value.events.at(-1)?.seq ?? 0;
    } catch (value) {
      setError(value instanceof Error ? value.message : String(value));
    }
  }

  function panelKeyDown(event: KeyboardEvent) {
    event.stopPropagation();
  }

  const analysis = snapshot?.analysis ?? null;
  const decision = snapshot?.result?.decision;
  const shownCandidate = snapshot?.choice?.candidate_id ?? snapshot?.result?.applied?.candidate_id ??
    analysis?.preference?.candidate_id ?? analysis?.best_candidate_id;
  const cardExplanation = decision?.explanation && decision.candidate_id === shownCandidate ? decision.reply : undefined;
  const messages: TacMessage[] = (snapshot?.messages ?? []).filter(message =>
    !(cardExplanation && message.role === 'assistant' && message.metadata.run_id === snapshot?.run.run_id
      && message.content === cardExplanation));
  const messagesRef = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);
  const showMessages = Boolean(open && displayedSize && !configOpen);
  useEffect(() => { if (!showMessages) onClearPreview?.(); }, [showMessages, onClearPreview]);
  useLayoutEffect(() => {
    followLatest.current = true;
  }, [showMessages, project.id]);
  useLayoutEffect(() => {
    const area = messagesRef.current;
    if (area && followLatest.current) area.scrollTop = area.scrollHeight;
  }, [showMessages, snapshot?.messages, analysis, pendingText, phaseText, displayedSize?.width, displayedSize?.height]);
  const trigger = <button
    type="button"
    className="tac-trigger" data-working={running}
    aria-label="打开 TAC 调度助手"
    aria-expanded={open}
    aria-controls="tac-panel"
    onClick={() => setOpen(true)}
    onPointerDown={event => event.stopPropagation()}
    onWheel={event => event.stopPropagation()}
  >
    <img src={tacAvatar} alt="TAC 调度助手"/>
    {phase !== 'idle' && <span className={`tac-state tac-state--${phase}`} aria-hidden="true">
      {['evaluating', 'writing', 'reading_context', 'model_review'].includes(phase) ? <LoaderCircle size={12}/> : phase === 'needs_input' || phase === 'failed' ? <CircleHelp size={12}/> : phase === 'completed' ? <Check size={12}/> : <Bot size={12}/>}
    </span>}
  </button>;

  return <div className={`tac-assistant${open ? ' is-open' : ''}`} ref={root}
    onPointerDown={event => event.stopPropagation()}
    onClick={event => event.stopPropagation()}
    onWheel={event => event.stopPropagation()}
    onContextMenu={event => event.stopPropagation()}>
    {!open && running && <TaskProgress phase={phase} label={phaseText}/>}
    {!open && !running && phaseText && <span className="tac-compact-progress" role="status">{phaseText}</span>}
    {!open && trigger}
    {open && displayedSize && bounds && <section
      id="tac-panel"
      className="tac-panel" data-working={running}
      role="dialog"
      aria-modal="false"
      aria-label="TAC 调度助手"
      style={{width: displayedSize.width / bounds.zoom, maxHeight: displayedSize.height / bounds.zoom,
        height: panelSize ? displayedSize.height / bounds.zoom : undefined}}
      onKeyDown={panelKeyDown}
    >
      <header className="tac-panel-header">
        <img src={tacAvatar} alt=""/>
        <div><strong>TAC 调度助手</strong><span>{driver ? `${driver.name} · ${stopCount} 站` : project.name}</span></div>
        <button type="button" className="tac-config-toggle" aria-expanded={configOpen}
          onClick={()=>{setConfigError('');setConfigOpen(!configOpen);}}>
          {configOpen ? '返回对话' : '配置 LLM'}
        </button>
        <button type="button" className="tac-resize" aria-label="调整聊天框大小"
          title="拖动或使用方向键调整聊天框大小" onPointerDown={beginResize} onPointerMove={moveResize}
          onPointerUp={endResize} onPointerCancel={endResize} onLostPointerCapture={endResize}
          onKeyDown={resizeWithKeys}><MoveUpRight size={16}/></button>
        <button type="button" aria-label="收起助手" onClick={() => { onClearPreview?.(); setOpen(false); }}><X size={15}/></button>
      </header>

      {configOpen ? <div className="tac-config-body">
        {configError && <p role="alert">{configError}</p>}
        <TacModelSettings onError={e=>setConfigError(e instanceof Error?e.message:'配置读取失败')} onSaved={()=>{
          setConfigError('');
          void api<TacStatus>(`/projects/${project.id}/tac/status`).then(setStatus).catch(e=>setConfigError(String(e)));
        }}/>
      </div> : <>{running && <TaskProgress phase={phase} label={phaseText}/>}<div className="tac-context">
        <label><span>目标司机</span><span className="tac-driver-select">
          <select value={driverId ?? ''} disabled={running} onChange={event => setDriverId(event.target.value ? Number(event.target.value) : null)}>
            <option value="">选择司机</option>
            {drivers.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select><ChevronDown size={13} aria-hidden="true"/>
        </span></label>
        <span className="tac-stop-count">{driver ? `${stopCount} 站` : '未选择'}</span>
      </div>

      <div className="tac-messages" aria-live="polite" ref={messagesRef} onScroll={event => {
        const area = event.currentTarget;
        followLatest.current = area.scrollHeight - area.clientHeight - area.scrollTop < 8;
      }}>
        {messages.length === 0 && !pendingText && <div className="tac-message tac-message--assistant"><img src={tacAvatar} alt=""/><p>我可以分析当前单车路线，或把更合适的站序写回同一个 Plan。请先查看建议，再采纳你选中的站序。</p></div>}
        {messages.map(message => <div key={message.id} className={`tac-message tac-message--${message.role}`}>
          {message.role === 'assistant' ? <><img src={tacAvatar} alt=""/><p>{message.content}</p></> : <p>{message.content}</p>}
        </div>)}
        {pendingText && <><div className="tac-message tac-message--user"><p>{pendingText}</p></div><div className="tac-message tac-message--assistant" role="status"><img src={tacAvatar} alt=""/><p>{phaseText || '已接单'}</p></div></>}
        {analysis && <ResultCard key={snapshot?.run.run_id} analysis={analysis} explanation={cardExplanation} choice={snapshot?.choice} applied={snapshot?.result?.applied?.candidate_id} applying={applying} blockedReason={analysis.read_only
          ? '冻结方案，仅供验收。' : analysis.solution_id !== solutionId || analysis.project_version !== project.version
          ? 'Plan 已更新，请重新分析。'
          : snapshot?.run.state !== 'succeeded' ? '请等待分析完成。' : ''} onChoose={(id, reason) => void choose(id, reason)} onPreview={onPreview} onLocateStop={onLocateStop} onLocateRoute={onLocateRoute}/>}
      </div>

      {error && <p className="tac-error" role="alert">{error}</p>}
      <div className="tac-prompts" aria-label="常用指令">
        {['生成路线建议'].map(text => <button key={text} type="button" disabled={running || !driver || !status?.configured} onClick={() => void send(text)}>{text}</button>)}
      </div>
      <form className="tac-composer" onSubmit={submit}>
        <input ref={inputRef} value={input} onChange={event => setInput(event.target.value)} placeholder="例如：帮我把这车顺一下" aria-label="调度助手指令"/>
        <button type="submit" className="primary" disabled={!input.trim() || running || !status?.configured} aria-label="发送指令"><Send size={15}/></button>
      </form>
      <footer className="tac-panel-footer">
        <span>{driver ? `${driver.name} · ${stopCount} 站` : '请选择目标司机'}</span>
        {running && <button type="button" disabled={!snapshot} onClick={() => void takeover()}><Hand size={13}/> 停止分析</button>}
      </footer></>}
    </section>}
  </div>;
}
