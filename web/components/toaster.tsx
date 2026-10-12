"use client";

import { useEffect, useState } from "react";
import { subscribeToasts, type ToastItem } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function Toaster() {
  const [items, setItems] = useState<ToastItem[]>([]);
  useEffect(() => subscribeToasts(setItems), []);
  if (!items.length) return null;
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-[60] flex flex-col items-center gap-2 px-4">
      {items.map((t) => (
        <div
          key={t.id}
          role="status"
          className={cn(
            "pointer-events-auto rounded-md border px-3 py-1.5 text-[12px] shadow-sm",
            t.tone === "warning" ? "border-warning/40 bg-warning-soft text-foreground" : "border-border bg-card text-foreground",
          )}
        >
          {t.message}
        </div>
      ))}
    </div>
  );
}
