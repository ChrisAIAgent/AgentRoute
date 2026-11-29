import {useEffect,useRef,useState} from 'react';
import {AlertTriangle} from 'lucide-react';
import type {PlanWarning,Solution} from '../types';
import {displayDistance,displayDuration} from '../lib/units';

interface Props {
  solution:Solution;distanceUnit?:string;timeUnit?:string;warningText:(w:PlanWarning)=>string;
  hideEmpty:boolean;onHideEmpty:(value:boolean)=>void;
  showOptimize:boolean;optimizeLabel:string;optimizeDisabled:boolean;optimizeHint?:string;onOptimize:()=>void;
  busy:boolean;onReoptimize:()=>void;onDispatch:()=>void;onWarningSelect:(visitId:number)=>void;
}

/** M6-07: one 53px footer carries the plan metrics, the view toggles and the primary actions. */
export default function PlanFooter({solution,distanceUnit,timeUnit,warningText,hideEmpty,onHideEmpty,showOptimize,optimizeLabel,optimizeDisabled,optimizeHint,onOptimize,busy,onReoptimize,onDispatch,onWarningSelect}:Props){
  const [open,setOpen]=useState(false);
  const pop=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if(!open)return;
    const down=(e:MouseEvent)=>{if(pop.current&&!pop.current.contains(e.target as Node))setOpen(false);};
    const key=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.stopPropagation();setOpen(false);}};
    document.addEventListener('mousedown',down);document.addEventListener('keydown',key,true);
    return()=>{document.removeEventListener('mousedown',down);document.removeEventListener('keydown',key,true);};
  },[open]);
  useEffect(()=>{setOpen(false);},[solution.id]);
  const assigned=solution.drivers.reduce((sum,d)=>sum+d.steps.filter(s=>s.visit_id!=null).length,0);
  const assignedLoad=solution.drivers.reduce((sum,d)=>sum+d.total_load,0);
  const total=assigned+solution.unserved.length;
  const warnings=solution.warnings;
  const metrics=solution.metrics;
  const modeLabel=metrics.matrix_mode==='retained'?'保留快照':metrics.matrix_mode==='road'
    ?(metrics.distance_source==='osrm'?(metrics.fallback_cells?`路网OSRM·${metrics.fallback_cells}格回退`:'路网OSRM'):'路网降级·几何')
    :'几何估算';
  const modeTitle=metrics.degraded?`路网模式降级：${metrics.degraded}`
    :metrics.matrix_mode==='road'?'求解、指标与导出统一使用 OSRM 路网有向时长/距离'
    :metrics.matrix_mode==='retained'?'本版本保留保存时站序快照，里程随快照'
    :'求解、指标与导出统一使用几何估算（Haversine×系数）';
  return <div className="plan-footer">
    <div className="footer-metrics">
      <span title="方案中的司机趟次数（ADR-021：挂单号按普通车辆计入）">{solution.drivers.length} 辆车</span>
      <span title="已排停点 / 全部停点">已排 {assigned}/{total}</span>
      <span title={`已分配总货量 ${assignedLoad}`}>已分配货量 {assignedLoad}</span>
      <span title="未分配停点数">未分配 {solution.unserved.length}</span>
      <span title="方案总里程">{displayDistance(solution.metrics.total_distance_km,distanceUnit)}</span>
      <span className="mode-chip" title={modeTitle}>{modeLabel}</span>
      {metrics.local_engine && <span className="mode-chip"
        title={`生成此方案版本时，${metrics.local_engine.driver_ids.length} 辆车使用了 ${metrics.local_engine.name} ${metrics.local_engine.version}`}>
        本次局部优化 {metrics.local_engine.version}
      </span>}
      <span title="方案总时长">{displayDuration(solution.metrics.total_time_min,timeUnit)}</span>
      <span title="迟到单数 / 迟到分钟">迟到 {solution.metrics.late_count} 单 · {solution.metrics.late_minutes} 分</span>
      <span className="footer-warning-wrap" ref={pop}>
        <button className={`footer-warnings${warnings.length?' has-warnings':''}`} aria-expanded={open} aria-label={`方案告警 ${warnings.length} 条`} onClick={()=>setOpen(!open)} title="点击查看告警明细"><AlertTriangle size={11} aria-hidden="true"/>告警 {warnings.length}</button>
        {open&&<div className="warning-pop" role="dialog" aria-label="方案告警明细">
          <header><span>方案告警 · {warnings.length} 条</span><button onClick={()=>setOpen(false)} aria-label="关闭告警明细">×</button></header>
          {!warnings.length&&<p>当前方案没有告警。</p>}
          {warnings.map((w,i)=>w.visit_id!=null
            ?<button key={i} className="warning-item" onClick={()=>{setOpen(false);onWarningSelect(w.visit_id!);}} title="打开该停点详情">{warningText(w)}</button>
            :<p key={i} className="warning-item">{warningText(w)}</p>)}
        </div>}
      </span>
    </div>
    <div className="footer-toggles">
      <label title="只过滤视图：不改方案版本、司机归属、统计与导出"><input type="checkbox" checked={hideEmpty} onChange={e=>onHideEmpty(e.target.checked)}/>隐藏空车</label>
    </div>
    <div className="footer-actions">
      {showOptimize&&<span title={optimizeHint}><button title={optimizeHint} disabled={optimizeDisabled} onClick={onOptimize}>{optimizeLabel}</button></span>}
      <button className="reoptimize" disabled={busy} onClick={onReoptimize}>Reoptimize</button>
      <button className="dispatch-action" onClick={onDispatch}>Dispatch to Drivers</button>
    </div>
  </div>;
}
