import { useEffect, useRef, useState } from 'react';
import { api, upload } from '../api';
import { Preview, Project } from '../types';
import type {ImportKind} from '../lib/route';
import ColumnMapping from '../components/ColumnMapping';
import ValidationReport from '../components/ValidationReport';
import {ImportAddressReview, type AddressBinding} from '../components/DriverAddressBook';

export default function Upload({project,fixedKind,complete,onError}: {project:Project;fixedKind?:ImportKind;complete:(kind:ImportKind)=>Promise<void>;onError:(e:unknown)=>void}) {
  const [selectedKind,setSelectedKind]=useState<ImportKind>('visits'),[file,setFile]=useState<File|null>(null),[preview,setPreview]=useState<Preview|null>(null),[mapping,setMapping]=useState<Record<string,string>>({}),[dirty,setDirty]=useState(false),[busy,setBusy]=useState(false),[progress,setProgress]=useState<number|null>(null),[status,setStatus]=useState('');
  const kind = fixedKind ?? selectedKind;
  const fileLabel = fixedKind === 'visits' ? '停点表格' : fixedKind === 'drivers' ? '司机表格' : '文件';
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  function cancel(){controller.current?.abort();setBusy(false);setProgress(null);setPreview(null);setStatus('Cancelled');}
  async function parse(selected:File, mapped?:Record<string,string>){controller.current?.abort();const control=new AbortController();controller.current=control;setFile(selected);setBusy(true);setPreview(null);setDirty(false);setProgress(null);setStatus('上传中');const data=new FormData();data.append('kind',kind);data.append('file',selected);if(mapped)data.append('mapping',JSON.stringify(mapped));
    try {const result=await upload(`/projects/${project.id}/imports/preview`,data,value=>{if(!control.signal.aborted)setProgress(value);},control.signal);if(control.signal.aborted)return;setProgress(null);setStatus('解析中 · 已完成 0 行');
      while(!control.signal.aborted){const report=await api<Preview>(`/projects/${project.id}/imports/${result.import_id}`);if(control.signal.aborted)return;setStatus(`${report.state==='validating'?'校验中':'解析中'} · 已完成 ${report.done} 行`);
        if(report.state==='failed')throw new Error(report.error);
        if(report.state==='ready'){setPreview(report);setMapping(report.mapping);setStatus('Uploaded');break;}
        await new Promise(resolve=>setTimeout(resolve,200));
      }
    }catch(error){if(!control.signal.aborted){setStatus('');onError(error);}}finally{if(!control.signal.aborted)setBusy(false);}}
  async function commit(){if(!preview)return;setBusy(true);try{await api(`/projects/${project.id}/imports/commit`,'POST',{import_id:preview.import_id},project.version);await complete(kind);}catch(error){onError(error);}finally{setBusy(false);}}
  async function bindAddresses(data: AddressBinding) {
    if (!preview) return;
    const path = `/projects/${project.id}/imports/${preview.import_id}`;
    setBusy(true);
    try {
      setPreview(await api<Preview>(`${path}/addresses`, 'POST', data));
    } catch (error) {
      const refreshed = await api<Preview>(path).catch(() => null);
      if (refreshed) setPreview(refreshed);
      throw error;
    } finally {
      setBusy(false);
    }
  }
  return <>{!fixedKind && <div className="actions"><label>类型 <select value={kind} disabled={busy} onChange={e=>{cancel();setSelectedKind(e.target.value === 'drivers' ? 'drivers' : 'visits');setFile(null);setStatus('');}}><option value="visits">停点</option><option value="drivers">司机</option></select></label></div>}
    <div className="dropzone" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();if(!busy&&e.dataTransfer.files[0])void parse(e.dataTransfer.files[0]);}}><label>拖入 XLSX / CSV，或选择{fileLabel}<input aria-label={`上传${fileLabel}`} type="file" accept=".xlsx,.csv" disabled={busy} onChange={e=>{if(e.target.files?.[0])void parse(e.target.files[0]);e.target.value='';}}/></label>{file&&<p>{file.name}</p>}</div>
    {progress!==null&&<div><progress max={100} value={progress}/><span> 上传字节 {progress}%</span></div>}<p role="status">{status}</p>{busy&&<button onClick={cancel}>Cancel</button>}
    {preview&&<><ColumnMapping fields={preview.fields} columns={preview.columns} mapping={mapping} setMapping={next=>{setMapping(next);setDirty(true);}} disabled={busy}/><button disabled={busy||!dirty} onClick={()=>file&&parse(file,mapping)}>校验</button>
      {preview.address_report && <ImportAddressReview key={preview.import_id} report={preview.address_report} disabled={busy||dirty} confirm={bindAddresses}/>}
      <ValidationReport preview={preview}/><button className="primary" disabled={busy||dirty||preview.blockers>0} onClick={commit}>确认入库</button>{dirty&&<p>列映射已修改，请先校验。</p>}</>}
  </>;
}
