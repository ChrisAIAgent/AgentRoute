import {useEffect,useState} from 'react';
import type {MouseEvent} from 'react';
import {ApiError,api} from '../api';
import type {Project} from '../types';
import ViewState from '../components/ViewState';

type Format = {filename:string;columns:string[];rows:string[][];total:number};
type Preview = {solution_id:number;project_id:number;version_no:number;project_version:number;unit:string;formats:Record<string,Format>};
type Feedback = {driver_id:number;driver_name:string};
type Observation = {
  batch_count:number;
  observed_routes:number;
  comparable_routes:number;
  counts:Record<'EXACT'|'SKELETON'|'REBUILT',number>;
  shares:Record<'EXACT'|'SKELETON'|'REBUILT',number|null>;
  rebuilt_reasons:Record<string,number>;
};
const reasons = {window:'时间窗原因',corridor:'固定走廊偏好',temporary_exception:'当天临时异常',skip:'跳过'} as const;
const percent = (share:number|null)=>share === null ? '—' : `${(share*100).toFixed(1)}%`;

export default function Export({project,onError}:{project:Project;onError:(e:unknown)=>void}) {
  const [preview,setPreview] = useState<Preview|null>(null);
  const [kind,setKind] = useState('solution');
  const [requested,setRequested] = useState<{version:number}|null>(null);
  const [feedback,setFeedback] = useState<Feedback[]>([]);
  const [observation,setObservation] = useState<Observation|null>(null);
  useEffect(()=>{void api<Preview>(`/projects/${project.id}/export/preview`).then(setPreview).catch(onError);},[project.id,project.version]);
  useEffect(()=>{
    setRequested(null);
    setFeedback([]);
    setObservation(null);
    let active = true;
    void api<Observation>(`/projects/${project.id}/export/observations`).then(result=>{
      if (active) setObservation(result);
    }).catch(()=>{});
    return ()=>{active = false;};
  },[project.id]);
  useEffect(()=>{
    if (!requested) return;
    let active = true;
    let attempts = 0;
    let timer:ReturnType<typeof setTimeout>;
    const poll = async () => {
      const [items, summary] = await Promise.allSettled([
        api<Feedback[]>(`/projects/${project.id}/export/feedback/${requested.version}`),
        api<Observation>(`/projects/${project.id}/export/observations`),
      ]);
      if (active && items.status === 'fulfilled') setFeedback(items.value);
      if (active && summary.status === 'fulfilled') setObservation(summary.value);
      if (active && ++attempts < 20) timer = setTimeout(poll, 1000);
    };
    timer = setTimeout(poll, 1000);
    return () => {active = false;clearTimeout(timer);};
  },[project.id,requested]);
  function confirm(driverId:number, reason:keyof typeof reasons) {
    if (!requested) return;
    void api(`/projects/${project.id}/export/feedback/${requested.version}/${driverId}`, 'PATCH', {reason})
      .then(()=>{
        setFeedback(items=>items.filter(item=>item.driver_id!==driverId));
        void api<Observation>(`/projects/${project.id}/export/observations`).then(setObservation).catch(()=>{});
      }).catch(onError);
  }
  async function download(event:MouseEvent<HTMLAnchorElement>, format:string) {
    if (format === 'summary' || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const url = event.currentTarget.href;
    try {
      const response = await fetch(url);
      if (response.status === 401) window.dispatchEvent(new Event('dispatch-session-expired'));
      if (!response.ok) throw new ApiError(response.status, '导出失败，请重试');
      const filename = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      const file = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = file;
      link.download = filename ? decodeURIComponent(filename) : (format === 'all' ? 'solution.zip' : 'solution.csv');
      link.click();
      setTimeout(()=>URL.revokeObjectURL(file), 30000);
      const version = response.headers.get('X-Dispatch-Export-Version');
      if (version != null) {
        setFeedback([]);
        setRequested({version:Number(version)});
      }
    } catch (error) {
      onError(error);
    }
  }
  const table = preview?.formats[kind];
  return <section className="export-page">
    <p>UTF-8 无 BOM · CRLF · 31 列固定契约 · 距离 km、时间分钟。</p>
    {preview&&<p className="export-version" data-solution-id={preview.solution_id} data-version-no={preview.version_no}>
      项目 #{preview.project_id} · 方案 #{preview.solution_id} · 第 {preview.version_no} 版 · 输入版本 {preview.project_version}（两份 CSV 均来自此版本）
    </p>}
    <div className="actions">
      <label>预览<select value={kind} onChange={e=>setKind(e.target.value)}><option value="solution">solution</option><option value="summary">summary</option></select></label>
      {['solution','summary','all'].map(format=><a className="download-link" key={format} href={`/api/projects/${project.id}/export/${format}`} download
        onClick={event=>{void download(event,format);}}>
        下载 {format==='all'?'两份 CSV (ZIP)':format+'.csv'}
      </a>)}
    </div>
    {feedback[0] && <aside className="export-feedback" aria-label="路线调整原因">
      <p>{feedback[0].driver_name} 的切入点或片区顺序有调整。主要原因是什么？</p>
      <p>选填，仅用于改进 TAC 调度助手。留空即跳过，测试车请留空。</p>
      <div className="actions">{(Object.keys(reasons) as (keyof typeof reasons)[]).map(reason=><button
        type="button" key={reason} onClick={()=>confirm(feedback[0].driver_id,reason)}>{reasons[reason]}</button>)}</div>
    </aside>}
    {observation && observation.batch_count > 0 && <details className="export-feedback">
      <summary>本项目影子采纳统计</summary>
      <p>原样 {observation.counts.EXACT}（{percent(observation.shares.EXACT)}） · 骨架 {observation.counts.SKELETON}（{percent(observation.shares.SKELETON)}） · 重构 {observation.counts.REBUILT}（{percent(observation.shares.REBUILT)}）</p>
      <p>有效比较 {observation.comparable_routes} / {observation.observed_routes} 车次 · {observation.batch_count} 个导出版次</p>
      <p>重构归因 · 临时异常 {observation.rebuilt_reasons.temporary_exception ?? 0} · 时间窗 {observation.rebuilt_reasons.window ?? 0} · 固定走廊 {observation.rebuilt_reasons.corridor ?? 0} · 未填写 {observation.rebuilt_reasons.unanswered ?? 0}</p>
    </details>}
    {table?<><p>{table.filename} · {table.total} 行 · 前 5 行预览</p>
      <details><summary>冻结列配置（{table.columns.length} 列）</summary><ol>{table.columns.map(column=><li key={column}>{column}</li>)}</ol></details>
      <div className="table-scroll"><table><thead><tr>{table.columns.map(column=><th key={column}>{column}</th>)}</tr></thead><tbody>{table.rows.map((row,index)=><tr key={index}>{row.map((cell,column)=><td key={column}>{cell}</td>)}</tr>)}</tbody></table></div>
    </>:<ViewState kind="loading">正在校验并载入导出预览…</ViewState>}
  </section>;
}
