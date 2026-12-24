import { motion } from 'framer-motion';
import { useEffect, useState } from 'react';
import { api, VERDICT_LABEL, VERDICT_ORDER, type RunSummary } from '../api';
import { Button, Card } from './ui';

export default function History({ onOpen, onError }: { onOpen: (id: string) => void; onError: (m: string) => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  useEffect(() => { api.listRuns().then((r) => setRuns(r.runs)).catch((e) => onError((e as Error).message)); }, [onError]);
  return (
    <Card>
      <div className="card-head"><div><h2>Run history</h2><p className="muted">Runs are immutable. A re-check creates a new child run.</p></div></div>
      {runs && !runs.length && <p className="muted pad">No runs yet.</p>}
      <div className="hist">
        {runs?.map((r, i) => (
          <motion.div key={r.run_id} className="hist-row" initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: Math.min(i, 12) * 0.035 }} whileHover={{ x: 3 }}>
            <div><b>{r.project}</b><div className="muted small">{new Date(r.created_at).toLocaleString()} · {r.run_id}{r.parent_run_id ? ` · re-check of ${r.parent_run_id}` : ''}</div></div>
            <div className="hist-counts">
              {VERDICT_ORDER.filter((v) => r.counts[v]).map((v) => <span key={v} className={`badge ${v}`}>{r.counts[v]} {VERDICT_LABEL[v].toLowerCase()}</span>)}
            </div>
            <Button variant="quiet" onClick={() => onOpen(r.run_id)}>Open</Button>
          </motion.div>
        ))}
      </div>
    </Card>
  );
}
