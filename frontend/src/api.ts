export type Verdict = 'PASS' | 'FAIL' | 'UNREADABLE' | 'CLOSED' | 'NOT_AUTOMATED';

export interface Evidence {
  bbox_norm?: number[] | null;
  snippet_path?: string | null;
  before_snippet?: string | null;
  confidence: number;
}
export interface Result {
  result_id: string;
  row_no: number;
  check_id: string;
  item: string;
  check: string;
  name: string;
  expected: string;
  found: string;
  verdict: Verdict;
  reason_code?: string | null;
  confidence: number;
  detail?: string | null;
  action?: string | null;
  evidence: Evidence;
  box?: number[] | null; // [x, y, w, h] in percent of the photo
}
export interface Run {
  run_id: string;
  parent_run_id?: string | null;
  project: string;
  created_at: string;
  config_profile: string;
  checks_run: string[];
  results: Result[];
  notes: string[];
  inputs: { role: string; filename: string; sha256: string; bytes: number }[];
  thresholds: Record<string, unknown>;
  plugin_versions: Record<string, string>;
  model_hash: string;
  timings: Record<string, number>;
  perception: Record<string, unknown>;
  photo_url?: string | null;
}
export interface RunSummary {
  run_id: string;
  parent_run_id?: string | null;
  project: string;
  created_at: string;
  counts: Partial<Record<Verdict, number>>;
  total: number;
}
export interface CheckInfo { id: string; ui_key: string; name: string; version: string; enabled: boolean; requires: string[] }
export interface Health { status: string; version: string; ocr_engine: string | null; model_hash: string }

const BASE = '/api';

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
  createRun: (fd: FormData) => request<Run>('/runs', { method: 'POST', body: fd }),
  listRuns: () => request<{ runs: RunSummary[] }>('/runs'),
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
  url: {
    xlsx: (id: string) => `${BASE}/runs/${id}/report.xlsx`,
    pdf: (id: string) => `${BASE}/runs/${id}/report.pdf`,
    photo: (id: string) => `${BASE}/runs/${id}/photo`,
    evidence: (id: string, name: string) => `${BASE}/runs/${id}/evidence/${name}.png`,
  },
};

export const VERDICT_LABEL: Record<Verdict | 'ALL', string> = {
  ALL: 'All', PASS: 'Pass', FAIL: 'Fail', UNREADABLE: 'Unreadable', CLOSED: 'Closed', NOT_AUTOMATED: 'Not automated',
};
export const VERDICT_ORDER: Verdict[] = ['FAIL', 'UNREADABLE', 'PASS', 'CLOSED', 'NOT_AUTOMATED'];
