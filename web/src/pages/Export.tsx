import {useEffect,useRef,useState,type MouseEvent} from 'react';
import {api} from '../api';
import type {Project} from '../types';
import ViewState from '../components/ViewState';
import {hrefFor} from '../lib/route';
import {downloadFile} from '../lib/download';
import {captureExportSnapshot} from '../lib/routeSnapshot';
import './loading-sheet.css';

type Format = {filename:string;columns:string[];rows:string[][];total:number};
type Preview = {solution_id:number;project_id:number;version_no:number;project_version:number;unit:string;formats:Record<string,Format>};
type LoadingScope = {city:string;date:string;items:{id:number;name:string;driver_count:number}[]};

export default function Export({project,onError}:{project:Project;onError:(e:unknown)=>void}) {
  const [preview,setPreview] = useState<Preview|null>(null);
  const [kind,setKind] = useState('solution');
  const [reviewLink,setReviewLink] = useState('');
  const [downloading,setDownloading] = useState(false);
  const downloadLock = useRef(false);
  const [loadingScope,setLoadingScope] = useState<LoadingScope|null>(null);
  const [loadingError,setLoadingError] = useState('');
  const [selectedProjects,setSelectedProjects] = useState<number[]>([project.id]);
  const [chooseProjects,setChooseProjects] = useState(false);
  useEffect(()=>{void api<Preview>(`/projects/${project.id}/export/preview`).then(setPreview).catch(onError);},[project.id,project.version]);
  useEffect(()=>{
    if (!chooseProjects) return;
    let active = true;
    setLoadingScope(null);
    setLoadingError('');
    void api<LoadingScope>(`/projects/${project.id}/export/loading-sheet/projects`)
      .then(scope=>{if(active)setLoadingScope(scope);})
      .catch(error=>{if(active)setLoadingError(error instanceof Error ? error.message : String(error));});
    return ()=>{active=false;};
  },[chooseProjects,project.id,project.version]);
  useEffect(()=>setSelectedProjects([project.id]),[project.id]);
  const loadingProjects = loadingScope?.items ?? [];
  const exportIds = loadingProjects.filter(item=>selectedProjects.includes(item.id)).map(item=>item.id);
  const table = preview?.formats[kind];
  async function download(event: MouseEvent<HTMLAnchorElement>, url: string, fallbackFilename: string) {
    event.preventDefault();
    if (downloadLock.current) return;
    downloadLock.current = true;
    setDownloading(true);
    setReviewLink('');
    try {
      const response = await downloadFile(url, fallbackFilename);
      const reviewId = response.headers.get('X-Dispatch-Engine-Review');
      if (reviewId) {
        setReviewLink(hrefFor({project: project.id, view: 'export', reviewId}));
        void captureExportSnapshot(project.id,reviewId);
      }
    } catch (error) {
      onError(error);
    } finally {
      downloadLock.current = false;
      setDownloading(false);
    }
  }
  function downloadExport(event: MouseEvent<HTMLAnchorElement>, format: string) {
    if (format === 'summary' || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    void download(event, `/api/projects/${project.id}/export/${format}`, format === 'all' ? 'Solution.zip' : 'Solution.csv');
  }
  return <section className="export-page">
    <p>UTF-8 无 BOM · CRLF · 31 列固定契约 · 距离 km、时间分钟。</p>
    {preview&&<p className="export-version" data-solution-id={preview.solution_id} data-version-no={preview.version_no}>
      项目 #{preview.project_id} · 方案 #{preview.solution_id} · 第 {preview.version_no} 版 · 输入版本 {preview.project_version}（两份 CSV 均来自此版本）
    </p>}
    <div className="actions">
      <label>预览<select value={kind} onChange={e=>setKind(e.target.value)}><option value="solution">solution</option><option value="summary">summary</option></select></label>
      {['solution','summary','all'].map(format=><a className="download-link" key={format} href={`/api/projects/${project.id}/export/${format}`} download aria-busy={downloading}
        onClick={event => downloadExport(event, format)}>
        下载 {format==='all'?'两份 CSV (ZIP)':format+'.csv'}
      </a>)}
      <button type="button" aria-expanded={chooseProjects} aria-controls="loading-sheet-projects" onClick={()=>setChooseProjects(!chooseProjects)}>下载装车表</button>
    </div>
    {chooseProjects && <section className="loading-sheet-panel" id="loading-sheet-projects" aria-label="选择装车表项目">
      <div className="loading-sheet-heading"><div><strong>选择项目</strong><p>{loadingScope?.city} {loadingScope && '·'} {loadingScope?.date ?? project.plan_date} · 按列表顺序合并司机</p></div><span>已选 {exportIds.length} 个</span></div>
      {loadingError && <p role="alert">{loadingError}</p>}
      {!loadingScope && !loadingError && <p role="status">正在读取同城同日项目…</p>}
      {loadingScope && <div className="loading-sheet-list">
        {loadingProjects.map(item=><label key={item.id} className="loading-sheet-row">
          <input type="checkbox" checked={selectedProjects.includes(item.id)} onChange={event=>setSelectedProjects(old=>event.target.checked?[...old,item.id]:old.filter(id=>id!==item.id))}/>
          <span className="loading-sheet-name">{item.name}</span><span className="loading-sheet-meta">{item.driver_count} 位司机</span>
          {exportIds.includes(item.id)&&<span className="loading-sheet-order">第 {exportIds.indexOf(item.id)+1} 个</span>}
        </label>)}
      </div>}
      {loadingScope && <div className="loading-sheet-footer">{exportIds.length>0 ? <a className="download-link" aria-busy={downloading} href={`/api/projects/${project.id}/export/loading-sheet?project_ids=${exportIds.join(',')}`} download onClick={event=>void download(event,event.currentTarget.href,'装车表.xlsx')}>导出装车表</a> : <span>请至少选择一个项目</span>}</div>}
    </section>}
    {reviewLink && <p><a className="download-link" href={reviewLink} target="_blank" rel="noopener">评审本次 Solution（选填）</a></p>}
    {table?<><p>{table.filename} · {table.total} 行 · 前 5 行预览</p>
      <details><summary>冻结列配置（{table.columns.length} 列）</summary><ol>{table.columns.map(column=><li key={column}>{column}</li>)}</ol></details>
      <div className="table-scroll"><table><thead><tr>{table.columns.map(column=><th key={column}>{column}</th>)}</tr></thead><tbody>{table.rows.map((row,index)=><tr key={index}>{row.map((cell,column)=><td key={column}>{cell}</td>)}</tr>)}</tbody></table></div>
    </>:<ViewState kind="loading">正在校验并载入导出预览…</ViewState>}
  </section>;
}
