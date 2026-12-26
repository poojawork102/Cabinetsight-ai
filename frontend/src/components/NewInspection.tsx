import { AnimatePresence, motion } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import { api, type CheckInfo, type MappingPreview, type Run } from '../api';
import { Button, Card, Spinner } from './ui';

type Slot = 'photo' | 'ga' | 'label_list' | 'wire_list' | 'checklist' | 'closeups';
const SLOTS: { key: Slot; title: string; hint: string; accept: string; multiple?: boolean; required?: boolean }[] = [
  { key: 'photo', title: 'Cabinet photo', hint: 'JPG, PNG or WebP · up to 25 MB', accept: 'image/*', required: true },
  { key: 'ga', title: 'GA drawing', hint: 'PDF · device presence and order', accept: '.pdf,application/pdf' },
  { key: 'label_list', title: 'Label list', hint: 'xlsx or csv', accept: '.xlsx,.csv' },
  { key: 'wire_list', title: 'Wire list', hint: 'ferrules and colours · xlsx or csv', accept: '.xlsx,.csv' },
  { key: 'checklist', title: 'Organiser checklist', hint: 'filled into the Excel report', accept: '.xlsx' },
  { key: 'closeups', title: 'Terminal close-ups', hint: 'name by block, e.g. X3_closeup.jpg', accept: 'image/*', multiple: true },
];

function Dropzone({ slot, files, onChange }: { slot: (typeof SLOTS)[number]; files: File[]; onChange: (f: File[]) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const take = (list: FileList | null) => {
    if (!list || !list.length) return;
    onChange(slot.multiple ? [...files, ...Array.from(list)] : [list[0]]);
  };
  return (
    <motion.div className={`drop ${over ? 'over' : ''} ${files.length ? 'filled' : ''}`} tabIndex={-1} whileHover={{ y: -2 }} whileTap={{ scale: 0.98 }}
      onClick={() => input.current?.click()}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}
      animate={over ? { scale: 1.03 } : { scale: 1 }}>
      <div className="drop-title">{slot.title}{slot.required && <span className="req"> *</span>}</div>
      <div className="drop-hint">{slot.hint}</div>
      <div className="chips-files" onClick={(e) => e.stopPropagation()}>
        <AnimatePresence initial={false}>
          {files.map((f, i) => (
            <motion.span key={f.name + i} className="file-chip" layout initial={{ opacity: 0, scale: 0.7 }} animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.7 }} transition={{ type: 'spring', stiffness: 500, damping: 30 }}>
              <span className="file-name">{f.name}</span>
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => onChange(files.filter((_, j) => j !== i))}>×</button>
            </motion.span>
          ))}
        </AnimatePresence>
      </div>
      <button type="button" className="drop-cta" aria-label={`${slot.title}: choose ${slot.multiple ? 'files' : 'a file'}`}>
        {!files.length ? 'Click or drop a file' : slot.multiple ? 'Add another' : 'Replace'}</button>
      <input ref={input} type="file" hidden accept={slot.accept} multiple={slot.multiple}
        onChange={(e) => { take(e.target.files); e.target.value = ''; }} />
    </motion.div>
  );
}

