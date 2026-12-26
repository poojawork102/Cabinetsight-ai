import { motion } from 'framer-motion';
import { useEffect, useState } from 'react';
import { api, VERDICT_LABEL, VERDICT_ORDER, type RunSummary } from '../api';
import { Button, Card } from './ui';

export default function History({ onOpen, onNew, onError }: { onOpen: (id: string) => void; onNew: () => void; onError: (m: string) => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [total, setTotal] = useState(0);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);          // skeleton only after a short wait, so fast loads do not flash it
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(null); setSlow(false);
    const t = window.setTimeout(() => setSlow(true), 200);
    api.listRuns().then((p) => { if (live) { setRuns(p.runs); setTotal(p.total); setCursor(p.next_cursor ?? null); } })
      .catch((e) => { if (live) setFailed((e as Error).message); })
      .finally(() => window.clearTimeout(t));
    return () => { live = false; window.clearTimeout(t); };
  }, [attempt]);
  const more = async () => {
    if (!cursor || loading) return;
    setLoading(true);
    try {
      const p = await api.listRuns(cursor);
      setRuns((r) => [...(r ?? []), ...p.runs]); setTotal(p.total); setCursor(p.next_cursor ?? null);
    } catch (e) { onError((e as Error).message); } finally { setLoading(false); }
  };
  return (
    <>
    <div className="page-head"><h2>History</h2><p>Every inspection is kept exactly as it was. A re-check is saved as a new entry.</p></div>
    <Card className="hist-card">
      {failed && (
        <div className="hist-error" role="alert"><span>Run history could not be loaded: {failed}</span><Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button></div>
      )}
      {!runs && !failed && slow && (
        <div className="hist" aria-busy="true" aria-label="Loading run history">
          {[0, 1, 2].map((i) => (
            <div key={i} className="hist-row skel" aria-hidden><div><span className="skel-bar" style={{ width: '32%' }} /><span className="skel-bar thin" style={{ width: '46%' }} /></div><span className="skel-bar btn-size" /></div>
          ))}
        </div>
      )}
      {runs && !runs.length && <div className="empty"><b>No runs yet</b><p className="muted">Each inspection you run is saved here with its evidence and reports.</p><Button variant="primary" onClick={onNew}>Start an inspection</Button></div>}
      <div className="hist">
        {runs?.map((r, i) => (
          <motion.div key={r.run_id} className="hist-row" initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: Math.min(i % 25, 12) * 0.035 }}>
            <div><b>{r.project}</b><div className="muted small">{new Date(r.created_at).toLocaleString()} · <span className="mono">{r.run_id}</span>{r.parent_run_id ? <> · re-check of <span className="mono">{r.parent_run_id}</span></> : ''}</div></div>
            <div className="hist-counts">
              {VERDICT_ORDER.filter((v) => r.counts[v]).map((v) => <span key={v} className={`badge ${v}`}>{r.counts[v]} {VERDICT_LABEL[v].toLowerCase()}</span>)}
            </div>
            <Button variant="quiet" onClick={() => onOpen(r.run_id)}>Open</Button>
          </motion.div>
        ))}
      </div>
      {cursor && (
        <div className="hist-more">
          <span className="muted small">Showing {runs?.length} of {total} runs</span>
          <Button onClick={more} disabled={loading}>{loading ? 'Loading…' : 'Load older runs'}</Button>
        </div>
      )}
    </Card>
    </>
  );
}
