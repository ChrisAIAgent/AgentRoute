import {useEffect, useState} from 'react';
import {listAll} from '../api';
import type {Driver} from '../types';

export default function OptimizeDialog({projectId,onSubmit,onClose,onError}: {
  projectId:number;
  onSubmit:(options:Record<string,unknown>)=>void;
  onClose:()=>void;
  onError:(error:unknown)=>void;
}) {
  const [drivers,setDrivers] = useState<Driver[]>([]);
  const [selected,setSelected] = useState<Set<number>>(new Set());
  const [relax,setRelax] = useState(false);
  const [ignore,setIgnore] = useState(false);
  useEffect(() => {
    listAll<Driver>(`/projects/${projectId}/drivers`).then(rows => {
      setDrivers(rows);
      setSelected(new Set(rows.map(d => d.id)));
    }).catch(onError);
  }, [projectId]);
  return <div className="modal-backdrop"><form className="modal" role="dialog" aria-label="重新优化设置" onSubmit={event => {
    event.preventDefault();
    onSubmit({driver_ids:[...selected],relax_shift:relax,ignore_capacity:ignore});
  }}><h2>参与求解的车辆</h2>
    {drivers.map(driver => <label key={driver.id}>{driver.name}<input type="checkbox" checked={selected.has(driver.id)} onChange={event => {
      const next = new Set(selected);
      if (event.target.checked) next.add(driver.id);
      else next.delete(driver.id);
      setSelected(next);
    }}/></label>)}
    <label>预优化：放宽班次<input type="checkbox" checked={relax} onChange={e => setRelax(e.target.checked)}/></label>
    <label>预优化：忽略容量<input type="checkbox" checked={ignore} onChange={e => setIgnore(e.target.checked)}/></label>
    {(relax || ignore) && <p>仅用于生成预优化路线，请按真实货量上限复核装车。</p>}
    {!selected.size && <p>至少选择一辆车</p>}
    <button className="primary" disabled={!selected.size}>开始优化</button><button type="button" onClick={onClose}>取消</button>
  </form></div>;
}
