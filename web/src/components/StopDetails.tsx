import {useState} from 'react';
import {Crosshair,Eye,EyeOff,Route} from 'lucide-react';
import type {PlannedDriver,Visit} from '../types';
import {duration,hhmm} from '../lib/time';
import {displayDistance} from '../lib/units';

export default function StopDetails({visit,owner,sequence,drivers,busy,onDelete,onClose,onEdit,onAssign,hidden=false,onToggleHidden,distanceKm,distanceUnit='km',onLocate,onLocateRoute}: {
  visit:Visit;owner?:PlannedDriver;sequence?:number;drivers:PlannedDriver[];busy:boolean;
  onDelete:()=>void;onClose:()=>void;onEdit:()=>void;onAssign:(driverId:number|null)=>void;
  hidden?:boolean;onToggleHidden?:()=>void;distanceKm?:number|null;distanceUnit?:string;
  onLocate?:()=>void;onLocateRoute?:()=>void;
}){
  const [target,setTarget]=useState('');
  return <aside className="stop-details" aria-label="停点详情">
    <header><strong>{visit.name}</strong><button aria-label="关闭停点详情" onClick={onClose}>×</button></header>
    <dl>
      <dt>地址</dt><dd>{visit.address||'—'}</dd>
      <dt>时间窗</dt><dd>{visit.tw_start==null?'不限':hhmm(visit.tw_start)} – {visit.tw_end==null?'不限':hhmm(visit.tw_end)}</dd>
      <dt>货量</dt><dd>{visit.load}</dd>
      <dt>服务时长</dt><dd>{duration(visit.duration_min)}</dd>
      <dt>行驶里程</dt><dd>{distanceKm==null?'—':displayDistance(distanceKm,distanceUnit)}</dd>
      <dt>备注</dt><dd>{[visit.notes,visit.notes2].filter(Boolean).join(' · ')||'—'}</dd>
      <dt>所属路线</dt><dd>{owner?`${owner.name} · 第 ${sequence} 站`:'未分配'}</dd>
      <dt>地图可见</dt><dd>{hidden?'已隐藏（圈选不命中）':'可见'}</dd>
    </dl>
    <div className="stop-details-actions">
      <button disabled={busy} onClick={onDelete}>删除停点</button><button disabled={busy} onClick={onEdit}>编辑</button>
      <button title="定位地图与时间线" onClick={()=>onLocate?.()}><Crosshair size={13}/> 定位停点</button>
      <button disabled={!owner} title="把地图框到该司机的整条路线" onClick={()=>onLocateRoute?.()}><Route size={13}/> 查看路线</button>
      <select aria-label="详情改派司机" value={target} disabled={busy} onChange={e=>setTarget(e.target.value)}>
        <option value="">选择司机</option>{drivers.filter(d=>d.id!==owner?.id).map(d=><option value={d.id} key={d.id}>{d.name}</option>)}
      </select>
      <button disabled={busy||!target} onClick={()=>onAssign(Number(target))}>改派</button>
      <button disabled={busy||!owner} onClick={()=>onAssign(null)}>移出</button>
      <button aria-pressed={hidden} title="隐藏只影响地图与圈选命中；搜索、详情与甘特不受影响（ADR-023）" onClick={()=>onToggleHidden?.()}>{hidden?<Eye size={13}/>:<EyeOff size={13}/>} {hidden?'显示停点':'隐藏停点'}</button>
    </div>
  </aside>;
}
