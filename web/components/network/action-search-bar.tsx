"use client";

import { useEffect, useState, type KeyboardEvent, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Search, Send } from "lucide-react";

/* 21st.dev "action-search-bar", as adapted in GTM OS: an input that opens a list of suggested actions while focused
 * and filters them as you type; free text submits with `onSubmit`, so the bar doubles as a question box.
 * Retokened to Cog (brand / muted / border) at 13px. */

function useDebounce<T>(value: T, delay = 500): T {
  const [v, setV] = useState<T>(value);
  useEffect(() => { const t = setTimeout(() => setV(value), delay); return () => clearTimeout(t); }, [value, delay]);
  return v;
}

export interface Action { id: string; label: string; icon: ReactNode; description?: string; short?: string; end?: string }

const container = {
  hidden: { opacity: 0, height: 0 },
  show: { opacity: 1, height: "auto", transition: { height: { duration: 0.4 }, staggerChildren: 0.1 } },
  exit: { opacity: 0, height: 0, transition: { height: { duration: 0.3 }, opacity: { duration: 0.2 } } },
};
const item = {
  hidden: { opacity: 0, y: 20 },
  show: { opacity: 1, y: 0, transition: { duration: 0.3 } },
  exit: { opacity: 0, y: -10, transition: { duration: 0.2 } },
};

export function ActionSearchBar({ actions, label = "Ask your network", placeholder = "Who do I know who...", onAction, onSubmit, busy, footer }: {
  actions: Action[]; label?: string; placeholder?: string;
  onAction?: (a: Action) => void; onSubmit?: (text: string) => void; busy?: boolean; footer?: ReactNode;
}) {
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const q = useDebounce(query, 150).toLowerCase().trim();
  const result: Action[] | null = focused ? (q ? actions.filter((a) => `${a.label} ${a.description ?? ""}`.toLowerCase().includes(q)) : actions) : null;

  const submit = () => { const t = query.trim(); if (!t || busy) return; onSubmit?.(t); setQuery(""); setFocused(false); };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") { e.preventDefault(); submit(); }
    if (e.key === "Escape") { setFocused(false); (e.target as HTMLInputElement).blur(); }
  };

  return (
    <div className="w-full">
      <div className="relative flex flex-col justify-start">
        <div className="sticky top-0 z-10 w-full bg-card pb-1 pt-1">
          <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.08em] text-brand" htmlFor="network-ask">{label}</label>
          <div className="relative">
            <input id="network-ask" type="text" placeholder={placeholder} value={query} onChange={(e) => setQuery(e.target.value)} onFocus={() => setFocused(true)}
              onBlur={() => setTimeout(() => setFocused(false), 200)} onKeyDown={onKey} disabled={busy} autoComplete="off"
              className="h-9 w-full rounded-lg border bg-transparent pl-3 pr-9 text-[13px] outline-none transition-colors placeholder:text-muted-foreground focus-visible:border-brand focus-visible:ring-3 focus-visible:ring-brand/20 disabled:cursor-not-allowed disabled:bg-muted/60" />
            <button type="button" onClick={submit} aria-label="Ask" className="absolute right-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground hover:text-brand">
              <AnimatePresence mode="popLayout">
                {query.length > 0 ? (
                  <motion.div key="send" initial={{ y: -20, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 20, opacity: 0 }} transition={{ duration: 0.2 }}><Send className="size-4" /></motion.div>
                ) : (
                  <motion.div key="search" initial={{ y: -20, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 20, opacity: 0 }} transition={{ duration: 0.2 }}><Search className="size-4" /></motion.div>
                )}
              </AnimatePresence>
            </button>
          </div>
        </div>
        <div className="w-full">
          <AnimatePresence>
            {focused && result && (
              <motion.div className="mt-1 w-full overflow-hidden rounded-md border bg-card shadow-sm" variants={container} initial="hidden" animate="show" exit="exit">
                <motion.ul>
                  {result.map((a) => (
                    <motion.li key={a.id} className="flex cursor-pointer items-center justify-between rounded-md px-3 py-2 hover:bg-muted" variants={item} layout
                      onMouseDown={(e) => e.preventDefault()} onClick={() => { onAction?.(a); setFocused(false); setQuery(""); }}>
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="text-muted-foreground">{a.icon}</span>
                        <span className="truncate text-[13px] font-medium text-foreground">{a.label}</span>
                        <span className="truncate text-[12px] text-muted-foreground">{a.description}</span>
                      </div>
                      <div className="flex flex-none items-center gap-2 text-[12px] text-muted-foreground">
                        <span>{a.short}</span><span className="text-right">{a.end}</span>
                      </div>
                    </motion.li>
                  ))}
                  {result.length === 0 && <li className="px-3 py-2 text-[12px] text-muted-foreground">Press Enter to ask this as a question</li>}
                </motion.ul>
                <div className="mt-1 border-t px-3 py-2">
                  <div className="flex items-center justify-between text-[12px] text-muted-foreground">
                    <span>{footer ?? "Enter to ask"}</span><span>ESC to close</span>
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
