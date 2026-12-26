import { AnimatePresence, LayoutGroup, motion } from 'framer-motion';
import { useMemo, useRef, useState } from 'react';
import { api, isDemo, VERDICT_LABEL, VERDICT_ORDER, type Result, type Run, type Verdict } from '../api';
import { Button, Card, CountUp, Icon, Img, Lightbox } from './ui';

type Filter = Verdict | 'ALL';

export default function Results({ run, onRecheck, rechecking, onToast }: {
  run: Run; onRecheck: (f: File) => void; rechecking: boolean; onToast: (m: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>('ALL');
  const [sel, setSel] = useState<string | null>(null);
  const [markers, setMarkers] = useState(true);
  const [zoom, setZoom] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const counts = useMemo(() => {
    const c: Partial<Record<Verdict, number>> = {};
    run.results.forEach((r) => { c[r.verdict] = (c[r.verdict] ?? 0) + 1; });
    return c;
  }, [run]);
  const rows = useMemo(() => run.results.filter((r) => filter === 'ALL' || r.verdict === filter)
    .sort((a, b) => VERDICT_ORDER.indexOf(a.verdict) - VERDICT_ORDER.indexOf(b.verdict) || a.row_no - b.row_no), [run, filter]);
  const total = run.results.length || 1;
  const seconds = run.timings?.total_s ?? run.timings?.total;

  const fails = counts.FAIL ?? 0, unread = counts.UNREADABLE ?? 0;
  const checked = run.results.length - (counts.NOT_AUTOMATED ?? 0);
  const [tone, headline] = !checked ? ['NOT_AUTOMATED', 'Nothing was checked. Add a drawing or a list to compare the photo with']
    : fails ? ['FAIL', `${fails} ${fails === 1 ? 'fault' : 'faults'} found`]
    : unread ? ['UNREADABLE', `${unread} of ${checked} items could not be read${unread < checked ? '. No faults in the rest' : ''}`]
      : counts.CLOSED ? ['CLOSED', `${counts.CLOSED} ${counts.CLOSED === 1 ? 'fault' : 'faults'} fixed. All ${checked} items are correct`]
        : ['PASS', `All ${checked} items are correct`];
  // several findings can share one box (a device and its label): the first one lies on top and carries the number
  const marks = run.results.filter((r) => r.box).sort((a, b) => b.row_no - a.row_no);
  const first = new Map(marks.map((r) => [String(r.box), r]));
  const demo = isDemo(run.run_id);
  const [photoW, photoH] = (run.perception as { photo_size?: number[] }).photo_size ?? [];   // absent on runs stored before this field existed
  return (
    <div className="stack">
      {demo && (
        <motion.div className="demo-banner" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}>
          <b>DEMO DATA</b> — a recorded sample run replayed without the backend. It is not your cabinet; reports and re-check are disabled.
        </motion.div>
      )}
      <div className="result-head">
        <motion.span className={`verdict-mark ${tone}`} initial={{ scale: 0, rotate: -40 }} animate={{ scale: 1, rotate: 0 }} transition={{ type: 'spring', stiffness: 320, damping: 18, delay: 0.1 }}><Icon name={tone} size={26} /></motion.span>
        <div className="result-title">
          <p className="verdict-line">{headline}</p>
          <h2>{run.project}</h2>
          <p className="muted small"><span className="mono">{run.run_id}</span> · {new Date(run.created_at).toLocaleString()}{typeof seconds === 'number' ? ` · took ${seconds.toFixed(1)} s` : ''}
            {run.parent_run_id ? <> · re-check of <span className="mono">{run.parent_run_id}</span></> : ''}</p>
        </div>
        <div className="actions-row tight">
          <Button href={demo ? undefined : api.url.pdf(run.run_id)} disabled={demo} onClick={() => !demo && onToast('PDF report downloading…')}>PDF report</Button>
          <Button href={demo ? undefined : api.url.xlsx(run.run_id)} disabled={demo} onClick={() => !demo && onToast('Excel report downloading…')}>Excel report</Button>
          <Button variant="primary" disabled={rechecking || demo} onClick={() => file.current?.click()}>{rechecking ? 'Re-checking…' : 'Re-check with new photo'}</Button>
          <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onRecheck(f); }} />
        </div>
      </div>

      <div className="split">
        <Card delay={0.1} className="photo-card">
          <div className="photo-tools">
            <label className="switch"><input type="checkbox" checked={markers} onChange={(e) => setMarkers(e.target.checked)} /><span /> Markers</label>
            <span className="muted small">Select a finding to see where it is</span>
          </div>
          <div className="stage">
            <Img src={run.photo_url || api.url.photo(run.run_id)} alt={`Inspected cabinet: ${run.project}`} failText="The cabinet photo could not be loaded"
              width={photoW} height={photoH} {...{ fetchpriority: 'high' }} />
            <div className="markers">
              {markers && marks.map((r, i) => {
                const [x, y, w, h] = r.box!;
                const on = sel === r.result_id;
                return (
                  <motion.button key={r.result_id} className={`mk ${r.verdict} ${on ? 'sel' : ''}`} title={`${r.name}: ${VERDICT_LABEL[r.verdict]}`}
                    style={{ left: `${x}%`, top: `${y}%`, width: `${w}%`, height: `${h}%` }}
                    initial={{ opacity: 0, scale: 0.6 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.25 + i * 0.025, type: 'spring', stiffness: 380, damping: 24 }}
                    whileHover={{ scale: 1.06 }} onClick={() => setSel(on ? null : r.result_id)}>
                    {r.verdict !== 'PASS' && (on || first.get(String(r.box)) === r) && <span className="mk-no">{r.row_no}</span>}
                    {on && <motion.span className="pulse" initial={{ opacity: 0.8, scale: 1 }} animate={{ opacity: 0, scale: 1.5 }} transition={{ repeat: Infinity, duration: 1.3 }} />}
                  </motion.button>
                );
              })}
            </div>
            <AnimatePresence>
              {rechecking && (
                <motion.div className="scan" role="status" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                  <span className="scan-line" /><div className="scan-text"><b>Checking the new photo</b><span>Open items are looked at again</span></div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </Card>

        <Card delay={0.15} className="findings-card">
          <div className="stackbar" aria-hidden>
            {VERDICT_ORDER.filter((v) => counts[v]).map((v) => (
              <motion.div key={v} className={`seg-bar ${v} ${filter !== 'ALL' && filter !== v ? 'dim' : ''}`} initial={{ width: 0 }} animate={{ width: `${(counts[v]! / total) * 100}%` }} transition={{ duration: 0.8, ease: 'easeOut' }} />
            ))}
          </div>
          <div className="tiles" role="group" aria-label="Filter the findings">
            <Tile label="All" value={run.results.length} active={filter === 'ALL'} tone="all" onClick={() => setFilter('ALL')} />
            {VERDICT_ORDER.filter((v) => counts[v]).map((v) => (
              <Tile key={v} label={VERDICT_LABEL[v]} value={counts[v]!} tone={v} active={filter === v} onClick={() => setFilter(v)} />
            ))}
          </div>
          <LayoutGroup>
            <div className="rows">
              <AnimatePresence mode="popLayout" initial>
                {rows.map((r, i) => <Row key={r.result_id} r={r} i={i} open={sel === r.result_id} runId={run.run_id}
                  onToggle={() => setSel(sel === r.result_id ? null : r.result_id)} onZoom={setZoom} />)}
              </AnimatePresence>
              {!rows.length && <p className="muted pad">Nothing in this view.</p>}
            </div>
          </LayoutGroup>
        </Card>
      </div>

      {run.notes.length > 0 && <Card delay={0.2}><h3>Notes</h3><ul className="plain">{run.notes.map((n, i) => <li key={i}>{n}</li>)}</ul></Card>}
      <Declaration run={run} />
      <Lightbox src={zoom} onClose={() => setZoom(null)} />
    </div>
  );
}

function Tile({ label, value, tone, active, onClick }: { label: string; value: number; tone: string; active: boolean; onClick: () => void }) {
  return (
    <motion.button className={`tile ${tone} ${active ? 'active' : ''}`} aria-pressed={active} onClick={onClick} whileTap={{ scale: 0.95 }}>
      {active && <motion.span layoutId="tile-pill" className="tile-pill" transition={{ type: 'spring', stiffness: 460, damping: 36 }} />}
      <span className="tile-n"><CountUp value={value} /></span><span className="tile-l">{label}</span>
    </motion.button>
  );
}

function Row({ r, i, open, onToggle, runId, onZoom }: { r: Result; i: number; open: boolean; onToggle: () => void; runId: string; onZoom: (s: string) => void }) {
  return (
    <motion.div layout="position" className={`row ${r.verdict} ${open ? 'open' : ''}`}
      initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96 }}
      transition={{ delay: Math.min(i, 12) * 0.03, duration: 0.28 }}>
      <button className="row-main" aria-expanded={open} onClick={onToggle}>
        <span className="row-no">{r.row_no}</span>
        <span className="row-text"><span className="row-name">{r.name}</span>
          <span className="row-sub">{r.verdict === 'PASS' ? r.found : <>Expected <b>{r.expected}</b>, found <b>{r.found}</b></>}</span></span>
        <span className={`badge ${r.verdict}`}><Icon name={r.verdict} size={12} />{VERDICT_LABEL[r.verdict]}</span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div className="row-detail" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.25 }}>
            <div className="detail-inner">
              {r.detail && <p>{r.detail}</p>}
              {r.action && r.verdict !== 'PASS' && <p className="action"><b>What to do</b>{r.action}</p>}
              {r.evidence?.snippet_path && (
                <div className="evidence">
                  {r.evidence?.before_snippet && <figure><button className="zoom" aria-label={`Enlarge: ${r.name} before the re-check`} onClick={() => onZoom(api.url.evidence(runId, `${r.result_id}_before`))}><Img src={api.url.evidence(runId, `${r.result_id}_before`)} alt={`${r.name} before the re-check`} failText="Image unavailable" /></button><figcaption>Before</figcaption></figure>}
                  <figure><button className="zoom" aria-label={`Enlarge the evidence for ${r.name}`} onClick={() => onZoom(api.url.evidence(runId, r.result_id))}><Img src={api.url.evidence(runId, r.result_id)} alt={`Photo evidence for ${r.name}`} failText="Image unavailable" /></button><figcaption>{r.evidence?.before_snippet ? 'After' : 'Evidence'}</figcaption></figure>
                </div>
              )}
              {r.reason_code && <p className="code">{r.reason_code} · {(r.confidence * 100).toFixed(0)}% sure</p>}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function Declaration({ run }: { run: Run }) {
  const [open, setOpen] = useState(false);
  return (
    <Card delay={0.25}>
      <button className="disclose" onClick={() => setOpen(!open)}>
        <motion.span className="caret" animate={{ rotate: open ? 90 : 0 }} /> Tools and settings used for this run
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.pre className="decl" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }}>
{`Tool: CabinetSight (classical computer vision + OCR; no generative model)
Checks run: ${run.checks_run.join(', ')}
Plug-in versions: ${JSON.stringify(run.plugin_versions)}
Thresholds: ${JSON.stringify(run.thresholds)}
Config hash: ${run.model_hash || '—'}
Inputs: ${run.inputs.map((i) => `${i.role}=${i.filename} (sha256 ${i.sha256.slice(0, 12)}…)`).join('; ')}`}
          </motion.pre>
        )}
      </AnimatePresence>
    </Card>
  );
}
