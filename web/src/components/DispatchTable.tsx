import {useEffect,useState} from 'react';
import {api} from '../api';
import type {Project,Solution} from '../types';

type Row = {driver_id:number;name:string;stops:number;status:string;phone:string|null;updated_at:string|null};
type Response = {items:Row[];version:number};

export default function DispatchTable({project,solution,changed,onError,onSwap}:{project:Project;solution:Solution;changed:()=>Promise<void>;onError:(e:unknown)=>void;onSwap:(a:number,b:number)=>Promise<void>}) {
  const [data,setData] = useState<Response|null>(null);
  const [busy,setBusy] = useState(false);
  const [a,setA] = useState(solution.drivers[0]?.id??0);
  const [b,setB] = useState(solution.drivers[1]?.id??0);
  useEffect(()=>{void api<Response>(`/projects/${project.id}/dispatch`).then(setData).catch(onError);},[project.id,project.version,solution.id]);
  async function change(row:Row,status:string) {
    if(!data)return;
    setBusy(true);
    try {
      setData(await api<Response>(`/drivers/${row.driver_id}/dispatch`,'PATCH',{status},data.version));
      await changed();
    } catch(error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  return <section className="dispatch-table">
    <table><thead><tr><th>Driver</th><th>Stops</th><th>Dispatch status</th><th>Phone</th><th>Last updated</th></tr></thead>
      <tbody>{data?.items.map(row=><tr key={row.driver_id}>
        <td>{row.name}</td><td>{row.stops}</td>
        <td><select aria-label={`${row.name} Dispatch status`} value={row.status} disabled={busy} onChange={e=>void change(row,e.target.value)}>
          <option value="WAITING_FOR_DISPATCH">WAITING_FOR_DISPATCH</option><option value="DISPATCHED">DISPATCHED</option>
        </select></td><td>{row.phone||'—'}</td><td>{row.updated_at?new Date(row.updated_at).toLocaleString():'—'}</td>
      </tr>)}</tbody>
    </table>
    <div className="actions">
      <label>路线 A<select aria-label="路线 A" value={a} onChange={e=>setA(Number(e.target.value))}>{solution.drivers.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <label>路线 B<select aria-label="路线 B" value={b} onChange={e=>setB(Number(e.target.value))}>{solution.drivers.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <button disabled={busy||a===b||project.read_only} onClick={()=>{setBusy(true);void onSwap(a,b).finally(()=>setBusy(false));}}>交换整条路线</button>
    </div>
    <p>派单仅记录本地状态，不发送短信或司机通知。</p>
  </section>;
}
