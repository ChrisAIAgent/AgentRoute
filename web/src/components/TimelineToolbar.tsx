import { Undo2, Redo2, ChevronsUp, ChevronsDown, Download } from 'lucide-react';

export default function TimelineToolbar({expanded,setExpanded}:{expanded:boolean;setExpanded:(v:boolean)=>void}){
  return <div className="timeline-toolbar"><div><strong>Plan</strong><button disabled title="阶段 4 提供 CSV 导出"><Download size={16}/> Download</button></div><div><button disabled><Undo2 size={16}/> Undo</button><button disabled>Undo all</button><button disabled>Redo <Redo2 size={16}/></button></div><div><button disabled={expanded} onClick={()=>setExpanded(true)} aria-label="Expand"><ChevronsUp size={16}/></button><button disabled={!expanded} onClick={()=>setExpanded(false)} aria-label="Collapse"><ChevronsDown size={16}/></button></div></div>;
}
