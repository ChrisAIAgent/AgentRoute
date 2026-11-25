import {FormEvent,useEffect,useState} from 'react';
import {api} from '../api';
interface TacModelConfig {configured: boolean; provider: string; model_name: string; config_id: string; base_url: string; has_api_key: boolean}

export default function TacModelSettings({onError,onSaved}: {onSaved?:()=>void; onError: (error: unknown) => void}) {
  const [config, setConfig] = useState<TacModelConfig | null>(null);
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  useEffect(() => {
    api<TacModelConfig>('/tac/model').then(setConfig).catch(onError);
  }, []);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!config) return;
    setBusy(true);
    setMessage('');
    try {
      const result = await api<TacModelConfig>('/tac/model', 'PUT', {
        provider: 'openai', model_name: config.model_name.trim(), base_url: config.base_url.trim(), ...(apiKey.trim() && {api_key: apiKey.trim()}),
      });
      setConfig(result);
      setApiKey('');
      onSaved?.();
      setMessage(result.configured ? '已保存并热切换，新的 TAC 任务将使用此模型。' : '已保存。请补充 API Key 后测试连接。');
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  async function clear() {
    if (!window.confirm('删除当前模型配置？新的助手任务将暂停，直到重新配置。')) return;
    setBusy(true);
    try {
      setConfig(await api<TacModelConfig>('/tac/model', 'DELETE'));
      setApiKey('');
      setMessage('模型配置已删除。');
      onSaved?.();
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  async function test() {
    setBusy(true);
    setMessage('');
    try {
      const result = await api<{ok: boolean; latency_ms: number}>('/tac/model/test', 'POST');
      setMessage(`连接成功，耗时 ${result.latency_ms} ms。`);
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  if (!config) return <p role="status">正在读取模型配置…</p>;
  return <form onSubmit={save} className="settings-form settings-swiss">
    <fieldset disabled={busy}>
      <legend>调度助手模型（TAC）</legend>
      <p>使用第三方服务时，填写该服务的 Base URL 和模型 ID。API Key 保存到当前服务器。更换服务地址时，请同时填写对应的密钥。保存后热切换，无需重启。</p>
      <label>接口协议<input value="OpenAI 兼容（Chat Completions）" readOnly/></label>
      <label>模型名称<input required maxLength={120} value={config.model_name} onChange={e => setConfig({...config, model_name: e.target.value})} placeholder="例如 gpt-4o-mini"/></label>
      <label>Base URL（可选）<input value={config.base_url} onChange={e => setConfig({...config, base_url: e.target.value})} placeholder="例如 https://apihub.agnes-ai.com/v1"/></label>
      <label>API Key<input type="password" autoComplete="new-password" value={apiKey} onChange={e => setApiKey(e.target.value)} placeholder={config.has_api_key ? "已配置，留空保留" : "粘贴服务商提供的 API Key"}/></label>
      <p role="status">{config.configured ? '当前状态：已配置' : '当前状态：未配置（缺少模型名或 API Key）'}</p>
      <div>
        <button className="primary" disabled={busy}>保存并热切换</button>
        <button type="button" disabled={busy || !config.configured} onClick={() => void test()}>连接测试</button>
        <button type="button" onClick={()=>void clear()} disabled={busy}>删除模型配置</button>
      </div>
      {message && <p role="status">{message}</p>}
    </fieldset>
  </form>;
}
