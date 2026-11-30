import TacModelSettings from '../components/TacModelSettings';
import DriverAddressBook from '../components/DriverAddressBook';
import './settings-swiss.css';
import {useEffect, useState, type FormEvent} from 'react';
import {api} from '../api';
import {LOCAL_ENGINE_NAME, type EngineCatalog} from '../branding';
import type {Project} from '../types';
import ViewState from '../components/ViewState';

type Values = Record<string, string | number | boolean>;
const groups: [string, string[]][] = [
  ['优化偏好', ['optimization_preference', 'auto_balance', 'avoid_tolls', 'use_traffic']],
  ['时间', ['tw_mode', 'fixed_departure', 'strict_start', 'stop_lateness_penalty', 'driver_lateness_penalty']],
  ['导入默认值', ['default_duration_min', 'default_load', 'placeholder_driver_pattern']],
  ['显示单位', ['distance_unit', 'time_unit']],
  ['地图', ['map_provider', 'map_key', 'tile_url', 'tile_attribution', 'road_factor']],
  ['导出', ['export_prefix', 'include_custom_columns']],
  ['语言', ['language']],
];
const labels: Record<string, string> = {
  optimization_preference: '优化偏好', auto_balance: '工时均衡', avoid_tolls: '避开收费道路', use_traffic: '实时路况',
  tw_mode: '时间窗', fixed_departure: '固定发车时间', strict_start: '严格班次开始', stop_lateness_penalty: '停点迟到惩罚',
  driver_lateness_penalty: '超班次惩罚', default_duration_min: '缺省服务时长（分钟）', default_load: '缺省货量',
  distance_unit: '距离单位', time_unit: '时长单位', map_provider: '地图', map_key: '可选地图密钥', road_factor: '道路距离系数',
  export_prefix: '文件名前缀', include_custom_columns: '含自定义列（默认 31 列）', language: '界面语言',
  tile_url: '自定义瓦片地址', tile_attribution: '瓦片版权信息',
  placeholder_driver_pattern: '占位司机名称匹配',
};
const choices: Record<string, [string,string][]> = {
  optimization_preference: [['balanced','均衡'],['distance','最短距离'],['time','最短时间']],
  tw_mode: [['soft','软时间窗'],['hard','硬时间窗']], distance_unit: [['km','km'],['mi','mi']],
  time_unit: [['min','分钟'],['h','小时']], map_provider: [['osm','OpenStreetMap'],['custom','自定义瓦片']],
  language: [['zh','中文'],['en','English']],
};

