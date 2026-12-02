import {describe,expect,it,vi} from 'vitest';
import {captureExportSnapshot,routeTopology,type ReviewRoute} from './routeSnapshot';

const routes:ReviewRoute[]=[{driver:'Ugo',exported:{start:[45.4,-73.5],end:[45.3,-73.6],
  stops:[{lat:45.5,lng:-73.4,position:1},{lat:null,lng:-73.4,position:2}]}}];

describe('export visual evidence',()=>{
  it('keeps departure, valid stops and return in recorded order',()=>{
    expect(routeTopology(routes)[0]).toMatchObject({
      stops:[{coords:[45.5,-73.4],position:1}],
      line:[[45.4,-73.5],[45.5,-73.4],[45.3,-73.6]],
    });
  });
  it('retries an unfinished review and binds the PNG to the same id',async()=>{
    const http=vi.fn()
      .mockResolvedValueOnce(new Response(null,{status:404}))
      .mockResolvedValueOnce(Response.json({routes}))
      .mockResolvedValueOnce(new Response(null,{status:201}));
    await captureExportSnapshot(2,'abc',http,async()=>new Blob(['png'],{type:'image/png'}),async()=>{});
    const [url,options]=http.mock.calls[2];
    expect(url).toBe('/api/projects/2/shots');
    expect(options.method).toBe('POST');
    expect(options.body.get('review_id')).toBe('abc');
  });
  it('swallows capture failures so the caller never needs to await it to download',async()=>{
    await expect(captureExportSnapshot(2,'abc',vi.fn().mockRejectedValue(new Error('failure'))))
      .resolves.toBeUndefined();
  });
});
