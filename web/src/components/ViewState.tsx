import type {ReactNode} from 'react';

export default function ViewState({kind, children, hint}: {
  kind: 'loading' | 'empty' | 'error';
  children: ReactNode;
  hint?: string;
}) {
  return (
    <div className={kind === 'error' ? 'view-state inline-error' : 'view-state'} role={kind === 'error' ? 'alert' : 'status'}>
      <p>{children}</p>
      {hint && <small>{hint}</small>}
    </div>
  );
}
