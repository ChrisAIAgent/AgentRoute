import {useEffect, useState, type FormEvent} from 'react';
import {api} from '../api';
import type {DriverAddressReport} from '../types';

interface LocationInput {city: string; name: string; lat: number; lng: number}
interface Location extends LocationInput {id: number; addresses: string[]; version: number}
export type AddressBinding = {addresses: string[]} & ({location_id: number} | {new_location: LocationInput});

const endpoint = '/driver-addresses';

function locationInput(form: FormData): LocationInput {
  return {city: String(form.get('city')).trim(), name: String(form.get('name')).trim(),
    lat: Number(form.get('lat')), lng: Number(form.get('lng'))};
}

function LocationInputs({location}: {location?: Location}) {
  return <>
    <label>城市<input name="city" required maxLength={100} defaultValue={location?.city}/></label>
    <label>地点名称<input name="name" required maxLength={200} defaultValue={location?.name}/></label>
    <label>纬度<input name="lat" required type="number" step="any" min="-90" max="90" defaultValue={location?.lat}/></label>
    <label>经度<input name="lng" required type="number" step="any" min="-180" max="180" defaultValue={location?.lng}/></label>
  </>;
}

export function ImportAddressReview({report, disabled, confirm}: {
  report: DriverAddressReport; disabled: boolean; confirm: (data: AddressBinding) => Promise<void>;
}) {
  const [locations, setLocations] = useState<Location[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [target, setTarget] = useState('');
  const [message, setMessage] = useState('');
  const hasPending = Boolean(report.pending.length);
  useEffect(() => {
    if (hasPending) api<Location[]>(endpoint).then(setLocations)
      .catch(error => setMessage(error instanceof Error ? error.message : String(error)));
  }, [hasPending, report.matched]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const info = target === 'new' ? {new_location: locationInput(new FormData(event.currentTarget))}
      : {location_id: Number(target)};
    setMessage('');
    try {
      await confirm({addresses: selected, ...info});
      setSelected([]);
      setTarget('');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  if (!hasPending && !report.matched) return null;
  return <section className="report" aria-label="司机起终点">
    <h2>司机起终点</h2>
    {report.matched > 0 && <p role="status">已从地址档案补齐 {report.matched} 个起终点。</p>}
    {hasPending && <form onSubmit={save}>
      <fieldset disabled={disabled}><legend>{report.pending.length} 个地址待确认</legend>
        <p>选中属于同一地点的地址并保存。后续导入会直接复用这次确认的坐标。</p>
        {report.pending.length > 1 && <button type="button"
          onClick={() => setSelected(report.pending.map(item => item.address))}>全选待确认地址</button>}
        <ul>{report.pending.map(item => <li key={item.address}>
          <label><input type="checkbox" checked={selected.includes(item.address)}
            onChange={e => setSelected(e.target.checked ? [...selected, item.address]
              : selected.filter(address => address !== item.address))}/>
          {item.address}（发车 {item.start} · 回仓 {item.end}）</label>
        </li>)}</ul>
        <label>绑定地点<select required value={target} onChange={e => setTarget(e.target.value)}>
          <option value="">请选择</option><option value="new">新建地点档案</option>
          {locations.map(location => <option key={location.id} value={location.id}>{location.city} · {location.name}</option>)}
        </select></label>
        {target === 'new' && <LocationInputs/>}
        <button type="submit" disabled={!selected.length || !target}>确认地址并保存</button>
      </fieldset>
    </form>}
    {message && <p className="danger" role="alert">{message}</p>}
  </section>;
}

export default function DriverAddressBook() {
  const [locations, setLocations] = useState<Location[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const load = () => api<Location[]>(endpoint).then(setLocations);
  useEffect(() => {
    void load().catch(error => setMessage(error instanceof Error ? error.message : String(error)));
  }, []);
  const location = locations.find(item => item.id === selected);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!location) return;
    const form = new FormData(event.currentTarget);
    const addresses = String(form.get('addresses')).split(/\r?\n/).map(address => address.trim()).filter(Boolean);
    setBusy(true);
    setMessage('');
    try {
      await api(`${endpoint}/${location.id}`, 'PUT', {...locationInput(form), addresses, version: location.version});
      await load();
      setMessage('地址档案已保存');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  return <section className="settings-form settings-swiss" aria-label="司机地址档案">
    <h2>司机地址档案</h2>
    <p>已确认的地址供各项目未来的司机表导入使用。首次绑定请到司机表导入预览。</p>
    {locations.length > 0 && <label>选择地点<select value={selected ?? ''} disabled={busy}
      onChange={e => {setSelected(e.target.value ? Number(e.target.value) : null); setMessage('');}}>
      <option value="">请选择</option>
      {locations.map(location => <option key={location.id} value={location.id}>{location.city} · {location.name}</option>)}
    </select></label>}
    {location && <form onSubmit={save} key={`${location.id}:${location.version}`}>
      <fieldset disabled={busy}><legend>编辑地点</legend>
        <LocationInputs location={location}/>
        <label>已确认地址（每行一个）<textarea name="addresses" required rows={4}
          defaultValue={location.addresses.join('\n')}/></label>
        <button type="submit">保存地址档案</button>
      </fieldset>
    </form>}
    {message && <p role="status">{message}</p>}
  </section>;
}
