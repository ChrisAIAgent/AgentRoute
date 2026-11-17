import { useEffect, useState } from 'react';
import { api, listAll } from '../api';
import { Driver, Project, hhmm } from '../types';

export default function Drivers({project,onError}: {project:Project;onError:(e:unknown)=>void}) {
  const [items,setItems]=useState<Driver[]>([]);
  useEffect(()=>{listAll<Driver>(`/projects/${project.id}/drivers`).then(setItems).catch(onError);},[project.id,project.version]);
  return <><table><thead><tr><th>Driver</th><th>Person</th><th>Trip</th><th>Plate</th><th>Phone</th><th>Capacity</th><th>Shift Start</th><th>Shift End</th><th>Start Address</th></tr></thead><tbody>{items.map(d=><tr key={d.id}><td>{d.name}</td><td>{d.person_key}</td><td>{d.trip_seq}</td><td>{d.plate}</td><td>{d.phone}</td><td>{d.capacity===0?'不限':d.capacity}</td><td>{hhmm(d.shift_start)}</td><td>{hhmm(d.shift_end)}</td><td>{d.start_address}</td></tr>)}</tbody></table><p>{items.length} 趟次</p></>;
}
