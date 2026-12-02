import { useState } from 'react';
import { Preview } from '../types';

const fieldNames: Record<string,string> = {start_address:'发车地址', end_address:'回仓地址'};

export default function ValidationReport({preview}: { preview: Preview }) {
  const [filter,setFilter] = useState('all');
  return <div className="report"><h2>校验报告</h2><p>{preview.done} 行 · <span className={preview.blockers ? 'danger' : ''}>{preview.blockers} 阻断</span> · {preview.warnings} 警告</p><label>显示 <select value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">全部</option><option value="blocker">阻断</option><option value="warning">警告</option></select></label>
    {preview.issues.length ? <table><thead><tr><th>原始行号</th><th>级别</th><th>字段</th><th>原因与下一步</th></tr></thead><tbody>{preview.issues.filter(i=>filter==='all'||i.level===filter).map((issue,index)=><tr key={index}><td>{issue.row}</td><td className={issue.level==='blocker'?'danger':''}>{issue.level==='blocker'?'阻断':issue.level==='info'?'说明':'警告'}</td><td>{fieldNames[issue.field] ?? issue.field}</td><td>{issue.message}</td></tr>)}</tbody></table> : <p>校验通过，可以确认入库。</p>}
  </div>;
}
