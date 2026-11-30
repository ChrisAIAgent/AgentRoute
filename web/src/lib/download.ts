import {ApiError} from '../api';

export async function downloadFile(url: string, fallbackFilename: string): Promise<Response> {
  const response = await fetch(url);
  if (response.status === 401) window.dispatchEvent(new Event('dispatch-session-expired'));
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(response.status, error?.message || `下载失败（HTTP ${response.status}），请重试`, error?.code, error?.detail);
  }
  const file = URL.createObjectURL(await response.blob());
  try {
    const anchor = document.createElement('a');
    const filename = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    anchor.href = file;
    anchor.download = filename ? decodeURIComponent(filename) : fallbackFilename;
    anchor.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(file), 30_000);
  }
  return response;
}
