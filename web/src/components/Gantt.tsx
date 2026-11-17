import { Solution } from '../types';

export default function Gantt({solution,expanded}:{solution:Solution;expanded:boolean}) {
  const {start_min,end_min,ticks}=solution.timeline;
  const scale=2, width=(end_min-start_min)*scale;
  return <div className={`gantt-scroll ${expanded?'expanded':''}`}><div className="gantt" style={{width:220+width}}>
    <div className="gantt-axis"><div className="driver-heading">Driver · Capacity</div><div className="time-heading" style={{width}}>{ticks.map(t=><span key={t} className={t%60===0?'hour':''} style={{left:(t-start_min)*scale}}>{t} min</span>)}</div></div>
    {solution.drivers.map((d,i)=><div key={d.id} className={`gantt-row driver-${i%12+1}`} data-driver-id={d.id}>
      <div className="gantt-driver"><strong>{d.name}</strong><small>{d.number_of_stops} stops · {d.total_load} / {d.capacity||'不限'}</small></div>
      <div className="gantt-track" style={{width}}>{ticks.map(t=><div className="tick-line" key={t} style={{left:(t-start_min)*scale}}/>)}
        {d.steps.map((s,index)=>{
          const previous=d.steps[index-1];
          const from=previous?.finish_min??previous?.arrival_min??s.arrival_min;
          const position=((s.start_min??s.arrival_min)-start_min)*scale;
          return <div key={s.id}>
            {previous&&s.distance_m!=null&&s.distance_m>0&&<div className="drive-segment" style={{left:(from-start_min)*scale,width:(s.arrival_min-from)*scale}} title={`${s.distance_km} km`}><small>{s.distance_km?.toFixed(1)} km</small></div>}
            {s.visit&&s.visit.tw_start!=null&&s.visit.tw_end!=null&&<div className="time-window" style={{left:(s.visit.tw_start-start_min)*scale,width:(s.visit.tw_end-s.visit.tw_start)*scale}}/>}
            {s.visit_id==null?<span className={`depot ${s.stop_number===999?'return':''}`} style={{left:position}} title={`${s.stop_number}: ${s.arrival_min} min`}>{s.stop_number}</span>:
              <div className="gantt-block" data-step-id={s.id} data-arrival-min={s.arrival_min} data-start-min={s.start_min} data-finish-min={s.finish_min} style={{left:position,width:s.duration_min*scale}} title={`${s.visit?.name} · ${s.start_min}–${s.finish_min} min · 时间窗 ${s.visit?.tw_start??'不限'}–${s.visit?.tw_end??'不限'}`}>
                <strong>{s.stop_number} {s.visit?.name}</strong><small>{s.finish_min} min · {s.load}</small>
              </div>}
          </div>;
        })}
      </div>
    </div>)}
  </div></div>;
}
