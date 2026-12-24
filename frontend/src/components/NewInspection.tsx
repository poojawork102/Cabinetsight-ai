import { AnimatePresence, motion } from 'framer-motion';
import { useRef, useState } from 'react';
import { api, type CheckInfo, type Run } from '../api';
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
    <motion.div className={`drop ${over ? 'over' : ''} ${files.length ? 'filled' : ''}`} whileHover={{ y: -2 }} whileTap={{ scale: 0.98 }}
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
      {!files.length && <div className="drop-cta">Click or drop a file</div>}
      <input ref={input} type="file" hidden accept={slot.accept} multiple={slot.multiple}
        onChange={(e) => { take(e.target.files); e.target.value = ''; }} />
    </motion.div>
  );
}

export default function NewInspection({ checks, onRun, onError, onInfo }: {
  checks: CheckInfo[]; onRun: (r: Run) => void; onError: (m: string) => void; onInfo: (m: string) => void;
}) {
  const [files, setFiles] = useState<Record<Slot, File[]>>({ photo: [], ga: [], label_list: [], wire_list: [], checklist: [], closeups: [] });
  const [project, setProject] = useState('Control cabinet QC');
  const [profile, setProfile] = useState('conservative');
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const [busy, setBusy] = useState<null | 'run' | 'sample'>(null);
  const [elapsed, setElapsed] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  const active = picked ?? new Set(checks.filter((c) => c.enabled).map((c) => c.id));
  const selected = checks.filter((c) => active.has(c.id)).map((c) => c.id);
  const toggle = (c: CheckInfo) => { const n = new Set(active); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); setPicked(n); };
  const isOn = (c: CheckInfo) => active.has(c.id);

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
    const fd = new FormData();
    (['photo', 'ga', 'label_list', 'wire_list', 'checklist'] as Slot[]).forEach((k) => files[k][0] && fd.append(k, files[k][0]));
    files.closeups.forEach((f) => fd.append('closeups', f));
    fd.set('project_name', project); fd.set('profile', profile); fd.set('checks', selected.join(','));
    start('run', () => api.createRun(fd));
  };
  const sample = async () => {
    try {
      const s = await api.samples();
      if (!s.samples.length) { onInfo('No bundled sample cabinet found.'); return; }
      start('sample', () => api.runSample(s.samples[0], selected.join(','), profile));
    } catch (e) { onError((e as Error).message); }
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
              {checks.map((c) => (
                <motion.button type="button" key={c.id} className={`chip ${isOn(c) ? 'on' : ''}`} whileTap={{ scale: 0.92 }}
                  onClick={() => toggle(c)} title={`${c.id} v${c.version}${c.enabled ? '' : ' (experimental)'}`}>
                  <motion.span className="tick" animate={{ scale: isOn(c) ? 1 : 0, width: isOn(c) ? 14 : 0 }}>✓</motion.span>
                  {c.name}{!c.enabled && <em> · experimental</em>}
                </motion.button>
              ))}
            </div>
          </div>
          <div className="actions-row">
            <Button type="button" variant="ghost" onClick={sample} disabled={!!busy}>Try a sample cabinet</Button>
            <Button type="submit" variant="primary" disabled={!!busy}>{busy === 'run' ? 'Running…' : 'Run inspection'}</Button>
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
