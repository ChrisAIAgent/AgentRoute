import {useState} from 'react';
import {api} from '../api';
import type {GeoPoint} from '../lib/map/geometry';
import {inside} from '../lib/map/geometry';

type Rough = {id:number; points:GeoPoint[]};
type Row = Rough & {driver:string; plate:string; departure:string; load:string; stops:string};
type Entry = {route_no:number; driver_name:string; plate:string; departure:string; estimated_load:number;
  estimated_stop_count?:number; geometry:{type:string; coordinates:number[][][]}};
type Draft = {regions:Entry[]; issues?:string[]};

async function imageData(file:File) {
  if (!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size>6*1024*1024) throw Error('请选择 6 MB 以内的 PNG、JPEG 或 WebP 图片');
  return new Promise<string>((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result)); reader.onerror=()=>reject(Error('图片读取失败'));
    reader.readAsDataURL(file);
  });
}

export default function PlanningIntake({rough,stops,onDraft}:{rough:Rough[];stops?:GeoPoint[];onDraft:(rows:Row[])=>void | false}) {
  const [map,setMap]=useState<File>(), [driver,setDriver]=useState<File>();
  const [busy,setBusy]=useState(false), [notice,setNotice]=useState('');
  function review(draft:Draft) {
    if(!Array.isArray(draft.regions)||!draft.regions.length) throw Error(draft.issues?.join('；') || '草案缺少分区');
    const ids=new Set<number>();
    const rows=draft.regions.map(r=>{
      const ring=r.geometry?.coordinates?.[0];
      if(!Number.isSafeInteger(r.route_no)||r.route_no<0||ids.has(r.route_no)||!r.driver_name?.trim()||
        typeof r.plate!=='string'||!/^([01]\d|2[0-3]):[0-5]\d$/.test(r.departure)||
        !Number.isSafeInteger(r.estimated_load)||r.estimated_load<0||r.geometry.type!=='Polygon'||
        !ring||ring.length<4||!ring.every(pair=>Array.isArray(pair)&&pair.length===2&&pair.every(Number.isFinite)&&Math.abs(pair[0])<=180&&Math.abs(pair[1])<=90)||
        String(ring[0])!==String(ring[ring.length-1])||new Set(ring.map(String)).size<3) throw Error('请核对路线号、司机、出发时间、参考货量和多边形坐标');
      ids.add(r.route_no);
      const points=ring.slice(0,-1).map(([lng,lat])=>({lng,lat}));
      return {id:r.route_no,points,driver:r.driver_name,plate:r.plate,departure:r.departure,load:String(r.estimated_load),
        stops:stops?String(stops.filter(s=>inside(s,points)).length):String(r.estimated_stop_count??'')};
    });
    if(onDraft(rows)===false) return;
    setNotice([ '已载入独立待审草案。', ...(draft.issues??[]) ].join(' '));
  }
  async function generate(download:boolean) {
    setBusy(true);setNotice('');
    try {
      if(!driver||(!map&&!rough.length)) throw Error('请选择司机分配图，并提供区域图或快速规划粗圈');
      const payload={driver_image:await imageData(driver),map_image:map?await imageData(map):null,rough,stops:stops??[]};
      if(download){
        const packet={...payload,instruction:'按路线编号匹配两图，生成待人工审核的蒙特利尔分区。输出 JSON，使用下列结构；每区一个闭合的经纬度多边形。不确定之处列入 issues。',output_schema:{regions:[{route_no:'integer',driver_name:'string',plate:'string',departure:'HH:mm',estimated_load:'integer',geometry:{type:'Polygon',coordinates:'[[[lng,lat],...]]'}}],issues:['string']}};
        const url=URL.createObjectURL(new Blob([JSON.stringify(packet)],{type:'application/json'}));
        const a=document.createElement('a');a.href=url;a.download='planning-input.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
      }else review(await api<Draft>('/planning/generate-draft','POST',payload));
    } catch(e){setNotice((e instanceof Error?e.message:'材料处理失败') + ' 可使用下载材料包与导入草案。');} finally{setBusy(false);}
  }
  return <fieldset disabled={busy} className="lab-document-bar"><legend>Agent 分区草案</legend>
    <label>区域图<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setMap(e.target.files?.[0])}/></label>
    <label>司机分配图<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setDriver(e.target.files?.[0])}/></label>
    <button onClick={()=>void generate(false)}>{busy?'正在处理材料…':'生成待审草案'}</button>
    <button onClick={()=>void generate(true)}>下载 Agent 材料包</button>
    <label>导入 Agent 草案<input type="file" accept=".json" onChange={async e=>{const file=e.target.files?.[0];e.target.value='';if(file)try{review(JSON.parse(await file.text()));}catch(error){setNotice(String(error));}}}/></label>
    {notice&&<p role="status">{notice}</p>}
  </fieldset>;
}
