"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";

/** First letters of the first and last words: "Hadi Saab" -> "HS", "Kailash A." -> "KA". */
export function initialsOf(name: string | null | undefined): string {
  const parts = (name ?? "")
    .replace(/\(.*?\)/g, " ")
    .replace(/[,]/g, " ")
    .split(/\s+/)
    .filter((w) => /^[\p{L}\p{N}]/u.test(w));
  if (parts.length === 0) return "?";
  const a = parts[0][0] ?? "";
  const b = parts.length > 1 ? (parts[parts.length - 1][0] ?? "") : "";
  return (a + b).toUpperCase();
}

/** Photo candidates in the order to try: files saved under /faces (ara.people_photos) first, because LinkedIn and
 *  CDN links expire; then any remote photo URL. Empty and duplicate values are dropped. */
export function faceCandidates(...srcs: (string | null | undefined)[]): string[] {
  const out = [...new Set(srcs.filter((s): s is string => !!s && s.trim() !== ""))];
  return [...out.filter((s) => s.startsWith("/faces/")), ...out.filter((s) => !s.startsWith("/faces/"))];
}

/**
 * The one face component: every person in the console renders through it (buying map, team tree, tables, warm
 * routes, person sheet, signals, messages). Tries the local /faces file first, then the photo URL, then falls back
 * to initials in the same circle, so rows never shift and a face is never a blank circle. `fill` paints the initials
 * disc (the buying map passes the buying-role colour); `ring` draws an outer ring in that colour.
 */
export function Face({
  name,
  src,
  srcs,
  size = 18,
  className,
  fill,
  ring,
  title,
}: {
  name: string | null | undefined;
  src?: string | null;
  srcs?: (string | null | undefined)[];
  size?: number;
  className?: string;
  fill?: string;
  ring?: string;
  title?: string;
}) {
  const candidates = useMemo(() => faceCandidates(src, ...(srcs ?? [])), [src, srcs]);
  const key = candidates.join("|");
  const [failed, setFailed] = useState(0);
  useEffect(() => setFailed(0), [key]);
  const current = candidates[failed];
  const label = title ?? name ?? "";
  const shadow = ring ? `0 0 0 2px var(--card), 0 0 0 4px ${ring}` : undefined;
  if (current) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        key={current}
        src={current}
        alt=""
        title={title}
        width={size}
        height={size}
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed((n) => n + 1)}
        className={cn("inline-block flex-none shrink-0 rounded-full bg-muted object-cover ring-1 ring-line", className)}
        style={{ width: size, height: size, boxShadow: shadow }}
      />
    );
  }
  return (
    <span
      aria-label={label || undefined}
      title={title}
      role="img"
      className={cn(
        "inline-flex flex-none shrink-0 select-none items-center justify-center rounded-full font-semibold",
        fill ? "text-white" : "bg-brand-soft text-brand",
        className,
      )}
      style={{ width: size, height: size, fontSize: Math.max(8, Math.round(size * 0.4)), background: fill, boxShadow: shadow }}
    >
      {initialsOf(name)}
    </span>
  );
}
