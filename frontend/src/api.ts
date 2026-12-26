import type { components } from './api-types';

// Types come from the FastAPI OpenAPI schema (npm run gen:api) so UI and backend share one contract (NFR-15).
type S = components['schemas'];
export type Run = S['InspectionRun'];
export type Result = S['CheckResult'];
export type Verdict = Result['verdict'];
export type RunSummary = S['RunSummary'];
export type RunList = S['RunList'];
export type CheckInfo = S['CheckInfo'];
export type Health = S['HealthResponse'];
export type MappingPreview = S['MappingPreview'];

const BASE = '/api';
export const isDemo = (id: string) => id === 'DEMO-REPLAY';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    throw new Error('Cannot reach the CabinetSight backend. Start it with “python run.py” — results are never faked.');
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      const d = j.detail ?? j.message;
      msg = typeof d === 'string' ? d : JSON.stringify(d ?? msg);
    } catch { /* keep status text */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<Health>('/health'),
  checks: () => request<{ checks: CheckInfo[]; profiles: string[] }>('/checks'),
  previewList: (kind: string, file: File) => {
    const fd = new FormData();
    fd.set('kind', kind);
    fd.set('file', file);
    return request<MappingPreview>('/lists/preview', { method: 'POST', body: fd });
  },
  createRun: (fd: FormData) => request<Run>('/runs', { method: 'POST', body: fd }),
  listRuns: (before?: string) => request<RunList>(`/runs?limit=25${before ? `&before=${encodeURIComponent(before)}` : ''}`),
  getRun: (id: string) => request<Run>(`/runs/${id}`),
  recheck: (id: string, photo: File) => {
    const fd = new FormData();
    fd.append('photo', photo);
    return request<Run>(`/runs/${id}/recheck`, { method: 'POST', body: fd });
  },
  samples: () => request<{ samples: string[] }>('/samples'),
  runSample: (id: string, checks: string, profile: string) => {
    const fd = new FormData();
    fd.set('checks', checks);
    fd.set('profile', profile);
    return request<Run>(`/samples/${id}/run`, { method: 'POST', body: fd });
  },
  demo: async (): Promise<Run> => {
    const res = await fetch('/demo/run.json');
    if (!res.ok) throw new Error('The bundled demo data is not available.');
    return res.json() as Promise<Run>;
  },
  url: {
    xlsx: (id: string) => `${BASE}/runs/${id}/report.xlsx`,
    pdf: (id: string) => `${BASE}/runs/${id}/report.pdf`,
    photo: (id: string) => (isDemo(id) ? '/demo/photo.jpg' : `${BASE}/runs/${id}/photo`),
    evidence: (id: string, name: string) => (isDemo(id) ? `/demo/evidence/${name}.png` : `${BASE}/runs/${id}/evidence/${name}.png`),
  },
};

export const VERDICT_LABEL: Record<Verdict | 'ALL', string> = {
  ALL: 'All', PASS: 'Pass', FAIL: 'Fail', UNREADABLE: 'Unreadable', CLOSED: 'Closed', NOT_AUTOMATED: 'Not automated',
};
export const VERDICT_ORDER: Verdict[] = ['FAIL', 'UNREADABLE', 'PASS', 'CLOSED', 'NOT_AUTOMATED'];
