import { AnimatePresence, motion } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import { api, type CheckInfo, type MappingPreview, type Run } from '../api';
import { Button, Card, Icon, Img } from './ui';

type Slot = 'photo' | 'ga' | 'label_list' | 'wire_list' | 'checklist' | 'closeups';
type SlotInfo = { key: Slot; title: string; hint: string; accept: string; multiple?: boolean };
const PHOTO: SlotInfo = { key: 'photo', title: 'Cabinet photo', hint: 'JPG, PNG or WebP, up to 25 MB', accept: 'image/*' };
const DOCS: SlotInfo[] = [
  { key: 'ga', title: 'GA drawing', hint: 'PDF. Which devices belong where', accept: '.pdf,application/pdf' },
  { key: 'label_list', title: 'Label list', hint: 'Excel or CSV. What each label should say', accept: '.xlsx,.csv' },
  { key: 'wire_list', title: 'Wire list', hint: 'Excel or CSV. Ferrules and wire colours', accept: '.xlsx,.csv' },
  { key: 'closeups', title: 'Terminal close-ups', hint: 'Named by block, like X3_closeup.jpg', accept: 'image/*', multiple: true },
  { key: 'checklist', title: 'QC checklist', hint: 'Your Excel template, filled in for you', accept: '.xlsx' },
];
/** Which document each requirement in the plug-in registry stands for. */
const NEEDS: Record<string, { slot: Slot; text: string }> = {
  ga: { slot: 'ga', text: 'GA drawing' }, labels: { slot: 'label_list', text: 'label list' }, wires: { slot: 'wire_list', text: 'wire list' },
};

function useDrop(slot: SlotInfo, files: File[], onChange: (f: File[]) => void) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const take = (list: FileList | null) => {
    if (!list || !list.length) return;
    onChange(slot.multiple ? [...files, ...Array.from(list)] : [list[0]]);
  };
  return {
    over,
    zone: {
      tabIndex: -1,
      onClick: () => input.current?.click(),
      onDragOver: (e: React.DragEvent) => { e.preventDefault(); setOver(true); },
      onDragLeave: () => setOver(false),
      onDrop: (e: React.DragEvent) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); },
    },
    field: <input ref={input} type="file" hidden accept={slot.accept} multiple={slot.multiple} onChange={(e) => { take(e.target.files); e.target.value = ''; }} />,
  };
}

function Chips({ files, onChange }: { files: File[]; onChange: (f: File[]) => void }) {
  return (
    <AnimatePresence initial={false}>
      {files.map((f, i) => (
        <motion.span key={f.name + i} className="file-chip" layout initial={{ opacity: 0, scale: 0.7 }} animate={{ opacity: 1, scale: 1 }}
          exit={{ opacity: 0, scale: 0.7 }} transition={{ type: 'spring', stiffness: 500, damping: 30 }} onClick={(e) => e.stopPropagation()}>
          <span className="file-name">{f.name}</span>
          <button type="button" aria-label={`Remove ${f.name}`} onClick={() => onChange(files.filter((_, j) => j !== i))}>×</button>
        </motion.span>
      ))}
    </AnimatePresence>
  );
}

