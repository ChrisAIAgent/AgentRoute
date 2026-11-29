import {useEffect,useState,type MouseEvent} from 'react';
import {api} from '../api';
import type {Project} from '../types';
import ViewState from '../components/ViewState';
import {hrefFor} from '../lib/route';

type Format = {filename:string;columns:string[];rows:string[][];total:number};
type Preview = {solution_id:number;project_id:number;version_no:number;project_version:number;unit:string;formats:Record<string,Format>};

export default function Export({project,onError}:{project:Project;onError:(e:unknown)=>void}) {
  const [preview,setPreview] = useState<Preview|null>(null);
  const [kind,setKind] = useState('solution');
  const [reviewLink,setReviewLink] = useState('');
  const [downloading,setDownloading] = useState(false);
  useEffect(()=>{void api<Preview>(`/projects/${project.id}/export/preview`).then(setPreview).catch(onError);},[project.id,project.version]);
  const table = preview?.formats[kind];
  async function download(event: MouseEvent<HTMLAnchorElement>, format: string) {
    if (format === 'summary' || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (downloading) return;
    setDownloading(true);
    setReviewLink('');
    try {
      const response = await fetch(event.currentTarget.href);
      if (response.status === 401) window.dispatchEvent(new Event('dispatch-session-expired'));
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.message || '下载失败，请重试');
      }
      const file = URL.createObjectURL(await response.blob());
      const anchor = document.createElement('a');
      const filename = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      anchor.href = file;
      anchor.download = filename ? decodeURIComponent(filename) : format === 'all' ? 'Solution.zip' : 'Solution.csv';
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(file), 30_000);
      const reviewId = response.headers.get('X-Dispatch-Engine-Review');
      if (reviewId) setReviewLink(hrefFor({project: project.id, view: 'export', reviewId}));
    } catch (error) {
      onError(error);
    } finally {
      setDownloading(false);
    }
  }
  return <section className="export-page">
    <p>UTF-8 无 BOM · CRLF · 31 列固定契约 · 距离 km、时间分钟。</p>
    {preview&&<p className="export-version" data-solution-id={preview.solution_id} data-version-no={preview.version_no}>
      项目 #{preview.project_id} · 方案 #{preview.solution_id} · 第 {preview.version_no} 版 · 输入版本 {preview.project_version}（两份 CSV 均来自此版本）
    </p>}
    <div className="actions">
      <label>预览<select value={kind} onChange={e=>setKind(e.target.value)}><option value="solution">solution</option><option value="summary">summary</option></select></label>
      {['solution','summary','all'].map(format=><a className="download-link" key={format} href={`/api/projects/${project.id}/export/${format}`} download
        onClick={event => void download(event, format)}>
        下载 {format==='all'?'两份 CSV (ZIP)':format+'.csv'}
      </a>)}
    </div>
    {reviewLink && <p><a className="download-link" href={reviewLink} target="_blank" rel="noopener">评审本次 Solution（选填）</a></p>}
    {table?<><p>{table.filename} · {table.total} 行 · 前 5 行预览</p>
      <details><summary>冻结列配置（{table.columns.length} 列）</summary><ol>{table.columns.map(column=><li key={column}>{column}</li>)}</ol></details>
      <div className="table-scroll"><table><thead><tr>{table.columns.map(column=><th key={column}>{column}</th>)}</tr></thead><tbody>{table.rows.map((row,index)=><tr key={index}>{row.map((cell,column)=><td key={column}>{cell}</td>)}</tr>)}</tbody></table></div>
    </>:<ViewState kind="loading">正在校验并载入导出预览…</ViewState>}
  </section>;
}
