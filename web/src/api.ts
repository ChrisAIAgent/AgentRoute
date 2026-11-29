export class ApiError extends Error {
  constructor(public status: number, message: string, public code = '', public detail: Record<string,unknown> = {}) { super(message); }
}

export const planTab = Array.from(crypto.getRandomValues(new Uint8Array(16)), b=>b.toString(16).padStart(2,'0')).join('');

export async function api<T>(path: string, method = 'GET', body?: unknown, version?: number, headers: Record<string,string> = {}): Promise<T> {
  const response = await fetch(`/api${path}`, { method, headers: {'Content-Type': 'application/json', 'X-Plan-Tab':planTab, ...(version == null ? {} : {'If-Match': String(version)}), ...headers}, body: body === undefined ? undefined : JSON.stringify(body) });
  if(path.startsWith('/solutions/'))console.debug('dispatch-http',method,path,response.status);
  if (response.status === 401 && !path.startsWith('/session')) window.dispatchEvent(new Event('dispatch-session-expired'));
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(response.status, error?.message || `请求失败（HTTP ${response.status}），请重试`, error?.code, error?.detail);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export function upload(path: string, data: FormData, progress: (value: number) => void, signal: AbortSignal): Promise<{import_id: string}> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api${path}`);
    xhr.upload.onprogress = event => { if (event.lengthComputable) progress(Math.round(event.loaded * 100 / event.total)); };
    xhr.onload = () => {
      if (xhr.status === 401) window.dispatchEvent(new Event("dispatch-session-expired"));
      try { const data = JSON.parse(xhr.responseText); xhr.status < 300 ? resolve(data) : reject(new ApiError(xhr.status, data.message, data.code, data.detail)); }
      catch { reject(new Error('响应无法解析，请重新上传')); }
    };
    xhr.onerror = () => reject(new Error('上传连接中断，请重试'));
    xhr.onabort = () => reject(new DOMException('Cancelled', 'AbortError'));
    signal.addEventListener('abort', () => xhr.abort(), {once: true});
    xhr.send(data);
  });
}


export interface Page<T> {items:T[];total:number;limit:number;offset:number}
export async function listAll<T>(path:string):Promise<T[]> {
  const rows:T[]=[];
  for(let offset=0;;){
    const page=await api<Page<T>>(`${path}${path.includes('?')?'&':'?'}limit=500&offset=${offset}`);
    rows.push(...page.items);
    offset+=page.items.length;
    if(offset>=page.total||page.items.length===0)return rows;
  }
}
