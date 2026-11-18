import { useEffect, useState } from 'react';
import { api } from '../api';
import StopEditDialog from '../components/StopEditDialog';
import { Project, Visit, hhmm } from '../types';

export default function Stops({project,changed,onError,onOptimize}: {project:Project;changed:()=>Promise<void>;onError:(e:unknown)=>void;onOptimize:()=>void}) {
  const [items,setItems]=useState<Visit[]>([]),[total,setTotal]=useState(0),[offset,setOffset]=useState(0),[q,setQ]=useState(''),[edit,setEdit]=useState<Visit|null>(null);
  const limit=50;
  useEffect(()=>{let active=true;api<{items:Visit[];total:number}>(`/projects/${project.id}/visits?limit=${limit}&offset=${offset}&q=${encodeURIComponent(q)}`).then(data=>{if(active){setItems(data.items);setTotal(data.total);}}).catch(onError);return()=>{active=false;};},[project.id,project.version,offset,q]);
  return <><div className="actions"><label>Search <input aria-label="Search stops" value={q} onChange={e=>{setQ(e.target.value);setOffset(0);}} placeholder="Search for a stop..."/></label></div><div className="table-scroll"><table><thead><tr><th>Name</th><th>Address</th><th>Latitude</th><th>Longitude</th><th>Duration</th><th>Load</th><th>Time window</th><th>Types</th><th>Notes</th><th>Notes 2</th><th>赠品</th><th>大小件数量</th><th>联系ID</th><th>合并订单号</th><th>支付方式</th><th></th></tr></thead><tbody>{items.map(v=><tr key={v.id}><td>{v.name}</td><td>{v.address}</td><td className={v.lat==null?'danger':''}>{v.lat??'缺失'}</td><td className={v.lng==null?'danger':''}>{v.lng??'缺失'}</td><td>{v.duration_min}</td><td>{v.load}</td><td>{hhmm(v.tw_start)}–{hhmm(v.tw_end)}</td><td>{v.types}</td><td>{v.notes}</td><td>{v.notes2}</td>{['赠品','大小件数量','联系ID','合并订单号','支付方式'].map(k=><td key={k}>{v.custom_notes[k]}</td>)}<td><button onClick={()=>{setEdit(v);}}>Edit</button></td></tr>)}</tbody></table></div><div className="pagination"><span>{total} stops · {total?offset+1:0}–{Math.min(offset+limit,total)}</span><button disabled={!offset} onClick={()=>setOffset(offset-limit)}>上一页</button><button disabled={offset+limit>=total} onClick={()=>setOffset(offset+limit)}>下一页</button></div>
    {edit&&<StopEditDialog key={edit.id} visit={edit} project={project} changed={changed} onError={onError} onOptimize={onOptimize} onClose={()=>setEdit(null)}/>}
  </>;
}
