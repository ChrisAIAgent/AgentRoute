import './settings-swiss.css';
import {useEffect, useState, type FormEvent} from 'react';
import {ArrowLeft} from 'lucide-react';
import {api} from '../api';
import type {EngineCatalog} from '../branding';
import type {CityContext} from '../types';
import ViewState from '../components/ViewState';

type Values = Record<string, string | number | boolean>;
type Defaults = {
  version: number;
  depot_address: string;
  depot_lat: number | null;
  depot_lng: number | null;
  settings: Values;
};

const groups: [string, string[]][] = [
  ['导入默认值', ['default_duration_min', 'default_load', 'placeholder_driver_pattern']],
  ['底图与导出', ['plan_basemap', 'map_provider', 'tile_url', 'tile_attribution', 'export_prefix']],
  ['优化与时间窗', ['optimization_preference', 'auto_balance', 'tw_mode', 'fixed_departure', 'strict_start',
                    'stop_lateness_penalty', 'driver_lateness_penalty', 'road_factor']],
  ['显示单位', ['distance_unit', 'time_unit']],
];
const labels: Record<string, string> = {
  optimization_preference: '优化偏好', auto_balance: '工时均衡', avoid_tolls: '避开收费道路', use_traffic: '实时路况',
  tw_mode: '时间窗', fixed_departure: '固定发车时间', strict_start: '严格班次开始', stop_lateness_penalty: '停点迟到惩罚',
  driver_lateness_penalty: '超班次惩罚', default_duration_min: '缺省服务时长（分钟）', default_load: '缺省货量',
  distance_unit: '距离单位', time_unit: '时长单位', map_provider: '原图来源', map_key: '地图密钥',
  road_factor: '几何估算距离系数', plan_basemap: 'Plan 默认底图', tile_url: '自定义瓦片地址',
  tile_attribution: '瓦片版权信息', export_prefix: '导出文件名前缀', include_custom_columns: '导出自定义列（固定 31 列）',
  placeholder_driver_pattern: '占位司机名称规则', language: '城市界面语言',
};
const choices: Record<string, [string, string][]> = {
  optimization_preference: [['balanced','均衡'],['distance','最短距离'],['time','最短时间']],
  tw_mode: [['soft','软时间窗'],['hard','硬时间窗']], distance_unit: [['km','km'],['mi','mi']],
  time_unit: [['min','分钟'],['h','小时']], map_provider: [['osm','OpenStreetMap'],['custom','自定义瓦片']],
  plan_basemap: [['mtl','MTL 圈选配色'],['original','原图'],['bright','明亮'],['positron','浅灰']],
  language: [['zh','中文'],['en','English']],
};
const unavailable = ['avoid_tolls','use_traffic','map_key','language','include_custom_columns'];

function numberValue(value: string) {
  return value === '' ? null : Number(value);
}
export default function Settings({city, onBack, backToProject, engines, engineStatusUnavailable}: {
  city: CityContext; onBack:()=>void; backToProject:boolean; engines?:EngineCatalog; engineStatusUnavailable:boolean;
}) {
  const [values,setValues] = useState<Defaults|null>(null);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  const [error,setError] = useState('');
  const path = '/geo/cities/' + city.code + '/settings';
  useEffect(()=>{
    let active = true;
    api<Defaults>(path).then(data=>{if(active)setValues(data);})
      .catch(value=>{if(active)setError(value instanceof Error ? value.message : String(value));});
    return ()=>{active=false;};
  },[path]);

  if (!values) return error ? <ViewState kind="error">{error}</ViewState> : <ViewState kind="loading">加载城市设置…</ViewState>;
  const current = values;
  function saveField(key:string,value:string|number|boolean) {
    setValues({...current,settings:{...current.settings,[key]:value}});
  }
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    setError('');
    try {
      setValues(await api<Defaults>(path,'PUT',current));
      setMessage('城市设置已保存。新项目将带入这些默认值。');
    } catch (value) {
      setError(value instanceof Error ? value.message : String(value));
    } finally {
      setBusy(false);
    }
  }
  function fields(keys:string[]) {
    return keys.map(key=>{
      const value = current.settings[key];
      const disabled = unavailable.includes(key) ||
        (key === 'tile_url' || key === 'tile_attribution') && current.settings.map_provider !== 'custom';
      return <label key={key}>{labels[key]}
        {choices[key] ? <select value={String(value)} disabled={disabled} onChange={e=>saveField(key,e.target.value)}>
          {choices[key].map(([option,label])=><option value={option} key={option}>{label}</option>)}
        </select> : typeof value === 'boolean' ?
          <input type="checkbox" checked={value} disabled={disabled} onChange={e=>saveField(key,e.target.checked)}/> :
          <input type={key==='map_key'?'password':typeof value==='number'?'number':'text'} value={String(value)}
            disabled={disabled} step={['default_duration_min','default_load'].includes(key)?1:'any'}
            min={key==='default_duration_min'?1:key==='road_factor'?1:typeof value==='number'?0:undefined}
            max={key==='road_factor'?4:undefined}
            onChange={e=>saveField(key,typeof value==='number'?Number(e.target.value):e.target.value)}/>}
        {unavailable.includes(key) && <small>{key==='include_custom_columns'?'导出格式固定':'暂不可用'}</small>}
      </label>;
    });
  }

  return <div className="settings-page"><form className="settings-form settings-swiss city-settings" onSubmit={save}>
    <button className="link city-settings-back" type="button" onClick={onBack}><ArrowLeft size={16}/> {backToProject ? '返回当前项目' : '返回城市项目列表'}</button>
    <h1>{city.name_zh} · 城市设置</h1>
    <p>新项目使用这里的默认值，已有项目保留原配置。</p>
    <fieldset className="city-depot-fields" disabled={busy}><legend>仓库（发车和回仓）</legend>
      <label>仓库地址<input maxLength={500} value={current.depot_address}
        onChange={e=>setValues({...current,depot_address:e.target.value})}/></label>
      <label>纬度<input type="number" step="any" min="-90" max="90" value={current.depot_lat ?? ''}
        onChange={e=>setValues({...current,depot_lat:numberValue(e.target.value)})}/></label>
      <label>经度<input type="number" step="any" min="-180" max="180" value={current.depot_lng ?? ''}
        onChange={e=>setValues({...current,depot_lng:numberValue(e.target.value)})}/></label>
      <small>新项目导入的司机统一从这个仓库发车和回仓。</small>
    </fieldset>
    {groups.slice(0,2).map(([title,keys])=><fieldset key={title} disabled={busy}><legend>{title}</legend>{fields(keys)}</fieldset>)}
    <details className="city-settings-advanced"><summary>高级设置</summary>
      {groups.slice(2).map(([title,keys])=><fieldset key={title} disabled={busy}><legend>{title}</legend>{fields(keys)}</fieldset>)}
      <fieldset><legend>暂不可用或固定项</legend>{fields(unavailable)}</fieldset>
    </details>
    <button type="submit" className="primary" disabled={busy}>保存城市设置</button>
    {message && <p role="status">{message}</p>}
    {error && <p className="danger" role="alert">{error}</p>}
    <details className="city-settings-advanced"><summary>引擎与诊断</summary>
      <p>{engines ? engines.local.name+' '+engines.local.version : engineStatusUnavailable ? '引擎状态暂不可用' : '正在读取引擎状态…'}</p>
      <a className="download-link" href="/api/maintenance/diagnostics" download>下载诊断包</a>
    </details>
  </form></div>;
}
