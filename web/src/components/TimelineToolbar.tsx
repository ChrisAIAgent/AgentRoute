import type {ReactNode} from 'react';
import { Undo2, Redo2, ChevronsUp, ChevronsDown, Download } from 'lucide-react';

interface Props {
  tabs?:ReactNode;expanded:boolean;setExpanded:(v:boolean)=>void;onExport?:()=>void;
  online?:string[];
  showDistance?:boolean;onShowDistance?:(value:boolean)=>void;
}

interface HistoryProps {
  personal?:boolean;
  activity?:ReactNode;
  canUndo?:boolean;canRedo?:boolean;canRevert?:boolean;busy:boolean;
  act:(action:'undo'|'redo'|'revert-to-solved')=>void;
}

export function PlanHistory({canUndo,canRedo,canRevert,busy,act,activity,personal=false}:HistoryProps){
  return <div className="plan-history" role="group" aria-label="方案历史">
    {activity}
    <button disabled={busy||!canUndo} title={personal?'撤销当前账号的上一次操作':'回退到上一版方案'} onClick={()=>act('undo')}><Undo2 size={14}/> Undo</button>
    {!personal&&<button disabled={busy||!canRevert} title="回退到首个求解方案" onClick={()=>act('revert-to-solved')}>Undo all</button>}
    <button disabled={busy||!canRedo} title={personal?'恢复当前账号的操作':'恢复到下一版方案'} onClick={()=>act('redo')}>Redo <Redo2 size={14}/></button>
  </div>;
}

export default function TimelineToolbar({tabs,expanded,setExpanded,onExport,showDistance=false,onShowDistance,online}:Props){
  return <div className="timeline-toolbar">
    <div className="toolbar-left">{tabs}<button onClick={onExport} title="下载冻结格式的派单 CSV"><Download size={14}/> Download</button></div>
    <div className="toolbar-right">{online&&<div className="plan-presence" tabIndex={0} aria-label={`在线 ${online.length} 人`}>
      <span className="plan-presence-dot" aria-hidden="true"/><span>在线 {online.length} 人</span>
      <ul className="plan-presence-list" aria-label="在线账号">{online.map(account=><li key={account}>{account}</li>)}</ul>
    </div>}<label className="toolbar-check" title="在行驶段上显示里程（默认关闭，里程始终在块 tooltip 与停点详情里）"><input type="checkbox" checked={showDistance} onChange={e=>onShowDistance?.(e.target.checked)}/>里程</label><button disabled={expanded} onClick={()=>setExpanded(true)} aria-label="Expand" title="展开甘特"><ChevronsUp size={14}/></button><button disabled={!expanded} onClick={()=>setExpanded(false)} aria-label="Collapse" title="收起甘特"><ChevronsDown size={14}/></button></div>
  </div>;
}
