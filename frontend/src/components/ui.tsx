import { AnimatePresence, animate, motion, useMotionValue, useReducedMotion, useTransform } from 'framer-motion';
import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ImgHTMLAttributes, type ReactNode } from 'react';

/** Button with press feedback and a click ripple. */
type BtnProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onDrag' | 'onDragStart' | 'onDragEnd' | 'onAnimationStart' | 'style'> & {
  variant?: 'primary' | 'ghost' | 'quiet';
  href?: string;
  download?: boolean;
};
export function Button({ variant = 'ghost', className = '', children, href, onClick, ...rest }: BtnProps) {
  const [ripples, setRipples] = useState<{ id: number; x: number; y: number }[]>([]);
  const id = useRef(0);
  const spawn = (e: React.MouseEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const rp = { id: id.current++, x: e.clientX - r.left, y: e.clientY - r.top };
    setRipples((l) => [...l, rp]);
    setTimeout(() => setRipples((l) => l.filter((x) => x.id !== rp.id)), 650);
  };
  const inner = (
    <>
      <span className="btn-label">{children}</span>
      {ripples.map((r) => <span key={r.id} className="ripple" style={{ left: r.x, top: r.y }} />)}
    </>
  );
  if (href) {
    return (
      <motion.a className={`btn ${variant} ${className}`} href={href} whileHover={{ y: -1 }} whileTap={{ scale: 0.96 }}
        onClick={(e) => { spawn(e); (onClick as unknown as ((e: React.MouseEvent) => void) | undefined)?.(e); }}>
        {inner}
      </motion.a>
    );
  }
  return (
    <motion.button className={`btn ${variant} ${className}`} whileHover={rest.disabled ? undefined : { y: -1 }}
      whileTap={rest.disabled ? undefined : { scale: 0.96 }}
      onClick={(e) => { spawn(e); onClick?.(e); }} {...rest}>
      {inner}
    </motion.button>
  );
}

/** Number that counts up whenever its value changes. */
export function CountUp({ value }: { value: number }) {
  const mv = useMotionValue(0);
  const rounded = useTransform(mv, (v) => Math.round(v).toString());
  const still = useReducedMotion();
  useEffect(() => {
    if (still) { mv.set(value); return; }
    const c = animate(mv, value, { duration: 0.8, ease: 'easeOut' });
    return () => c.stop();
  }, [value, mv, still]);
  return <motion.span>{rounded}</motion.span>;
}

export interface ToastMsg { id: number; text: string; kind: 'ok' | 'err' | 'info' }
export function Toasts({ items, dismiss }: { items: ToastMsg[]; dismiss: (id: number) => void }) {
  useEffect(() => {
    const timers = items.map((t) => setTimeout(() => dismiss(t.id), t.kind === 'err' ? 9000 : 3500));
    return () => timers.forEach(clearTimeout);
  }, [items, dismiss]);
  return (
    <div className="toasts" aria-live="polite">
      <AnimatePresence>
        {items.map((t) => (
          <motion.div key={t.id} className={`toast ${t.kind}`} layout
            initial={{ opacity: 0, y: 24, scale: 0.95 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 24, scale: 0.95 }} transition={{ type: 'spring', stiffness: 420, damping: 32 }}
            onClick={() => dismiss(t.id)}>
            {t.text}
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

export function Lightbox({ src, onClose }: { src: string | null; onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {                                   // focus goes to the dialog, then back to the image that opened it
    if (!src) return;
    const from = document.activeElement as HTMLElement | null;
    close.current?.focus();
    return () => from?.focus();
  }, [src]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <AnimatePresence>
      {src && (
        <motion.div className="lightbox" role="dialog" aria-modal="true" aria-label="Evidence image" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose}
          onKeyDown={(e) => { if (e.key === 'Tab') e.preventDefault(); }}>
          <button ref={close} className="lightbox-x" aria-label="Close" onClick={onClose}>×</button>
          <motion.img src={src} alt="Evidence" initial={{ scale: 0.88, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.92, opacity: 0 }} transition={{ type: 'spring', stiffness: 300, damping: 28 }} />
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/** Image with an explicit failure message, so a missing photo or snippet never looks like an empty result. */
export function Img({ src, alt, failText, ...rest }: ImgHTMLAttributes<HTMLImageElement> & { src: string; alt: string; failText: string }) {
  const [failed, setFailed] = useState<string | null>(null);     // the src that failed: a new src is tried again
  if (failed === src) return <div className="img-fail" role="img" aria-label={`${alt} (${failText})`}>{failText}</div>;
  return <img src={src} alt={alt} onError={() => setFailed(src)} {...rest} />;
}

export function Card({ children, className = '', delay = 0 }: { children: ReactNode; className?: string; delay?: number }) {
  return (
    <motion.section className={`card ${className}`} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay, ease: 'easeOut' }}>
      {children}
    </motion.section>
  );
}

const PATHS: Record<string, ReactNode> = {
  photo: <><rect x="3" y="5" width="18" height="14" rx="1.5" /><path d="M3 9.5h18M7 13h3v3H7zM13 13h4M13 16h4" /></>,
  ga: <><path d="M14 3H6v18h12V7z" /><path d="M14 3v4h4M9 12h6M9 12v5h6v-5" /></>,
  label_list: <><path d="M3 7.5h12l6 4.5-6 4.5H3z" /><path d="M7 12h5" /></>,
  wire_list: <><path d="M4 6h5c4 0 2 12 7 12h4" /><circle cx="4" cy="6" r="1.4" /><circle cx="20" cy="18" r="1.4" /></>,
  closeups: <><circle cx="11" cy="11" r="6.5" /><path d="M16 16l5 5M11 8.5v5M8.5 11h5" /></>,
  checklist: <><rect x="5" y="4" width="14" height="17" rx="1.5" /><path d="M9 4V2.8h6V4M8.5 11l1.5 1.5 2.5-3M8.5 16.5h7" /></>,
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  FAIL: <path d="M7 7l10 10M17 7L7 17" />,
  UNREADABLE: <><path d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z" /><path d="M4 20L20 4" /></>,
  PASS: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  CLOSED: <><path d="M20 12a8 8 0 1 1-3-6.2" /><path d="M8.5 11.5l3 3L20 6" /></>,
  NOT_AUTOMATED: <path d="M6 12h12" />,
};
/** Line icons on one 24 px grid. Decorative: the text next to them carries the meaning. */
export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={size < 16 ? 3 : 1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden>{PATHS[name]}</svg>;
}
