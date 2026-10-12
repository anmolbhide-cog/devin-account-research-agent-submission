"use client";

import { ExternalLink } from "lucide-react";
import type { OrgChart, OrgEdge, OrgEdgeItem, OrgNode } from "@/lib/api";
import { Face } from "@/components/person-face";
import { firstName, fmtDate } from "@/lib/format";
import { cn } from "@/lib/utils";

/* The proof behind a line: every post, comment and reaction between two people, both directions, with dates and
 * links. Read from the org-chart payload's engagement edges (ara.researchers.hierarchy.chart_payload). */

export const ROLE_RING: Record<string, string> = {
  economic_buyer: "var(--brand)",
  champion: "var(--success)",
  technical_evaluator: "color-mix(in oklch, var(--foreground) 70%, transparent)",
  blocker: "var(--danger)",
  adjacent: "var(--warning)",
  wider_net: "var(--border-strong)",
  unknown: "var(--border-strong)",
};

const REACTION: Record<string, string> = { LIKE: "liked", PRAISE: "celebrated", EMPATHY: "loved", INTEREST: "found insightful", APPRECIATION: "supported", ENTERTAINMENT: "found funny" };
const EMOJI: Record<string, string> = { reaction: "👍", comment: "💬", reply: "↩️", repost: "🔁", mention: "🏷️", coauthor: "✍️" };

export { firstName };

/** Engagement edges touching one person, two-way and strongest first. */
export function edgesOf(chart: OrgChart, id: string): OrgEdge[] {
  return chart.edges
    .filter((e) => e.kind === "engagement" && (e.src === id || e.dst === id))
    .sort((a, b) => Number(b.reciprocal) - Number(a.reciprocal) || b.strength - a.strength);
}

export function otherEnd(e: OrgEdge, id: string): string {
  return e.src === id ? e.dst : e.src;
}

/** "🤝 two-way · 💬 3 · 👍 5" */
export function pillOf(e: OrgEdge): string {
  const items = e.items ?? [];
  const talk = items.filter((i) => i.kind !== "reaction").length;
  const likes = items.filter((i) => i.kind === "reaction").length;
  const known = talk + likes;
  const rest = Math.max(0, e.count - known);
  const parts = [talk ? `💬 ${talk}` : "", likes ? `👍 ${likes}` : "", rest ? `+${rest}` : ""].filter(Boolean);
  return (e.reciprocal ? "🤝 two-way · " : "") + (parts.length ? parts.join(" · ") : `${e.count} interaction${e.count === 1 ? "" : "s"}`);
}

export function strengthWord(s: number): string {
  return s >= 0.5 ? "strong" : s >= 0.15 ? "medium" : "light";
}

function verb(i: OrgEdgeItem): string {
  if (i.kind === "reaction") return REACTION[i.reaction_type ?? ""] ?? "reacted to";
  if (i.kind === "comment") return "commented on";
  if (i.kind === "reply") return "replied to";
  if (i.kind === "repost") return "reposted";
  if (i.kind === "mention") return "mentioned";
  return "co-authored with";
}

export function ItemRow({ i }: { i: OrgEdgeItem }) {
  const post = i.kind === "reaction" || i.kind === "comment" || i.kind === "repost";
  return (
    <li className="space-y-1">
      <div className="text-[12px] leading-4">
        <span className="mr-1" aria-hidden>{EMOJI[i.kind] ?? "•"}</span>
        <span className="font-medium">{firstName(i.src_name)}</span> <span className="text-muted-foreground">{verb(i)}</span>{" "}
        <span className="font-medium">{firstName(i.dst_name)}</span>
        {post ? <span className="text-muted-foreground">&apos;s post</span> : i.kind === "reply" ? <span className="text-muted-foreground">&apos;s comment</span> : null}
        {i.at ? <span className="num text-muted-foreground"> · {fmtDate(i.at)}</span> : null}
      </div>
      {i.text ? (
        <blockquote className={cn("line-clamp-3 border-l-2 border-tie pl-2 text-[12px] leading-relaxed", i.kind === "reaction" ? "text-muted-foreground" : "text-foreground")}>
          {i.kind === "reaction" ? <span className="text-muted-foreground/80">Post: </span> : null}
          {i.text}
        </blockquote>
      ) : null}
      {i.post_url ? (
        <a href={i.post_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] text-brand hover:underline">
          Open post <ExternalLink className="size-3" />
        </a>
      ) : null}
    </li>
  );
}

