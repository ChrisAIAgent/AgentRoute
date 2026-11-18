import { useEffect, useState } from 'react';
import { api } from '../api';
import StopEditDialog from '../components/StopEditDialog';
import { Project, Visit, hhmm } from '../types';

export default function Stops({project,changed,onError,onOptimize}: {project:Project;changed:()=>Promise<void>;onError:(e:unknown)=>void;onOptimize:()=>void}) {
  const [items,setItems]=useState<Visit[]>([]),[total,setTotal]=useState(0),[offset,setOffset]=useState(0),[q,setQ]=useState(''),[edit,setEdit]=useState<Visit|null>(null);
  const limit=50;
  useEffect(()=>{let active=true;api<{items:Visit[];total:number}>(`/projects/${project.id}/visits?limit=${limit}&offset=${offset}&q=${encodeURIComponent(q)}`).then(data=>{if(active){setItems(data.items);setTotal(data.total);}}).catch(onError);return()=>{active=false;};},[project.id,project.version,offset,q]);
  async function remove(v:Visit){
    if(!confirm(`从项目删除停点 ${v.name}？`))return;
    try{await api(`/visits/${v.id}`,'DELETE',undefined,project.version);
      if(items.length===1&&offset)setOffset(Math.max(0,offset-limit));
      await changed();
    }catch(e){onError(e);}
  }
  return <><div className="actions"><label>搜索停点 <input aria-label="Search stops" value={q} onChange={e=>{setQ(e.target.value);setOffset(0);}}/></label></div>
    <div className="table-scroll"><table className="roster"><thead><tr>{['停点','地址','时间窗','货量','状态','操作'].map(label=><th key={label}>{label}</th>)}</tr></thead>
    <tbody>{items.map(v=><tr key={v.id}><td>{v.name}</td><td>{v.address}</td><td>{hhmm(v.tw_start)}–{hhmm(v.tw_end)}</td><td>{v.load}</td>
    <td>{v.lat==null||v.lng==null?'缺坐标':'已定位'}</td><td><button onClick={()=>setEdit(v)}>编辑</button><button onClick={()=>void remove(v)}>删除</button></td></tr>)}</tbody></table></div><div className="pagination"><span>{total} stops · {total?offset+1:0}–{Math.min(offset+limit,total)}</span><button disabled={!offset} onClick={()=>setOffset(offset-limit)}>上一页</button><button disabled={offset+limit>=total} onClick={()=>setOffset(offset+limit)}>下一页</button></div>
    {edit&&<StopEditDialog key={edit.id} visit={edit} project={project} changed={changed} onError={onError} onOptimize={onOptimize} onClose={()=>setEdit(null)}/>}
  </>;
}
