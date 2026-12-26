import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { api, isDemo, type CheckInfo, type Health, type Run } from './api';
import History from './components/History';
import NewInspection from './components/NewInspection';
import Results from './components/Results';
import { Button, Toasts, type ToastMsg } from './components/ui';

type View = 'new' | 'result' | 'history';
const TABS: { id: View; label: string }[] = [{ id: 'new', label: 'New inspection' }, { id: 'result', label: 'Results' }, { id: 'history', label: 'History' }];

// The address bar holds the screen (#/new, #/history, #/runs/<id>) so Back, Forward, reload and links work without a router library.
const runHash = (id: string) => `#/runs/${id}`;
const go = (hash: string) => { window.location.hash = hash; };

let entered = false;
/** One screen. If the control that opened it is gone, focus moves here instead of being lost. */
function Screen({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const first = useRef(!entered);                    // on page load the browser's own focus is left alone
  useEffect(() => { entered = true; if (!first.current && document.activeElement === document.body) ref.current?.focus({ preventScroll: true }); }, []);
  return (
    <motion.div ref={ref} tabIndex={-1} className="screen" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.22 }}>
      {children}
    </motion.div>
  );
}

export default function App() {
  const [view, setView] = useState<View>('new');
  const [run, setRun] = useState<Run | null>(null);
  const [health, setHealth] = useState<Health | null | 'down'>(null);
  const [checks, setChecks] = useState<CheckInfo[]>([]);
  const [checksFailed, setChecksFailed] = useState(false);
  const shown = useRef<string | null>(null);        // run currently in `run`
  const [toasts, setToasts] = useState<ToastMsg[]>([]);
  const [rechecking, setRechecking] = useState(false);

  const toast = useCallback((text: string, kind: ToastMsg['kind'] = 'info') => setToasts((t) => [...t, { id: Date.now() + Math.random(), text, kind }]), []);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const err = useCallback((m: string) => toast(m, 'err'), [toast]);

  useEffect(() => {
    api.health().then(setHealth).catch((e) => { setHealth('down'); err((e as Error).message); });
    api.checks().then((c) => setChecks(c.checks)).catch(() => setChecksFailed(true));
  }, [err]);

  const show = useCallback((r: Run) => {
    shown.current = r.run_id; setRun(r); setView('result'); window.scrollTo({ top: 0, behavior: 'smooth' });
    if (window.location.hash !== runHash(r.run_id)) go(runHash(r.run_id));
  }, []);
  useEffect(() => {
    let latest = 0;
    const route = async () => {
      const mine = ++latest;                          // a slower, older load must not replace a newer screen
      const id = window.location.hash.match(/^#\/runs\/([\w-]+)$/)?.[1];
      if (!id) { setView(window.location.hash === '#/history' ? 'history' : 'new'); return; }
      if (id === shown.current) { setView('result'); return; }
      try {
        const r = isDemo(id) ? await api.demo() : await api.getRun(id);
        if (mine === latest) show(r);
      } catch (e) {
        if (mine !== latest) return;
        err((e as Error).message);
        window.history.replaceState(null, '', '#/history'); setView('history');
      }
    };
    route();
    window.addEventListener('hashchange', route);
    return () => { latest = -1; window.removeEventListener('hashchange', route); };
  }, [show, err]);
  const recheck = async (f: File) => {
    if (!run) return;
    setRechecking(true);
    try { const r = await api.recheck(run.run_id, f); const closed = r.results.filter((x) => x.verdict === 'CLOSED').length; show(r); toast(closed ? `${closed} finding${closed > 1 ? 's' : ''} closed` : 'Re-check complete', 'ok'); }
    catch (e) { err((e as Error).message); } finally { setRechecking(false); }
  };

  const ocrDown = health && health !== 'down' && !health.ocr_engine;
  return (
    <MotionConfig reducedMotion="user">
      <header className="top">
        <div className="brand">
          <motion.svg width="28" height="28" viewBox="0 0 28 28" whileHover={{ rotate: 90 }} transition={{ type: 'spring', stiffness: 200 }}>
            <rect x="2" y="2" width="24" height="24" rx="7" fill="#2f5bea" /><circle cx="14" cy="14" r="5" fill="none" stroke="#fff" strokeWidth="2.2" /><circle cx="14" cy="14" r="1.6" fill="#fff" />
          </motion.svg>
          <div><b>CabinetSight</b><span>Precision-first cabinet QC</span></div>
        </div>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={`tab ${view === t.id ? 'active' : ''}`} disabled={t.id === 'result' && !run} aria-current={view === t.id ? 'page' : undefined}
              onClick={() => go(t.id === 'result' && run ? runHash(run.run_id) : `#/${t.id}`)}>
              {view === t.id && <motion.span layoutId="tab-underline" className="tab-ul" transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
              <span>{t.label}</span>
            </button>
          ))}
        </nav>
        <motion.div className={`health ${health === 'down' ? 'bad' : health ? (ocrDown ? 'warn' : 'ok') : ''}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
          <i />{health === null ? 'checking…' : health === 'down' ? 'offline' : ocrDown ? 'OCR unavailable' : `online · ${health.ocr_engine}`}
        </motion.div>
      </header>
      <main>
        {health === 'down' && (
          <motion.div className="notice bad" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}>
            <span>The backend is not reachable. You can still look around with recorded demo data (clearly labelled, never mixed with real results).</span>
            <Button variant="quiet" onClick={async () => { try { show(await api.demo()); } catch (e) { err((e as Error).message); } }}>Replay demo</Button>
          </motion.div>
        )}
        {ocrDown && <motion.div className="notice" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}>No OCR engine is installed, so every text check will report Unreadable (never Fail).</motion.div>}
        <AnimatePresence mode="wait">
          <Screen key={view}>
            {view === 'new' && <NewInspection checks={checks} checksFailed={checksFailed} onRun={(r) => { show(r); toast('Inspection complete', 'ok'); }} onError={err} onInfo={(m) => toast(m)} />}
            {view === 'result' && run && <Results run={run} onRecheck={recheck} rechecking={rechecking} onToast={(m) => toast(m)} />}
            {view === 'history' && <History onOpen={(id) => go(runHash(id))} onNew={() => go('#/new')} onError={err} />}
          </Screen>
        </AnimatePresence>
      </main>
      <footer>CabinetSight runs on your machine. Photos and documents are not sent to any third party.</footer>
      <Toasts items={toasts} dismiss={dismiss} />
    </MotionConfig>
  );
}