/** Both directions of one line, newest first, with a small strength bar. */
export function EdgeEvidence({ e, byId, limit = 12 }: { e: OrgEdge; byId: Map<string, OrgNode>; limit?: number }) {
  const a = byId.get(e.src), b = byId.get(e.dst);
  const items = (e.items ?? []).slice(0, limit);
  const ab = items.filter((i) => i.src === e.src);
  const ba = items.filter((i) => i.src === e.dst);
  const dirs: [OrgNode | undefined, OrgNode | undefined, OrgEdgeItem[]][] = [[a, b, ab], [b, a, ba]];
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-[12px]">
        <span className="text-muted-foreground">Strength</span>
        <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-border"><span className="block h-full rounded-full bg-tie" style={{ width: `${Math.max(4, Math.round(e.strength * 100))}%` }} /></span>
        <span className="text-muted-foreground">{strengthWord(e.strength)}{e.reciprocal ? " · two-way" : " · one-way"}</span>
      </div>
      {e.reason ? <p className="text-[12px] leading-[17px] text-muted-foreground">{e.reason}</p> : null}
      {dirs.map(([s, d, list], k) =>
        s && d && list.length ? (
          <section key={k}>
            <div className="mb-1.5 text-[12px] font-medium text-muted-foreground">{firstName(s.name)} → {firstName(d.name)} · {list.length}</div>
            <ol className="space-y-2.5">{list.map((i, j) => <ItemRow key={j} i={i} />)}</ol>
          </section>
        ) : null,
      )}
      {!items.length ? <p className="text-[12px] text-muted-foreground">{e.count} interaction{e.count === 1 ? "" : "s"} on record; the posts were not kept in this export.</p> : null}
    </div>
  );
}

/** Everyone this person is connected to on the chart, each with the posts behind the line. */
export function RelationshipEvidence({ chart, id, onPerson, limit = 8 }: { chart: OrgChart; id: string; onPerson?: (id: string) => void; limit?: number }) {
  const byId = new Map(chart.nodes.map((n) => [n.id, n]));
  const edges = edgesOf(chart, id).slice(0, limit);
  if (!edges.length) return <p className="text-[12.5px] text-muted-foreground">No likes, comments or replies between this person and anyone else on the chart in the last year.</p>;
  return (
    <ul className="space-y-3">
      {edges.map((e) => {
        const o = byId.get(otherEnd(e, id));
        if (!o) return null;
        return (
          <li key={`${e.src}|${e.dst}`} className="rounded-lg border px-2.5 py-2">
            <div className="mb-2 flex items-center gap-2">
              <Face src={o.photo_url} name={o.name} size={24} fill={ROLE_RING[o.role]} />
              {onPerson ? (
                <button type="button" onClick={() => onPerson(o.id)} className="min-w-0 truncate text-left text-[13px] font-medium text-brand hover:underline">{o.name}</button>
              ) : (
                <span className="min-w-0 truncate text-[13px] font-medium">{o.name}</span>
              )}
              <span className={cn("ml-auto shrink-0 whitespace-nowrap text-[11px]", e.reciprocal ? "font-medium" : "text-muted-foreground")}>{pillOf(e)}</span>
            </div>
            <EdgeEvidence e={e} byId={byId} limit={6} />
          </li>
        );
      })}
    </ul>
  );
}
