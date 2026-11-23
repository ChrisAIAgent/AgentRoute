import { ReactNode } from 'react';
import { FolderOpen, MapPin, Truck, GanttChart, Settings as SettingsIcon, Upload as UploadIcon } from 'lucide-react';
import { Project } from '../types';
import type { ProjectView } from '../lib/route';
import { useLanguage } from '../hooks/useLanguage';

const ENTRIES: [ProjectView | 'projects', string, typeof FolderOpen][] = [
  ['projects', 'Projects', FolderOpen],
  ['stops', 'Stops', MapPin],
  ['drivers', 'Drivers', Truck],
  ['plan', 'Plan', GanttChart],
  ['settings', 'Settings', SettingsIcon],
];

/** One bar carries the app nav and the project identity, so the gantt keeps the height the old
 *  duplicate title row used to take (docs/14 §3). */
export default function PageLayout({ view, project, navigate, children }: {
  view: ProjectView | 'projects' | 'planning'; project: Project | null; navigate: (view: ProjectView | 'projects') => void; children: ReactNode;
}) {
  const translate = useLanguage();
  return <div className={project ? 'app-shell app-shell--fixed' : 'app-shell'}>
    <nav className="navigation">
      <strong>ChrisDispatch</strong>
      {ENTRIES.map(([key, label, Icon]) => <button key={key} className={view === key ? 'active' : ''} aria-current={view === key ? 'page' : undefined}
        disabled={key !== 'projects' && !project} onClick={() => navigate(key)}><Icon size={17}/> <span className="nav-label">{translate(label)}</span></button>)}
      {project && <span className="project-meta" title={`${project.name} · ${project.plan_date}`}>
        <strong>{project.name}</strong>
        <span>{project.plan_date}</span>
        <span>{project.driver_count} 司机</span>
        <span>{project.visit_count} 停点</span>
      </span>}
      {project && view !== 'upload' && <button className="nav-upload" onClick={() => navigate('upload')}><UploadIcon size={16}/> Upload</button>}
    </nav>
    <main><section className="content">{children}</section></main>
  </div>;
}
