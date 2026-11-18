import {useState} from 'react';
import type {PlannedDriver,Visit} from '../types';
import {duration,hhmm} from '../lib/time';

export default function StopDetails({visit,owner,sequence,drivers,busy,onClose,onEdit,onAssign}: {
  visit:Visit;owner?:PlannedDriver;sequence?:number;drivers:PlannedDriver[];busy:boolean;
  onClose:()=>void;onEdit:()=>void;onAssign:(driverId:number|null)=>void;
}){
  const [target,setTarget]=useState('');
  return <aside className="stop-details" aria-label="停点详情">
    <header><strong>{visit.name}</strong><button aria-label="关闭停点详情" onClick={onClose}>×</button></header>
    <dl>
      <dt>地址</dt><dd>{visit.address||'—'}</dd>
      <dt>时间窗</dt><dd>{visit.tw_start==null?'不限':hhmm(visit.tw_start)} – {visit.tw_end==null?'不限':hhmm(visit.tw_end)}</dd>
      <dt>货量</dt><dd>{visit.load}</dd>
      <dt>服务时长</dt><dd>{duration(visit.duration_min)}</dd>
      <dt>备注</dt><dd>{[visit.notes,visit.notes2].filter(Boolean).join(' · ')||'—'}</dd>
      <dt>所属路线</dt><dd>{owner?`${owner.name} · 第 ${sequence} 站`:'未分配'}</dd>
    </dl>
    <div className="stop-details-actions">
      <button disabled={busy} onClick={onEdit}>编辑</button>
      <select aria-label="详情改派司机" value={target} disabled={busy} onChange={e=>setTarget(e.target.value)}>
        <option value="">选择司机</option>{drivers.filter(d=>d.id!==owner?.id).map(d=><option value={d.id} key={d.id}>{d.name}</option>)}
      </select>
      <button disabled={busy||!target} onClick={()=>onAssign(Number(target))}>改派</button>
      <button disabled={busy||!owner} onClick={()=>onAssign(null)}>移出</button>
    </div>
  </aside>;
}