export default function NewInspection({ checks, checksFailed, onRun, onError }: {
  checks: CheckInfo[]; checksFailed: boolean; onRun: (r: Run) => void; onError: (m: string) => void;
}) {
  const [files, setFiles] = useState<Record<Slot, File[]>>({ photo: [], ga: [], label_list: [], wire_list: [], checklist: [], closeups: [] });
  const [project, setProject] = useState('Control cabinet QC');
  const [profile, setProfile] = useState('conservative');
  const [previews, setPreviews] = useState<Record<string, MappingPreview | null>>({});
  const [mapped, setMapped] = useState<Record<string, Record<string, string>>>({});
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({});
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const [busy, setBusy] = useState<null | 'run' | 'sample'>(null);
  const [elapsed, setElapsed] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  const LISTS = ['label_list', 'wire_list', 'checklist'] as const;
  const previewed = useRef<Record<string, File | undefined>>({});
  useEffect(() => {
    LISTS.forEach((k) => {
      const f = files[k][0];
      if (previewed.current[k] === f) return;         // only the list that changed: confirming the others stays valid
      previewed.current[k] = f;
      setConfirmed((c) => ({ ...c, [k]: false }));
      if (!f) { setPreviews((p) => ({ ...p, [k]: null })); return; }
      api.previewList(k, f).then((pv) => {
        if (previewed.current[k] !== f) return;       // a newer file was chosen meanwhile
        setPreviews((p) => ({ ...p, [k]: pv }));
        setMapped((m) => ({ ...m, [k]: Object.fromEntries(pv.fields.filter((x) => x.header).map((x) => [x.name, x.header as string])) }));
        setConfirmed((c) => ({ ...c, [k]: !pv.needs_confirmation }));
      }).catch((e) => { if (previewed.current[k] !== f) return; setPreviews((p) => ({ ...p, [k]: null })); onError((e as Error).message); });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [files.label_list[0], files.wire_list[0], files.checklist[0]]);
  const pending = LISTS.filter((k) => previews[k]?.needs_confirmation && !confirmed[k]);

  const active = picked ?? new Set(checks.filter((c) => c.enabled).map((c) => c.id));
  const selected = checks.filter((c) => active.has(c.id)).map((c) => c.id);
  const toggle = (c: CheckInfo) => { const n = new Set(active); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); setPicked(n); };
  const isOn = (c: CheckInfo) => active.has(c.id);
  const noChecks = checks.length > 0 && !selected.length;      // an empty selection would otherwise mean "all defaults" to the API

  const start = async (kind: 'run' | 'sample', fn: () => Promise<Run>) => {
    setBusy(kind); setElapsed(0);
    const t0 = Date.now();
    timer.current = window.setInterval(() => setElapsed(Math.floor((Date.now() - t0) / 1000)), 500);
    try { onRun(await fn()); } catch (e) { onError((e as Error).message); }
    finally { window.clearInterval(timer.current); setBusy(null); }
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!files.photo.length) { onError('Add a cabinet photo first.'); return; }
    if (pending.length) { onError('Please confirm the column mapping first.'); return; }
    if (noChecks) { onError('Select at least one check.'); return; }
    const fd = new FormData();
    (['photo', 'ga', 'label_list', 'wire_list', 'checklist'] as Slot[]).forEach((k) => files[k][0] && fd.append(k, files[k][0]));
    files.closeups.forEach((f) => fd.append('closeups', f));
    LISTS.forEach((k) => { if (previews[k]?.needs_confirmation && files[k][0]) fd.set(`mapping_${k}`, JSON.stringify(mapped[k] ?? {})); });
    fd.set('project_name', project); fd.set('profile', profile); fd.set('checks', selected.join(','));
    start('run', () => api.createRun(fd));
  };
  const sample = () => {
    if (noChecks) { onError('Select at least one check.'); return; }
    start('sample', async () => {                     // busy from the first click, so a double-click cannot start two inspections
      const s = await api.samples();
      if (!s.samples.length) throw new Error('No bundled sample cabinet found.');
      return api.runSample(s.samples[0], selected.join(','), profile);
    });
  };

  return (
    <div className="stack">
      <Card>
        <div className="card-head"><div><h2>New inspection</h2>
          <p className="muted">Add the cabinet photo. Each reference document you add switches on more checks.</p></div></div>
        <form onSubmit={submit}>
          <div className="grid">
            {SLOTS.map((s) => <Dropzone key={s.key} slot={s} files={files[s.key]} onChange={(f) => setFiles((p) => ({ ...p, [s.key]: f }))} />)}
          </div>
          <AnimatePresence>
            {LISTS.filter((k) => previews[k]?.needs_confirmation).map((k) => (
              <MappingPanel key={k} kind={k} pv={previews[k]!} value={mapped[k] ?? {}} done={!!confirmed[k]}
                onChange={(v) => { setMapped((m) => ({ ...m, [k]: v })); setConfirmed((c) => ({ ...c, [k]: false })); }}
                onConfirm={() => setConfirmed((c) => ({ ...c, [k]: true }))} />
            ))}
          </AnimatePresence>
          <div className="options">
            <label className="field"><span>Project</span>
              <input value={project} maxLength={120} onChange={(e) => setProject(e.target.value)} /></label>
            <label className="field"><span>Profile</span>
              <select value={profile} onChange={(e) => setProfile(e.target.value)}>
                <option value="conservative">Conservative — fewest false alarms</option>
                <option value="balanced">Balanced — fewer unreadables</option>
              </select></label>
          </div>
          <div className="field"><span>Checks</span>
            <div className="chips">
              {checksFailed && <span className="muted small">The list of checks could not be loaded. The default checks will run.</span>}
              {checks.map((c) => (
                <motion.button type="button" key={c.id} className={`chip ${isOn(c) ? 'on' : ''}`} whileTap={{ scale: 0.92 }}
                  aria-pressed={isOn(c)} onClick={() => toggle(c)} title={`${c.id} v${c.version}${c.enabled ? '' : ' (experimental)'}`}>
                  <motion.span className="tick" animate={{ scale: isOn(c) ? 1 : 0, width: isOn(c) ? 14 : 0 }}>✓</motion.span>
                  {c.name}{!c.enabled && <em> · experimental</em>}
                </motion.button>
              ))}
            </div>
          </div>
          <div className="actions-row">
            <Button type="button" variant="ghost" onClick={sample} disabled={!!busy}>Try a sample cabinet</Button>
            <Button type="submit" variant="primary" disabled={!!busy || pending.length > 0}>{busy === 'run' ? 'Running…' : pending.length ? 'Confirm columns to run' : 'Run inspection'}</Button>
          </div>
        </form>
        <AnimatePresence>
          {busy && (
            <motion.div className="progress" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }}>
              <div className="progress-row"><Spinner /><span>Reading the cabinet — OCR on a CPU can take up to a minute</span><span className="muted">{elapsed}s</span></div>
              <div className="bar"><motion.div className="bar-fill" animate={{ x: ['-100%', '100%'] }} transition={{ repeat: Infinity, duration: 1.4, ease: 'easeInOut' }} /></div>
            </motion.div>
          )}
        </AnimatePresence>
      </Card>
      <Card delay={0.08} className="tips">
        <h3>Capture guide</h3>
        <ul>
          <li>Shoot square-on with the panel filling the frame, even light, no flash glare on labels.</li>
          <li>Add a close-up for every terminal block whose ferrules you want checked.</li>
          <li>CabinetSight answers <b>Pass</b>, <b>Fail</b> or <b>Unreadable</b>. If it cannot read something it says so and tells you how to re-shoot it — it never guesses.</li>
        </ul>
      </Card>
    </div>
  );
}

