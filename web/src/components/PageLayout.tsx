import { ReactNode } from 'react';
import { FolderOpen, MapPin, Truck, GanttChart, Settings as SettingsIcon, Upload as UploadIcon } from 'lucide-react';
import { Project } from '../types';
import type { ProjectView } from '../lib/route';
import { useLanguage } from '../hooks/useLanguage';
import { PRODUCT_NAME, type EngineIdentity } from '../branding';

const ENTRIES: [ProjectView | 'projects', string, typeof FolderOpen][] = [
  ['projects', 'Projects', FolderOpen],
  ['stops', 'Stops', MapPin],
  ['drivers', 'Drivers', Truck],
  ['plan', 'Plan', GanttChart],
  ['settings', 'Settings', SettingsIcon],
];

/** One bar carries the app nav and the project identity, so the gantt keeps the height the old
 *  duplicate title row used to take (docs/14 §3). */
export default function PageLayout({ view, uploading, project, cityCode, navigate, zoom, onZoom, engine, children }: {
  view: ProjectView | 'projects' | 'provinces' | 'city' | 'city-settings' | 'planning' | 'quick-planning'; project: Project | null; cityCode?: string | null; navigate: (view: ProjectView | 'projects') => void;
  uploading: boolean;
  zoom: number; onZoom: (zoom: number) => void; engine?: EngineIdentity; children: ReactNode;
}) {
  const translate = useLanguage();
  const activeView = view === 'city' || view === 'provinces' ? 'projects' : view === 'city-settings' ? 'settings' : view;
  const fixedLayout = project != null && view !== 'city-settings';
  const uploadLabel = view === 'stops' ? translate('Upload stops') : view === 'drivers' ? translate('Upload drivers') : 'Upload';
  return <div className={fixedLayout ? 'app-shell app-shell--fixed' : 'app-shell'}
    style={{zoom: `${zoom}%`, ...(fixedLayout ? {height: `${10000 / zoom}vh`} : {minHeight: `${10000 / zoom}vh`})}}>
    <nav className="navigation">
      <strong>{PRODUCT_NAME}</strong>
      {ENTRIES.map(([key, label, Icon]) => <button key={key} className={activeView === key ? 'active' : ''} aria-current={activeView === key ? 'page' : undefined}
        disabled={key === 'settings' ? !cityCode : key !== 'projects' && !project} onClick={() => navigate(key)}><Icon size={17}/> <span className="nav-label">{translate(label)}</span></button>)}
      <div className="page-zoom" role="group" aria-label="页面缩放">
        <button aria-label="缩小页面" disabled={zoom <= 60} onClick={() => onZoom(Math.max(60, zoom - 10))}>−</button>
        <span>{zoom}%</span>
        <button aria-label="放大页面" disabled={zoom >= 120} onClick={() => onZoom(Math.min(120, zoom + 10))}>＋</button>
        <button onClick={() => onZoom(80)}>重置</button>
      </div>
      {engine && <span className="nav-engine" title={`当前圈选引擎 ${engine.name} ${engine.version}`}>引擎 {engine.version}</span>}
      {project && <span className="project-meta" title={`${project.name} · ${project.plan_date}`}>
        <strong>{project.name}</strong>
        <span>{project.plan_date}</span>
        <span>{project.driver_count} 司机</span>
        <span>{project.visit_count} 停点</span>
      </span>}
      {project && !uploading && <button className="nav-upload" onClick={() => navigate('upload')}><UploadIcon size={16}/> {uploadLabel}</button>}
    </nav>
    <main><section className="content">{children}</section></main>
  </div>;
}
