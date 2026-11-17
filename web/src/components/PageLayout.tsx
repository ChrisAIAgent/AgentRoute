import { ReactNode } from 'react';
import { FolderOpen, MapPin, Truck, GanttChart } from 'lucide-react';
import { Project } from '../types';

export default function PageLayout({ page, project, navigate, toolbar, subbar, children }: {
  page: string; project: Project | null; navigate: (page: string) => void; toolbar: ReactNode; subbar: ReactNode; children: ReactNode;
}) {
  return <><nav className="navigation"><strong>ChrisDispatch</strong>{[['projects','Projects',FolderOpen],['stops','Stops',MapPin],['drivers','Drivers',Truck],['timeline','Timeline',GanttChart]].map(([key,label,Icon]) => <button key={String(key)} className={page === key ? 'active' : ''} disabled={key !== 'projects' && !project} onClick={() => navigate(String(key))}>{typeof Icon !== 'string' && <Icon size={17}/>} {String(label)}</button>)}</nav>
    <main><header className="top-bar">{toolbar}<span className="project-label">{project && `${project.name} · ${project.plan_date}`}</span></header>{subbar&&<div className="sub-bar">{subbar}</div>}<section className="content">{children}</section></main></>;
}
