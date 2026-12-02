export type Point = readonly [number, number];
export type ReviewRoute = {
  driver: string;
  exported: {start: readonly [number|null, number|null]; end: readonly [number|null, number|null];
    stops: {lat: number|null; lng: number|null; position:number}[]};
};
const palette = ['#137b77','#bc5120','#285ac7','#9a468e','#555c1e','#385867'];

function point(lat:number|null, lng:number|null):Point|null {
  return lat != null && lng != null && Number.isFinite(lat) && Number.isFinite(lng) &&
    Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? [lat,lng] : null;
}

export function routeTopology(routes:ReviewRoute[]) {
  return routes.flatMap(route=>{
    const start = point(...route.exported.start), end = point(...route.exported.end);
    const stops = route.exported.stops.flatMap(stop=>{
      const coords = point(stop.lat,stop.lng);
      return coords ? [{coords,position:stop.position}] : [];
    });
    return stops.length ? [{driver:route.driver,start,end,stops,
      line:[start,...stops.map(stop=>stop.coords),end].filter((p):p is Point=>p!==null)}] : [];
  });
}

export function drawSnapshot(routes:ReviewRoute[], canvas:HTMLCanvasElement):Promise<Blob|null> {
  const topology = routeTopology(routes);
  if(!topology.length) return Promise.resolve(null);
  canvas.width = 1060;
  canvas.height = 700;
  const ctx = canvas.getContext('2d');
  if(!ctx) return Promise.resolve(null);
  const points = topology.flatMap(route=>route.line);
  const south = Math.min(...points.map(p=>p[0])), north = Math.max(...points.map(p=>p[0]));
  const west = Math.min(...points.map(p=>p[1])), east = Math.max(...points.map(p=>p[1]));
  const longitudeScale = Math.cos((north+south)/2*Math.PI/180);
  const scale = Math.min(950/Math.max(.001,(east-west)*longitudeScale), 515/Math.max(.001,north-south));
  const xy = ([lat,lng]:Point) => [530+(lng-(east+west)/2)*longitudeScale*scale,
    325+((north+south)/2-lat)*scale] as const;
  ctx.fillStyle='#edf4f3';
  ctx.fillRect(0,0,1060,700);
  ctx.fillStyle='#153539';
  ctx.font='600 17px system-ui';
  ctx.fillText('已导出站序 · 路线示意',25,32);
  topology.forEach((route,index)=>{
    const color=palette[index%palette.length];
    ctx.strokeStyle=color;
    ctx.fillStyle=color;
    ctx.lineWidth=2;
    ctx.beginPath();
    route.line.forEach((p,i)=>i ? ctx.lineTo(...xy(p)) : ctx.moveTo(...xy(p)));
    ctx.stroke();
    for(const p of [route.start,route.end]) if(p) {
      const [x,y]=xy(p);
      ctx.fillRect(x-5,y-5,10,10);
    }
    for(const stop of route.stops){
      const [x,y]=xy(stop.coords);
      ctx.fillStyle=color;
      ctx.beginPath();
      ctx.arc(x,y,9,0,Math.PI*2);
      ctx.fill();
      ctx.fillStyle='white';
      ctx.font='10px system-ui';
      ctx.textAlign='center';
      ctx.fillText(String(stop.position),x,y+3);
    }
    ctx.fillStyle=color;
    ctx.textAlign='left';
    ctx.font='12px system-ui';
    if(index<24) ctx.fillText(route.driver,25+(index%6)*171,620+Math.floor(index/6)*18,164);
  });
  return new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
}

export async function captureExportSnapshot(projectId:number, reviewId:string,
  http:typeof fetch=fetch,
  render:(routes:ReviewRoute[])=>Promise<Blob|null> = routes=>drawSnapshot(routes,document.createElement('canvas')),
  pause:(ms:number)=>Promise<unknown> = ms=>new Promise(resolve=>setTimeout(resolve,ms))) {
  try {
    for(const delay of [0,300,900]){
      if(delay) await pause(delay);
      const response = await http(`/api/projects/${projectId}/engine-reviews/${encodeURIComponent(reviewId)}`,
        {cache:'no-store'});
      if(response.status===404) continue;
      if(!response.ok) return;
      const {routes}=await response.json() as {routes:ReviewRoute[]};
      const image=await render(routes);
      if(!image || image.size>2*1024*1024) return;
      const form=new FormData();
      form.set('review_id',reviewId);
      form.set('file',image,'routes.png');
      await http(`/api/projects/${projectId}/shots`, {method:'POST',body:form});
      return;
    }
  } catch {
    // The download completes independently of optional audit evidence.
  }
}
