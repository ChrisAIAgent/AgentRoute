import {CSSProperties,ReactNode,useCallback,useMemo} from 'react';
import {useDraggable,useDroppable} from '@dnd-kit/core';
import type {DropTarget} from '../lib/drag';
import './drag-feedback.css';
const EMPTY_ATTRIBUTES={};

export function DropZone({id,target,className='',style,children}:{id:string;target:DropTarget;className?:string;style?:CSSProperties;children:ReactNode}){
  const {setNodeRef,isOver}=useDroppable({id,data:target});
  return <div ref={setNodeRef} data-drop-id={id} className={`${className} ${isOver?'drop-over':''}`} style={style}>{children}</div>;
}

export function DragVisit({id,visitId,target,className='',style,title,selected,inGroup=false,disabled=false,onSelect,children,attributes:extra=EMPTY_ATTRIBUTES}:{id:string;visitId:number;target?:DropTarget;className?:string;style?:CSSProperties;title?:string;selected?:boolean;inGroup?:boolean;disabled?:boolean;onSelect:(id:number,shift?:boolean,toggle?:boolean)=>void;children:ReactNode;attributes?:Record<string,string|number|null>}){
  const drag=useDraggable({id,data:{visitId},disabled});
  const drop=useDroppable({id:`target-${id}`,data:target,disabled:!target});
  const setNodeRef=useCallback((node:HTMLDivElement|null)=>{drag.setNodeRef(node);drop.setNodeRef(node);},[drag.setNodeRef,drop.setNodeRef]);
  return useMemo(()=><div ref={setNodeRef} {...drag.listeners} {...drag.attributes} {...extra} data-drop-id={target?`target-${id}`:undefined} title={title} onClick={event=>onSelect(visitId,event.shiftKey,event.ctrlKey||event.metaKey)}
    className={`${className} ${drag.isDragging?'drag-source':''} ${inGroup&&!drag.isDragging?'drag-group':''} ${drop.isOver?'drop-over':''} ${selected?'visit-selected':''}`} style={style}>{children}</div>,[setNodeRef,drag.listeners,drag.attributes,extra,target,id,title,onSelect,visitId,className,drag.isDragging,inGroup,drop.isOver,selected,style,children]);
}
