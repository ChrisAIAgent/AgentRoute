import {useState, type FormEvent} from 'react';
import {api} from '../api';
import {hhmm, type Project, type Visit} from '../types';

type Props = {
  visit: Visit;
  project: Project;
  changed: () => Promise<void>;
  onError: (error: unknown) => void;
  onClose: () => void;
  onOptimize: (jobId: string) => void;
};

export default function StopEditDialog({visit, project, changed, onError, onClose, onOptimize}: Props) {
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body: Record<string, number | null> = {};
    for (const field of ['lat', 'lng', 'load', 'duration_min']) {
      const value = form.get(field);
      body[field] = value === '' ? null : Number(value);
    }
    for (const field of ['tw_start', 'tw_end'] as const) {
      const value = String(form.get(field));
      if (value === '' && (visit[field] ?? 0) >= 1440) continue;
      body[field] = value ? Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5)) : null;
    }
    setBusy(true);
    try {
      await api(`/visits/${visit.id}`, 'PATCH', body, project.version);
      await changed();
      setDirty(false);
    } catch (error) {
      onError(error);
      await changed();
    } finally {
      setBusy(false);
    }
  }

  async function reoptimize() {
    setBusy(true);
    try {
      const result = await api<{job_id: string}>(`/projects/${project.id}/solve`, 'POST', {options: {}});
      localStorage.setItem(`solve-${project.id}`, result.job_id);
      onClose();
      onOptimize(result.job_id);
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop">
      <form role="dialog" aria-modal="true" aria-label="Edit stop" className="modal" onSubmit={save} onChange={() => setDirty(true)}>
        <h2>Edit · {visit.name}</h2>
        <p>{visit.address}</p>
        {(['lat', 'lng', 'load', 'duration_min'] as const).map(field => (
          <label key={field}>
            {field}
            <input
              name={field}
              type="number"
              step={field === 'lat' || field === 'lng' ? 'any' : 1}
              required={field === 'load' || field === 'duration_min'}
              min={field === 'lat' ? -90 : field === 'lng' ? -180 : field === 'duration_min' ? 1 : 0}
              max={field === 'lat' ? 90 : field === 'lng' ? 180 : undefined}
              defaultValue={visit[field] ?? ''}
            />
          </label>
        ))}
        {(['tw_start', 'tw_end'] as const).map(field => (
          <label key={field}>
            {field}
            <input name={field} type="time" defaultValue={hhmm(visit[field])}/>
          </label>
        ))}
        <p>{[visit.types,visit.notes,visit.notes2].filter(Boolean).join(' · ')}</p>
        <dl>{Object.entries(visit.custom_notes??{}).map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
        <button className="primary" disabled={busy}>Save</button>{' '}
        <button
          type="button"
          disabled={busy || dirty}
          title={dirty ? '请先保存修改' : '使用已保存停点和当前项目设置重新优化'}
          onClick={() => void reoptimize()}
        >保存并重新优化</button>
        {dirty && <small>停点尚未保存，请先点 Save。</small>}{' '}
        <button type="button" disabled={busy} onClick={onClose}>Cancel</button>
      </form>
    </div>
  );
}
