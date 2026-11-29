import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { api, ApiError } from '../api';
import { PRODUCT_NAME } from '../branding';
import './session.css';

export default function SessionGate({ children }: { children: ReactNode }) {
  const [authenticated, setAuthenticated] = useState<boolean>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function checkSession() {
    setError('');
    try {
      const session = await api<{ authenticated: boolean }>('/session');
      setAuthenticated(session.authenticated);
    } catch {
      setError('无法连接服务，请重试。');
    }
  }

  useEffect(() => {
    const expire = () => setAuthenticated(false);
    window.addEventListener('dispatch-session-expired', expire);
    void checkSession();
    return () => window.removeEventListener('dispatch-session-expired', expire);
  }, []);

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api('/session/login', 'POST', Object.fromEntries(form));
      setAuthenticated(true);
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 401 ? '账号或密码不正确。' : '登录失败，请稍后重试。');
    } finally {
      setBusy(false);
    }
  }

  if (authenticated) return children;
  return <main className="session-page">
    <header className="session-brand">{PRODUCT_NAME}</header>
    <section className="session-panel" aria-labelledby="session-title">
      <h1 id="session-title">登录 {PRODUCT_NAME}</h1>
      {authenticated === undefined ? (error ?
        <button onClick={() => void checkSession()}>重试</button> : <p role="status">正在检查会话…</p>) :
        <form onSubmit={login}>
          <label>账号<input name="username" autoComplete="username" maxLength={256} required /></label>
          <label>密码<input name="password" type="password" autoComplete="current-password" maxLength={1024} required /></label>
          <button type="submit" disabled={busy}>{busy ? '正在登录…' : '登录'}</button>
        </form>}
      {error && <p className="session-error" role="alert">{error}</p>}
    </section>
  </main>;
}
