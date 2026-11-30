import { useEffect, useState } from 'react';
import { api, ApiError, listAll } from '../api';
import StopEditDialog from '../components/StopEditDialog';
import { Project, Visit, hhmm } from '../types';

export default function Stops({project,changed,onError,onOptimize}: {project:Project;changed:()=>Promise<void>;onError:(e:unknown)=>void;onOptimize:()=>void}) {
  const [items,setItems]=useState<Visit[]>([]),[total,setTotal]=useState(0),[offset,setOffset]=useState(0),[q,setQ]=useState(''),[edit,setEdit]=useState<Visit|null>(null);
  const limit=50;
  useEffect(()=>{let active=true;api<{items:Visit[];total:number}>(`/projects/${project.id}/visits?limit=${limit}&offset=${offset}&q=${encodeURIComponent(q)}`).then(data=>{if(active){setItems(data.items);setTotal(data.total);}}).catch(onError);return()=>{active=false;};},[project.id,project.version,offset,q]);
  const [busy,setBusy]=useState(false);
  const [selected,setSelected]=useState<number[]>([]);
  const [notice,setNotice]=useState('');
  const locked=busy||Boolean(project.read_only);
  function toggle(id:number){
    setSelected(ids=>ids.includes(id)?ids.filter(value=>value!==id):[...ids,id]);
  }
  async function selectAll(){
    if(locked)return;
    setBusy(true);
    try{
      const matches=await listAll<Visit>(`/projects/${project.id}/visits?q=${encodeURIComponent(q)}`);
      setSelected(matches.map(item=>item.id));
    }catch(error){onError(error);}finally{setBusy(false);}
  }
  async function remove(ids:number[]){
    if(locked||!ids.length||!confirm(`删除所选 ${ids.length} 个停点？`))return;
    setBusy(true);setNotice('');
    const latestVersion=async()=> (await api<Project>(`/projects/${project.id}`)).version;
    const execute=(version:number)=> ids.length===1
      ? api<{deleted:number;version:number}>(`/visits/${ids[0]}`,'DELETE',undefined,version)
      : api<{deleted:number;version:number}>(`/projects/${project.id}/visits/bulk-delete`,'POST',{visit_ids:ids},version);
    try{
      let version=await latestVersion();
      let result:{deleted:number;version:number};
      try{result=await execute(version);}
      catch(error){
        if(!(error instanceof ApiError)||error.status!==409)throw error;
        version=await latestVersion();
        result=await execute(version);
      }
      setSelected([]);setOffset(0);setNotice(`已删除 ${result.deleted} 个停点`);
    }catch(error){onError(error);}
    finally{
      try{await changed();}catch(error){onError(error);}finally{setBusy(false);}
    }
  }
  return <><div className="actions"><button disabled={locked} onClick={()=>void selectAll()}>全选符合搜索的停点</button><button disabled={busy||!selected.length} onClick={()=>setSelected([])}>取消选择</button><button disabled={locked||!selected.length} onClick={()=>void remove(selected)}>删除所选（{selected.length}）</button><label>搜索停点 <input aria-label="Search stops" value={q} disabled={busy} onChange={e=>{setQ(e.target.value);setOffset(0);setSelected([]);}}/></label></div>
    {notice&&<p role="status">{notice}</p>}
    <div className="table-scroll"><table className="roster"><thead><tr><th scope="col">选择</th>{['停点','地址','时间窗','货量','状态','操作'].map(label=><th key={label}>{label}</th>)}</tr></thead>
    <tbody>{items.map(v=><tr key={v.id}><td><input type="checkbox" aria-label={`选择 ${v.name}`} checked={selected.includes(v.id)} disabled={busy} onChange={()=>toggle(v.id)}/></td><td>{v.name}</td><td>{v.address}</td><td>{hhmm(v.tw_start)}–{hhmm(v.tw_end)}</td><td>{v.load}</td>
    <td>{v.lat==null||v.lng==null?'缺坐标':'已定位'}</td><td><button onClick={()=>setEdit(v)}>编辑</button><button onClick={()=>void remove([v.id])}>删除</button></td></tr>)}</tbody></table></div><div className="pagination"><span>{total} stops · {total?offset+1:0}–{Math.min(offset+limit,total)}</span><button disabled={!offset} onClick={()=>setOffset(offset-limit)}>上一页</button><button disabled={offset+limit>=total} onClick={()=>setOffset(offset+limit)}>下一页</button></div>
    {edit&&<StopEditDialog key={edit.id} visit={edit} project={project} changed={changed} onError={onError} onOptimize={onOptimize} onClose={()=>setEdit(null)}/>}
  </>;
}