const KIND_LABEL: Record<string, string> = { label_list: 'label list', wire_list: 'wire list', checklist: 'checklist' };
function MappingPanel({ kind, pv, value, done, onChange, onConfirm }: {
  kind: string; pv: MappingPreview; value: Record<string, string>; done: boolean;
  onChange: (v: Record<string, string>) => void; onConfirm: () => void;
}) {
  const missing = pv.fields.some((f) => f.required && !value[f.name]);
  return (
    <motion.div className={`mapping ${done ? 'done' : ''}`} initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }}>
      <div className="mapping-inner">
        <div className="mapping-head"><b>Confirm the {KIND_LABEL[kind]} columns</b>
          <span className="muted small">Auto-mapping is {Math.round(pv.confidence * 100)}% sure — check it once; the choice is remembered for files with the same headers.</span></div>
        <div className="mapping-grid">
          {pv.fields.map((f) => (
            <label key={f.name} className="field"><span>{f.name.replace('_', ' ')}{f.required && <span className="req"> *</span>}</span>
              <select value={value[f.name] ?? ''} onChange={(e) => { const n = { ...value }; if (e.target.value) n[f.name] = e.target.value; else delete n[f.name]; onChange(n); }}>
                <option value="">— not in file —</option>
                {pv.headers.map((h) => <option key={h} value={h}>{h}</option>)}
              </select></label>
          ))}
        </div>
        <div className="actions-row tight"><Button type="button" variant={done ? 'quiet' : 'primary'} disabled={missing || done} onClick={onConfirm}>{done ? '✓ Confirmed' : 'Confirm mapping'}</Button></div>
      </div>
    </motion.div>
  );
}
