import {useEffect, useState, type FormEvent} from 'react';
import {api, listAll} from '../api';
import {type Driver, type Project, hhmm} from '../types';

export default function Drivers({project,onError,changed}: {project:Project;onError:(error:unknown)=>void;changed:()=>Promise<void>}) {
  const [items,setItems] = useState<Driver[]>([]);
  const [version,setVersion] = useState(project.version);
  const [editing,setEditing] = useState<Driver | null>(null);
  const [rests,setRests] = useState<{start:number;end:number}[]>([]);
  const [speedKmh,setSpeedKmh] = useState('');
  const [speedPct,setSpeedPct] = useState('100');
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
  const [selected,setSelected]=useState<number[]>([]);
  const locked=busy||Boolean(project.read_only);
  function toggle(id:number){
    setSelected(ids=>ids.includes(id)?ids.filter(value=>value!==id):[...ids,id]);
  }
  async function selectAll(){
    if(locked)return;
    setSelected(items.map(item=>item.id));
  }
  async function remove(ids:number[]){
    if(locked||!ids.length||!confirm(`删除所选 ${ids.length} 个司机？当前路线上的停点将转入未分配。`))return;
    setBusy(true);
    let version=project.version;
    let deleted=0;
    try{
      for(const id of ids){
        const result=await api<{version:number}>(`/drivers/${id}`,'DELETE',undefined,version);
        version=result.version;
        deleted++;
        setSelected(previous=>previous.filter(value=>value!==id));
      }
    }catch(error){
      onError(new Error(`已删除 ${deleted} / ${ids.length} 个司机：${error instanceof Error?error.message:String(error)}`));
    }finally{
      try{await changed();}catch(error){onError(error);}finally{setBusy(false);}
    }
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
      const endAddress = String(form.get('end_address') ?? '').trim() || null;
      const endLat = number('end_lat');
      const endLng = number('end_lng');
      const endChanged = endAddress !== (editing.end_address ?? null) || endLat !== (editing.end_lat ?? null) || endLng !== (editing.end_lng ?? null);
      const result = await api<{item:Driver;version:number}>(`/drivers/${editing.id}`, 'PATCH', {
        name:String(form.get('name') ?? '').trim(),
        speed_kmh:number('speed_kmh'),
        speed_factor:String(form.get('speed_factor_pct') ?? '').trim() ? Number(form.get('speed_factor_pct'))/100 : null,
        ...(endChanged ? {end_address:endAddress, end_lat:endLat, end_lng:endLng} : {}),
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
    <div className="actions"><button disabled={locked} onClick={()=>void selectAll()}>全选</button><button disabled={busy||!selected.length} onClick={()=>setSelected([])}>取消选择</button><button disabled={locked||!selected.length} onClick={()=>void remove(selected)}>删除所选（{selected.length}）</button><button disabled={busy} onClick={()=>setAdding(true)}>添加司机</button><button disabled={locked} onClick={() => void lock(true)}>全部锁定</button><button disabled={locked} onClick={() => void lock(false)}>全部解锁</button></div>
    {adding&&<div className="modal-backdrop"><form className="modal" role="dialog" aria-label="添加司机" onSubmit={create}>
      <h2>添加司机</h2><label>司机姓名<input name="name" required autoFocus/></label>
      <label>发车地址<input name="address" required/></label>
      <label>纬度<input name="lat" type="number" step="any" min="-90" max="90" required defaultValue={project.depot_lat}/></label>
      <label>经度<input name="lng" type="number" step="any" min="-180" max="180" required defaultValue={project.depot_lng}/></label>
      <label>班次开始<input name="start" type="time" required/></label><label>班次结束<input name="end" type="time" required/></label>
      <label>容量（0 为不限）<input name="capacity" type="number" min="0" required defaultValue={0}/></label>
      <button disabled={busy}>保存</button><button type="button" onClick={()=>setAdding(false)}>取消</button>
    </form></div>}
    <div className="table-scroll"><table className="roster"><thead><tr><th scope="col">选择</th>{['司机','发车地址','班次','容量','操作'].map(label=><th key={label}>{label}</th>)}</tr></thead>
      <tbody>{items.map(d=><tr key={d.id}><td><input type="checkbox" aria-label={`选择 ${d.name}`} checked={selected.includes(d.id)} disabled={busy} onChange={()=>toggle(d.id)}/></td><td>{d.name}</td><td>{d.start_address}</td>
        <td>{hhmm(d.shift_start)}–{hhmm(d.shift_end)}</td><td>{d.capacity||'不限'}</td>
        <td><button onClick={()=>{setEditing(d);setRests(typeof d.breaks==='string'?JSON.parse(d.breaks):d.breaks??[]);setSpeedKmh(d.speed_kmh==null?'':String(d.speed_kmh));setSpeedPct(d.speed_factor==null?'100':String(Number((d.speed_factor*100).toFixed(2))));}}>编辑</button>
        <button disabled={busy} onClick={()=>void remove([d.id])}>删除</button></td></tr>)}</tbody></table></div>
    <p>{items.length} 趟次</p>
    {editing && <div className="modal-backdrop"><form role="dialog" aria-label="司机约束" className="modal" onSubmit={save}>
      <h2>{editing.name}</h2><p>{editing.person_key} · 第 {editing.trip_seq} 趟 · 车牌 {editing.plate||"—"} · 电话 {editing.phone||"—"}</p>
      <label>司机姓名<input name="name" defaultValue={editing.name} required maxLength={200}/></label>
      <label>速度（km/h，留空按基准 40）<input name="speed_kmh" type="number" min="1" max="150" step="any" placeholder="40" value={speedKmh} onChange={event=>setSpeedKmh(event.target.value)}/></label>
      <label>速度倍率（%，100=正常，留空同 100）<input name="speed_factor_pct" type="number" min="10" max="190" step="any" placeholder="100" value={speedPct} onChange={event=>setSpeedPct(event.target.value)}/></label>
      {speedKmh.trim()!=='' && speedPct.trim()!=='' && Number(speedPct)!==100 && <p className="danger">同时设置了绝对速度与倍率：求解按绝对速度（km/h）优先，倍率不生效。</p>}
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
