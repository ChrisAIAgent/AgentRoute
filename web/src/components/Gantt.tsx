import {memo,useMemo} from 'react';
import { Solution } from '../types';
import { hhmm } from '../lib/time';
import {displayDistance} from '../lib/units';
import {useHorizontalViewport} from '../hooks/useHorizontalViewport';
import {DragVisit,DropZone} from './DragParts';

const SCALE = 3, MIN_WIDTH = 44, LANE_HEIGHT = 38, BLOCK_TOP = 30;

export default memo(function Gantt({solution,expanded,selected,onSelect,busy,distanceUnit='km'}:{solution:Solution;expanded:boolean;selected:Set<number>;onSelect:(id:number)=>void;busy:boolean;distanceUnit?:string}) {
  const {start_min,end_min,ticks}=solution.timeline;
  const width=(end_min-start_min)*SCALE+MIN_WIDTH;
  const viewport=useHorizontalViewport();
  const lower=Math.max(0,viewport.left-viewport.width),upper=viewport.left+2*viewport.width;
  const layouts=useMemo(()=>solution.drivers.map(d=>{
    const laneEnds:number[]=[];
    const blocks=d.steps.filter(s=>s.visit_id!=null).map(s=>{
      const left=((s.start_min??s.arrival_min)-start_min)*SCALE;
      const naturalWidth=s.duration_min*SCALE, blockWidth=Math.max(MIN_WIDTH,naturalWidth);
      let lane=laneEnds.findIndex(end=>end+4<=left);
      if(lane<0)lane=laneEnds.length;
      laneEnds[lane]=left+blockWidth;
      return {s,left,blockWidth,lane,compact:naturalWidth<100};
    });
    return {d,blocks,height:BLOCK_TOP+Math.max(1,laneEnds.length)*LANE_HEIGHT+22};
  }),[solution,start_min]);
  const visible=(left:number,length=1)=>left+length>=lower&&left<=upper;
  return <div ref={viewport.ref} className={`gantt-scroll ${expanded?'expanded':''}`}><div className="gantt" style={{width:220+width}}>
    <div className="gantt-axis"><div className="driver-heading">Driver · Capacity</div><div className="time-heading" style={{width}}>{ticks.filter(t=>visible((t-start_min)*SCALE)).map(t=><span key={t} className={t%60===0?'hour':''} style={{left:(t-start_min)*SCALE}}>{hhmm(t)}</span>)}</div></div>
    {layouts.map(({d,blocks,height},i)=>{
      const over=solution.warnings.some(w=>w.code==='OVER_CAPACITY'&&w.driver_id===d.id);
      const overtime=solution.warnings.some(w=>w.code==='OVERTIME'&&w.driver_id===d.id);
      const loadPercent=d.capacity?d.total_load/d.capacity*100:0;
      const end=d.shift_end+(d.shift_end<d.shift_start?1440:0);
      const timePercent=(d.steps.at(-1)!.arrival_min-d.steps[0].arrival_min)/Math.max(1,end-d.shift_start)*100;
      return <div key={d.id} className={`gantt-row driver-${i%12+1}`} data-driver-id={d.id} style={{height}}>
        <div className={`gantt-driver ${over?'over-capacity':''}`}><strong>{d.name}</strong><small>{d.number_of_stops} stops · {d.total_load} / {d.capacity||'不限'}</small><div className="capacity-values"><span className={loadPercent>100?'danger':''}>{loadPercent.toFixed(1)}%</span> / <span className={timePercent>100?'danger':''}>{timePercent.toFixed(1)}%</span></div><div className="capacity-bar"><span style={{width:`${Math.min(100,loadPercent)}%`}}/></div>{overtime&&<small className="danger">OVERTIME</small>}</div>
        <DropZone id={`row-${d.id}`} target={{kind:'row',driverId:d.id}} className="gantt-track" style={{width,height}}>
          <div className="sequence-ruler" aria-label={`${d.name} 车内序号`}>{blocks.filter(b=>visible(b.left,b.blockWidth)).map(({s,left})=><span key={s.id} style={{left}}>{s.stop_number}</span>)}</div>
          {ticks.filter(t=>visible((t-start_min)*SCALE)).map(t=><div className="tick-line" key={t} style={{left:(t-start_min)*SCALE}}/>)}
          <div className="time-window-layer" aria-hidden="true">{blocks.map(({s})=>s.visit?.tw_start!=null&&s.visit.tw_end!=null&&visible((s.visit.tw_start-start_min)*SCALE,(s.visit.tw_end-s.visit.tw_start)*SCALE)&&<div key={s.id} className="time-window" style={{left:(s.visit.tw_start-start_min)*SCALE,width:(s.visit.tw_end-s.visit.tw_start)*SCALE}}/>)}</div>
          <div className="distance-layer" aria-hidden="true">{d.steps.map((s,index)=>{
            const previous=d.steps[index-1];
            if(!previous||s.distance_m==null||s.distance_m<=0)return null;
            const from=previous.finish_min??previous.arrival_min;
            const left=(from-start_min)*SCALE,length=Math.max(0,(s.arrival_min-from)*SCALE);
            if(!visible(left,length))return null;
            return <div key={s.id} className="drive-segment" style={{left,width:length}}><small style={{left:length/2}}>{displayDistance(s.distance_km??0,distanceUnit)}</small></div>;
          })}</div>
          {d.steps.filter(s=>s.visit_id==null&&visible(((s.start_min??s.arrival_min)-start_min)*SCALE)).map(s=><span key={s.id} className="depot" style={{left:((s.start_min??s.arrival_min)-start_min)*SCALE,top:height-18}} title={`${s.stop_number}: ${hhmm(s.arrival_min)}`}>{s.stop_number}</span>)}
          {blocks.filter(b=>visible(b.left,b.blockWidth)).map(({s,left,blockWidth,lane,compact})=><DragVisit key={s.id} id={`gantt-${s.visit_id}`} visitId={s.visit_id!} target={{kind:'block',driverId:d.id,visitId:s.visit_id!}} className={`gantt-block${compact?' compact':''} ${solution.warnings.some(w=>w.code==='LATE'&&w.visit_id===s.visit_id)?'late':''}`} selected={selected.has(s.visit_id!)} disabled={busy} onSelect={onSelect} attributes={{'data-step-id':s.id,'data-visit-id':s.visit_id,'data-arrival-min':s.arrival_min,'data-start-min':s.start_min,'data-finish-min':s.finish_min}} style={{left,width:blockWidth,top:BLOCK_TOP+lane*LANE_HEIGHT}} title={`${s.visit?.name} · 到达 ${hhmm(s.arrival_min)} · ${hhmm(s.start_min)}–${hhmm(s.finish_min)} · 时间窗 ${s.visit?.tw_start==null?'不限':hhmm(s.visit.tw_start)}–${s.visit?.tw_end==null?'不限':hhmm(s.visit.tw_end)} · 货量 ${s.load}`}>
            <strong>{s.stop_number}{!compact&&` ${s.visit?.name}`}</strong>{!compact&&<small>{hhmm(s.finish_min)} · {s.load}</small>}
          </DragVisit>)}
        </DropZone>
      </div>;
    })}
  </div></div>;
});