export default function Settings({project, changed, onError, engines, engineStatusUnavailable}: {
  project:Project; changed:()=>Promise<void>; onError:(error:unknown)=>void;
  engines?:EngineCatalog; engineStatusUnavailable:boolean;
}) {
  const [values,setValues] = useState<Values | null>(null);
  const [version,setVersion] = useState(project.version);
  const [disabled,setDisabled] = useState('');
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const [depot,setDepot] = useState({lat:'',lng:''});
  const [depotMessage,setDepotMessage] = useState('');
  useEffect(() => {
    setDepot({lat: String(project.depot_lat ?? ''), lng: String(project.depot_lng ?? '')});
  }, [project.id, project.depot_lat, project.depot_lng]);
  useEffect(() => setVersion(project.version), [project.id, project.version]);
  useEffect(() => {
    api<{settings:Values;version:number;disabled_reason:string}>(`/projects/${project.id}/settings`).then(result => {
      setValues(result.settings);
      setVersion(result.version);
      setDisabled(result.disabled_reason);
    }).catch(onError);
  }, [project.id]);
  async function patchDepot(version: number) {
    return api<Project>(`/projects/${project.id}`, 'PATCH', {
      depot_lat: depot.lat === '' ? null : Number(depot.lat),
      depot_lng: depot.lng === '' ? null : Number(depot.lng),
    }, version);
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    let depotSaved = false;
    try {
      let currentVersion = version;
      const depotChanged = (depot.lat === '' ? null : Number(depot.lat)) !== (project.depot_lat ?? null)
        || (depot.lng === '' ? null : Number(depot.lng)) !== (project.depot_lng ?? null);
      if (depotChanged) {
        const saved = await patchDepot(currentVersion);
        currentVersion = saved.version;
        depotSaved = true;
        setDepotMessage('项目仓库已保存');
      }
      const result = await api<{version:number}>(`/projects/${project.id}/settings`, 'PATCH', values, currentVersion);
      setVersion(result.version);
      localStorage.setItem('chrisdispatch.language', String(values?.language ?? 'zh'));
      window.dispatchEvent(new Event('dispatch-language'));
      setMessage('已保存，优化设置需重新优化后生效；导入默认值不改历史订单');
      await changed();
    } catch (error) {
      if (depotSaved) setDepotMessage('项目仓库已保存，优化设置保存失败');
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  async function saveDepot() {
    setBusy(true);
    setDepotMessage('');
    try {
      const result = await patchDepot(version);
      setVersion(result.version);
      setDepotMessage('项目仓库已保存');
      await changed();
    } catch (error) {
      setDepotMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }
  if (!values) return <ViewState kind="loading">加载设置…</ViewState>;
  return <div className="settings-page"><form onSubmit={save} className="settings-form settings-swiss">
    <h1>{values.language === 'en' ? 'Settings' : '设置'}</h1>
    {disabled && <p role="status">SETTINGS_CANNOT_BE_CHANGED：求解中或方案已派单，设置不可更改</p>}
    <fieldset><legend>路线引擎</legend>
      {engines ? <>
        <p>当前圈选引擎 <strong>{engines.local.name} {engines.local.version}</strong></p>
        {engines.releases.map(release => <p key={release.version}>
          {release.version} · {release.summary}{release.version === engines.local.version ? '（当前）' : '（可切换）'}
        </p>)}
        <p>整项目重新优化 {engines.global.name} {engines.global.version}</p>
        <p>路网 {engines.road.name} · {engines.road.configured ? '已配置' : '未配置'}</p>
      </> : <p>{LOCAL_ENGINE_NAME} · {engineStatusUnavailable ? '运行版本暂不可用' : '正在读取运行版本…'}</p>}
      <p>距离与 ETA 优先使用 OSRM 路网。路网不可用时使用几何估算，方案底栏会显示实际计算来源。</p>
    </fieldset>
    <fieldset disabled={busy || Boolean(disabled)}><legend>项目仓库</legend>
      <p>司机未填写发车位置时使用项目仓库。可同时填写经纬度，或同时留空。</p>
      <label>仓库纬度<input type="number" min="-90" max="90" step="any" value={depot.lat}
        onChange={e => setDepot({...depot,lat:e.target.value})}/></label>
      <label>仓库经度<input type="number" min="-180" max="180" step="any" value={depot.lng}
        onChange={e => setDepot({...depot,lng:e.target.value})}/></label>
      <button type="button" onClick={() => void saveDepot()}>保存仓库</button>
      {depotMessage && <p role="status">{depotMessage}</p>}
    </fieldset>
    {groups.map(([title, fields]) => <fieldset key={title} disabled={busy || Boolean(disabled)}><legend>{title}</legend>
      {fields.map(key => <label key={key}>{values.language === 'en' ? key.replaceAll('_',' ') : labels[key]}
        {choices[key] ? <select value={String(values[key])} onChange={e => setValues({...values,[key]:e.target.value})}>{choices[key].map(([value,label]) => <option value={value} key={value}>{label}</option>)}</select> :
          typeof values[key] === 'boolean' ? <input type="checkbox" disabled={key === 'include_custom_columns'} checked={Boolean(values[key])} onChange={e => setValues({...values,[key]:e.target.checked})}/> :
          <input type={key === 'map_key' ? 'password' : typeof values[key] === 'number' ? 'number' : 'text'} step="any" value={String(values[key])} onChange={e => setValues({...values,[key]:typeof values[key] === 'number' ? Number(e.target.value) : e.target.value})}/>}
        {['avoid_tolls','use_traffic'].includes(key) && <small>当前数据源不支持，暂不生效</small>}
        {key === 'road_factor' && <small>几何模型估计值，非路网距离。修改后需重新优化。</small>}
        {key === 'placeholder_driver_pattern' && <small>导入时按正则匹配，留空关闭。ADR-021：「挂单号」一律按普通车辆，不受此匹配影响。</small>}
        {key === 'include_custom_columns' && <small>导出契约冻结，固定包含 31 列</small>}
      </label>)}
    </fieldset>)}
    <button className="primary" disabled={busy || Boolean(disabled)}>{values.language === 'en' ? 'Save' : '保存设置'}</button>
    {message && <p role="status">{message}</p>}
    <fieldset>
      <legend>数据与备份</legend>
      <p>每次求解前自动备份，保留最近 10 份。恢复前请关闭服务，按便携包内《快速上手》操作。</p>
      <a className="download-link" href="/api/maintenance/diagnostics" download>下载诊断包</a>
    </fieldset>
  </form>
  <DriverAddressBook/>
  <TacModelSettings onError={onError}/>
  </div>;
}
