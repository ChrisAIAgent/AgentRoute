import {useEffect, useState, type FormEvent} from 'react';
import {api, listAll} from '../api';
import {type Driver, type Project, hhmm} from '../types';

export default function Drivers({project,onError,changed}: {project:Project;onError:(error:unknown)=>void;changed:()=>Promise<void>}) {
  const [items,setItems] = useState<Driver[]>([]);
  const [version,setVersion] = useState(project.version);
  const [editing,setEditing] = useState<Driver | null>(null);
  const [rests,setRests] = useState<{start:number;end:number}[]>([]);
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    listAll<Driver>(`/projects/${project.id}/drivers`).then(setItems).catch(onError);
    setVersion(project.version);
  }, [project.id,project.version]);
  const [adding,setAdding] = useState(false);
  async function create(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    const minutes=(key:string)=>{const [h,m]=String(form.get(key)).split(':').map(Number);return h*60+m;};
    setBusy(true);
    try{
      await api(`/projects/${project.id}/drivers`,'POST',{
        name:String(form.get('name')).trim(),start_address:String(form.get('address')).trim(),
        capacity:Number(form.get('capacity')),start_lat:Number(form.get('lat')),start_lng:Number(form.get('lng')),
        shift_start:minutes('start'),shift_end:minutes('end')
      },version);
      setAdding(false);await changed();
    }catch(e){onError(e);}finally{setBusy(false);}
  }
  async function remove(d:Driver){
    if(!confirm(`删除司机 ${d.name}？当前路线上的停点将转入未分配。`))return;
    setBusy(true);
    try{await api(`/drivers/${d.id}`,'DELETE',undefined,version);await changed();}
    catch(e){onError(e);}finally{setBusy(false);}
  }
  async function lock(locked:boolean, ids:number[] = []) {
    try {
      const result = await api<{items:Driver[];version:number}>(`/projects/${project.id}/drivers/lock`, 'POST', {locked,driver_ids:ids}, version);
      setItems(result.items);
      setVersion(result.version);
      await changed();
    } catch(error) {
      onError(error);
    }
  }
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    const form = new FormData(event.currentTarget);
    const number = (key:string) => String(form.get(key) ?? '') ? Number(form.get(key)) : null;
    setBusy(true);
    try {
      const result = await api<{item:Driver;version:number}>(`/drivers/${editing.id}`, 'PATCH', {
        speed_kmh:number('speed_kmh'),
        end_address:String(form.get('end_address') ?? '') || null,
        end_lat:number('end_lat'),
        end_lng:number('end_lng'),
        breaks:rests,
      }, version);
      setItems(items.map(item => item.id === editing.id ? result.item : item));
      setVersion(result.version);
      setEditing(null);
      await changed();
    } catch(error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  return <>
    <div className="actions"><button disabled={busy} onClick={()=>setAdding(true)}>添加司机</button><button onClick={() => void lock(true)}>全部锁定</button><button onClick={() => void lock(false)}>全部解锁</button></div>
    {adding&&<div className="modal-backdrop"><form className="modal" role="dialog" aria-label="添加司机" onSubmit={create}>
      <h2>添加司机</h2><label>司机姓名<input name="name" required autoFocus/></label>
      <label>发车地址<input name="address" required/></label>
      <label>纬度<input name="lat" type="number" step="any" min="-90" max="90" required defaultValue={project.depot_lat}/></label>
      <label>经度<input name="lng" type="number" step="any" min="-180" max="180" required defaultValue={project.depot_lng}/></label>
      <label>班次开始<input name="start" type="time" required/></label><label>班次结束<input name="end" type="time" required/></label>
      <label>容量（0 为不限）<input name="capacity" type="number" min="0" required defaultValue={0}/></label>
      <button disabled={busy}>保存</button><button type="button" onClick={()=>setAdding(false)}>取消</button>
    </form></div>}
    <div className="table-scroll"><table className="roster"><thead><tr>{['司机','发车地址','班次','容量','锁定','操作'].map(label=><th key={label}>{label}</th>)}</tr></thead>
      <tbody>{items.map(d=><tr key={d.id}><td>{d.name}</td><td>{d.start_address}</td>
        <td>{hhmm(d.shift_start)}–{hhmm(d.shift_end)}</td><td>{d.capacity||'不限'}</td>
        <td><input aria-label={`锁定 ${d.name}`} type="checkbox" checked={Boolean(d.locked)} onChange={e=>void lock(e.target.checked,[d.id])}/></td>
        <td><button onClick={()=>{setEditing(d);setRests(typeof d.breaks==='string'?JSON.parse(d.breaks):d.breaks??[]);}}>编辑</button>
        <button disabled={busy} onClick={()=>void remove(d)}>删除</button></td></tr>)}</tbody></table></div>
    <p>{items.length} 趟次</p>
    {editing && <div className="modal-backdrop"><form role="dialog" aria-label="司机约束" className="modal" onSubmit={save}>
      <h2>{editing.name}</h2><p>{editing.person_key} · 第 {editing.trip_seq} 趟 · 车牌 {editing.plate||"—"} · 电话 {editing.phone||"—"}</p>
      <label>速度（km/h）<input name="speed_kmh" type="number" min="1" max="150" defaultValue={editing.speed_kmh ?? 40}/></label>
      <label>终点地址<input name="end_address" defaultValue={editing.end_address ?? ''}/></label>
      <label>终点纬度<input name="end_lat" type="number" step="any" defaultValue={editing.end_lat ?? ''}/></label>
      <label>终点经度<input name="end_lng" type="number" step="any" defaultValue={editing.end_lng ?? ''}/></label>
      {rests.map((rest,index) => <fieldset key={index}><legend>休息 {index+1}</legend>{(['start','end'] as const).map(key => <label key={key}>{key === 'start' ? '开始' : '结束'}<input type="time" required value={hhmm(rest[key])} onChange={event => {
        const [h,m] = event.target.value.split(':').map(Number);
        setRests(rests.map((r,i) => i === index ? {...r,[key]:h*60+m} : r));
      }}/></label>)}<button type="button" onClick={() => setRests(rests.filter((_,i) => i !== index))}>移除休息</button></fieldset>)}
      <button type="button" onClick={() => setRests([...rests,{start:720,end:780}])}>添加休息</button>
      <button className="primary" disabled={busy}>保存</button><button type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button>
    </form></div>}
  </>;
}
