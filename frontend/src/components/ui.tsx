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

export function Spinner() {
  return <motion.span className="spinner" animate={{ rotate: 360 }} transition={{ repeat: Infinity, ease: 'linear', duration: 0.9 }} />;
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
            initial={{ opacity: 0, x: 40, scale: 0.95 }} animate={{ opacity: 1, x: 0, scale: 1 }}
            exit={{ opacity: 0, x: 40, scale: 0.95 }} transition={{ type: 'spring', stiffness: 420, damping: 32 }}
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
