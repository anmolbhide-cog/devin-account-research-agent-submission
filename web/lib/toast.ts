/** Tiny global toast store: `toast("message")` from anywhere, `<Toaster />` renders it once in the shell. */

export interface ToastItem {
  id: number;
  message: string;
  tone: "neutral" | "warning";
}

type Listener = (items: ToastItem[]) => void;

let items: ToastItem[] = [];
let seq = 0;
const listeners = new Set<Listener>();

function emit() {
  for (const l of listeners) l(items);
}

export function toast(message: string, opts: { tone?: ToastItem["tone"]; ms?: number } = {}): void {
  if (typeof window === "undefined") return;
  // Collapse identical back-to-back messages (e.g. the read-only notice fired twice).
  if (items.some((i) => i.message === message)) return;
  const id = ++seq;
  items = [...items, { id, message, tone: opts.tone ?? "neutral" }];
  emit();
  window.setTimeout(() => {
    items = items.filter((i) => i.id !== id);
    emit();
  }, opts.ms ?? 2800);
}

export function subscribeToasts(listener: Listener): () => void {
  listeners.add(listener);
  listener(items);
  return () => {
    listeners.delete(listener);
  };
}