function PhotoZone({ files, onChange, busy, elapsed }: { files: File[]; onChange: (f: File[]) => void; busy: boolean; elapsed: number }) {
  const { over, zone, field } = useDrop(PHOTO, files, onChange);
  const [url, setUrl] = useState<string | null>(null);
  const file = files[0];
  useEffect(() => {
    if (!file) { setUrl(null); return; }
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return (
    <motion.div className={`drop photo-zone ${over ? 'over' : ''} ${url ? 'filled' : ''} ${busy ? 'busy' : ''}`} {...zone} animate={{ scale: over ? 1.01 : 1 }}>
      <span className="corner tl" /><span className="corner tr" /><span className="corner bl" /><span className="corner br" />
      <AnimatePresence>
        {url && (
          <motion.div key={url} className="photo-preview" initial={{ opacity: 0, scale: 1.03 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.35 }}>
            <Img src={url} alt="The cabinet photo you chose" failText="No preview for this file. It can still be inspected if it is a JPG, PNG or WebP." />
          </motion.div>
        )}
      </AnimatePresence>
      {!url && !busy && (
        <div className="photo-empty">
          <Icon name="photo" size={34} />
          <h3>Drop the {PHOTO.title.toLowerCase()} here</h3>
          <p>{PHOTO.hint}</p>
          <p className="photo-tips">For the best result: straight on, even light, no glare on the labels.</p>
        </div>
      )}
      <div className="photo-bar">
        <Chips files={files} onChange={onChange} />
        <button type="button" className={`drop-cta ${url ? '' : 'solid'}`} aria-label={`${PHOTO.title}: choose a file`} disabled={busy}>{url ? 'Replace' : 'Choose a photo'}</button>
      </div>
      <AnimatePresence>
        {busy && (
          <motion.div className="scan" role="status" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={(e) => e.stopPropagation()}>
            <span className="scan-line" />
            <div className="scan-text"><b>Reading the cabinet</b><span>{elapsed < 60 ? 'Usually under a minute' : 'Large photos take longer'} · <i>{elapsed}s</i></span></div>
          </motion.div>
        )}
      </AnimatePresence>
      {field}
    </motion.div>
  );
}

function DocRow({ slot, files, onChange }: { slot: SlotInfo; files: File[]; onChange: (f: File[]) => void }) {
  const { over, zone, field } = useDrop(slot, files, onChange);
  return (
    <motion.div className={`drop doc ${over ? 'over' : ''} ${files.length ? 'filled' : ''}`} {...zone} whileTap={{ scale: 0.99 }}>
      <span className="doc-icon">
        <AnimatePresence mode="wait" initial={false}>
          <motion.span key={files.length ? 'ok' : 'no'} initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.4, opacity: 0 }} transition={{ duration: 0.14 }}>
            <Icon name={files.length ? 'check' : slot.key} />
          </motion.span>
        </AnimatePresence>
      </span>
      <div className="doc-text">
        <div className="drop-title">{slot.title}</div>
        {files.length ? <div className="chips-files"><Chips files={files} onChange={onChange} /></div> : <div className="drop-hint">{slot.hint}</div>}
      </div>
      <button type="button" className="drop-cta" aria-label={`${slot.title}: choose ${slot.multiple ? 'files' : 'a file'}`}>{!files.length ? 'Add' : slot.multiple ? 'Add more' : 'Replace'}</button>
      {field}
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

  const missing = (c: CheckInfo) => c.requires.map((r) => NEEDS[r]).filter((n) => n && !files[n.slot].length);
  const ready = checks.filter((c) => isOn(c) && !missing(c).length).length;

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
    if (checks.length && !ready) { onError('Add at least one document, such as the GA drawing. Without it there is nothing to compare the photo with.'); return; }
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

  const status = busy ? 'Inspection running'
    : pending.length ? 'Confirm the columns below to continue'
      : !files.photo.length ? 'Start with a photo of the cabinet'
        : !selected.length ? 'Turn on at least one check'
          : !ready ? 'Add a document to compare the photo with'
          : ready === selected.length ? `Ready: ${ready} of ${selected.length} checks can run`
            : `${ready} of ${selected.length} checks can run. Add documents for the rest`;

  return (
    <form className="new" onSubmit={submit}>
      <div className="page-head">
        <h2>New inspection</h2>
        <p>Add a photo of the cabinet and the documents it should match.</p>
      </div>
      <div className="workbench">
        <PhotoZone files={files.photo} onChange={(f) => setFiles((p) => ({ ...p, photo: f }))} busy={!!busy} elapsed={elapsed} />
        <div className="side">
          <Card className="docs">
            <h3>Documents <small>at least one</small></h3>
            {DOCS.map((s) => <DocRow key={s.key} slot={s} files={files[s.key]} onChange={(f) => setFiles((p) => ({ ...p, [s.key]: f }))} />)}
          </Card>
          <Card className="checks" delay={0.05}>
            <h3>Checks</h3>
            <div className="chips">
              {checksFailed && <span className="muted small">The list of checks could not be loaded. The default checks will run.</span>}
              {checks.map((c) => {
                const need = missing(c);
                return (
                  <motion.button type="button" key={c.id} className={`chip ${isOn(c) ? 'on' : ''} ${need.length ? 'waiting' : ''}`} whileTap={{ scale: 0.95 }}
                    aria-pressed={isOn(c)} onClick={() => toggle(c)} title={`${c.id} v${c.version}`}>
                    <span className="tick"><motion.span initial={false} animate={{ scale: isOn(c) ? 1 : 0 }} transition={{ type: 'spring', stiffness: 600, damping: 26 }}><Icon name="check" size={12} /></motion.span></span>
                    <span>{c.name}</span>
                    <em>{!c.enabled ? 'experimental' : need.length ? `needs ${need[0].text}` : 'ready'}</em>
                  </motion.button>
                );
              })}
            </div>
          </Card>
        </div>
      </div>
      <AnimatePresence>
        {LISTS.filter((k) => previews[k]?.needs_confirmation).map((k) => (
          <MappingPanel key={k} kind={k} pv={previews[k]!} value={mapped[k] ?? {}} done={!!confirmed[k]}
            onChange={(v) => { setMapped((m) => ({ ...m, [k]: v })); setConfirmed((c) => ({ ...c, [k]: false })); }}
            onConfirm={() => setConfirmed((c) => ({ ...c, [k]: true }))} />
        ))}
      </AnimatePresence>
      <div className="dock">
        <label className="field name"><span>Name</span><input value={project} maxLength={120} onChange={(e) => setProject(e.target.value)} /></label>
        <fieldset className="seg"><legend>Strictness</legend>
          {[['conservative', 'Careful', 'Fewest false alarms'], ['balanced', 'Balanced', 'Fewer unreadable items']].map(([v, t, h]) => (
            <label key={v} className={profile === v ? 'on' : ''} title={h}>
              <input type="radio" name="profile" checked={profile === v} onChange={() => setProfile(v)} />
              {profile === v && <motion.span layoutId="seg" className="seg-pill" transition={{ type: 'spring', stiffness: 500, damping: 36 }} />}
              <span>{t}</span>
            </label>
          ))}
        </fieldset>
        <p className="dock-status" aria-live="polite">{status}</p>
        <div className="dock-actions">
          <Button type="button" variant="ghost" onClick={sample} disabled={!!busy}>Try a sample cabinet</Button>
          <Button type="submit" variant="primary" disabled={!!busy || pending.length > 0}>{busy === 'run' ? 'Running…' : pending.length ? 'Confirm columns to run' : 'Run inspection'}</Button>
        </div>
      </div>
    </form>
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
          <span className="muted small">Auto-mapping is {Math.round(pv.confidence * 100)}% sure. Check it once and it is remembered for files with the same headings.</span></div>
        <div className="mapping-grid">
          {pv.fields.map((f) => (
            <label key={f.name} className="field"><span>{f.name.replace('_', ' ')}{f.required && <span className="req"> *</span>}</span>
              <select value={value[f.name] ?? ''} onChange={(e) => { const n = { ...value }; if (e.target.value) n[f.name] = e.target.value; else delete n[f.name]; onChange(n); }}>
                <option value="">Not in this file</option>
                {pv.headers.map((h) => <option key={h} value={h}>{h}</option>)}
              </select></label>
          ))}
        </div>
        <div className="actions-row tight"><Button type="button" variant={done ? 'quiet' : 'primary'} disabled={missing || done} onClick={onConfirm}>{done ? 'Confirmed' : 'Confirm mapping'}</Button></div>
      </div>
    </motion.div>
  );
}
