import {afterEach, describe, expect, it, vi} from 'vitest';
import {downloadFile} from './download';

function mockBrowser() {
  const createObjectURL = vi.fn(() => 'blob:download');
  const revokeObjectURL = vi.fn();
  const click = vi.fn();
  const createElement = vi.fn(() => ({href: '', download: '', click}));
  vi.stubGlobal('URL', {createObjectURL, revokeObjectURL});
  vi.stubGlobal('window', new EventTarget());
  vi.stubGlobal('document', {createElement});
  return {createObjectURL, revokeObjectURL, createElement, click};
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('downloadFile', () => {
  it('downloads a successful response using the encoded server filename', async () => {
    const browser = mockBrowser();
    vi.useFakeTimers();
    const blob = new Blob(['sheet']);
    const fetchMock = vi.fn().mockResolvedValue(new Response(blob, {
      status: 200,
      headers: {'Content-Disposition': "attachment; filename*=UTF-8''%E8%A3%85%E8%BD%A6%E8%A1%A8.xlsx"},
    }));
    vi.stubGlobal('fetch', fetchMock);

    const response = await downloadFile('/api/projects/1/export/loading-sheet', 'fallback.xlsx');

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledWith('/api/projects/1/export/loading-sheet');
    expect(browser.createElement).toHaveBeenCalledWith('a');
    expect(browser.click).toHaveBeenCalledOnce();
    const anchor = browser.createElement.mock.results[0].value;
    expect(anchor.href).toBe('blob:download');
    expect(anchor.download).toBe('装车表.xlsx');
    vi.advanceTimersByTime(30_000);
    expect(browser.revokeObjectURL).toHaveBeenCalledWith('blob:download');
  });

  it('uses the fallback filename when the server does not supply one', async () => {
    const browser = mockBrowser();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(new Blob(['csv']))));

    await downloadFile('/api/projects/1/export/all', 'Solution.zip');

    expect(browser.createElement.mock.results[0].value.download).toBe('Solution.zip');
  });

  it('expires the session on 401 without downloading the error response', async () => {
    const browser = mockBrowser();
    const expired = vi.fn();
    window.addEventListener('dispatch-session-expired', expired);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('unauthorized', {status: 401})));

    await expect(downloadFile('/api/projects/1/export/all', 'Solution.zip')).rejects.toMatchObject({status: 401});

    expect(expired).toHaveBeenCalledOnce();
    expect(browser.createObjectURL).not.toHaveBeenCalled();
    expect(browser.click).not.toHaveBeenCalled();
  });

  it.each([
    [500, '{"message":"服务暂时不可用"}', '服务暂时不可用'],
    [422, 'not json', '下载失败（HTTP 422），请重试'],
  ])('reports HTTP %s without downloading', async (status, body, message) => {
    const browser = mockBrowser();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, {status})));

    await expect(downloadFile('/api/projects/1/export/loading-sheet', '装车表.xlsx')).rejects.toThrow(message);

    expect(browser.createObjectURL).not.toHaveBeenCalled();
    expect(browser.click).not.toHaveBeenCalled();
  });
});
