"use client";

/**
 * Rep-facing versions of two backend payloads on the Your voice page: the learning summary (a markdown report with
 * raw variant keys and p-values) and the style card (a JSON blob of writing stats). Both are read here and said in
 * plain words; the raw forms never reach the page.
 */

const VARIANT: Record<string, string> = {
  signal_led: "Opening on a recent event",
  use_case_led: "Opening on a use case",
  warm_path_led: "Opening on a mutual connection",
  call_led: "Following up a call",
};
const FORMAT: Record<string, string> = {
  email: "email",
  email_followup: "follow-up email",
  linkedin_message: "LinkedIn message",
  linkedin_note: "LinkedIn note",
  internal_forward: "note for a teammate to forward",
};

function words(key: string, map: Record<string, string>): string {
  return map[key] ?? key.replace(/[_:]+/g, " ");
}

function tableRows(md: string, heading: RegExp): string[][] {
  const at = md.search(heading);
  if (at < 0) return [];
  const lines = md.slice(at).split("\n").slice(1);
  const out: string[][] = [];
  let started = false;
  for (const line of lines) {
    if (line.trim().startsWith("|")) {
      started = true;
      const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      if (cells.every((c) => /^-+$/.test(c))) continue;
      out.push(cells);
    } else if (started) break;
  }
  return out.slice(1); // drop the header row
}

export function LearnedSummary({ markdown }: { markdown: string }) {
  const rules = markdown.match(/Rules \((\d+) active, (\d+) candidate/i);
  const ab = tableRows(markdown, /## A\/B cells/i);
  const drafted = ab.reduce((n, r) => n + (Number(r[2]) || 0), 0);
  const sent = ab.reduce((n, r) => n + (Number(r[3]) || 0), 0);
  const replied = ab.reduce((n, r) => n + (Number(r[4]) || 0), 0);
  const clearAb = ab.filter((r) => r[8] && r[8] !== "insufficient");
  const calls = Number(markdown.match(/Call findings \((\d+) extracted/i)?.[1] ?? 0);
  const clearCalls = tableRows(markdown, /## Call findings/i).filter((r) => r[5] && r[5] !== "insufficient");

  const lines: string[] = [];
  if (rules) {
    const a = Number(rules[1]);
    const c = Number(rules[2]);
    lines.push(
      `${a} writing rule${a === 1 ? "" : "s"} in use${c ? `, and ${c} more Cog is still checking` : ""}. They come from how you edit drafts.`,
    );
  }
  if (ab.length) {
    lines.push(
      clearAb.length
        ? `What gets replies: ${clearAb.map((r) => `${words(r[0], VARIANT).toLowerCase()} as a ${words(r[1], FORMAT)} (${r[8]})`).join("; ")}.`
        : `Cog has drafted ${drafted} message${drafted === 1 ? "" : "s"} for you and ${sent} ${sent === 1 ? "was" : "were"} sent${sent ? `, with ${replied} repl${replied === 1 ? "y" : "ies"}` : ""}. That is too few to tell which kind of opening gets more replies; it needs about 10 sent of each kind.`,
    );
  }
  if (calls) {
    lines.push(
      clearCalls.length
        ? `From your calls: ${clearCalls.map((r) => `${words(r[0], {}).toLowerCase()} (${r[5]})`).join("; ")}.`
        : `Cog has read ${calls} call${calls === 1 ? "" : "s"}. That is too few to tell what leads to a meeting yet.`,
    );
  }
  if (!lines.length) lines.push("Cog is still collecting your feedback. Approve or edit a few messages to get started.");
  return (
    <ul className="space-y-2 text-[13.5px] leading-relaxed text-text-secondary">
      {lines.map((l) => (
        <li key={l} className="flex gap-2">
          <span className="mt-[9px] size-1.5 flex-none rounded-full bg-brand/60" aria-hidden />
          <span>{l}</span>
        </li>
      ))}
    </ul>
  );
}

function list(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.trim() !== "") : [];
}

function scale(n: unknown, low: string, mid: string, high: string): string | null {
  if (typeof n !== "number") return null;
  return n <= 2 ? low : n >= 4 ? high : mid;
}

/** The style card in plain words: length, tone, how you open, ask and sign off, phrases you use and avoid. */
export function StyleCardSummary({ card }: { card: Record<string, unknown> }) {
  const sc = (card.style_card && typeof card.style_card === "object" ? card.style_card : card) as Record<string, unknown>;
  const len = typeof sc.typical_length_words === "number" ? Math.round(sc.typical_length_words) : null;
  const sentence = typeof sc.avg_sentence_len === "number" ? Math.round(sc.avg_sentence_len) : null;
  const tone = [scale(sc.formality_1to5, "casual", "neither stiff nor casual", "formal"), scale(sc.humor_1to5, "mostly serious", "a little dry humor", "playful")]
    .filter(Boolean)
    .join(", ");
  const questions = typeof sc.question_rate === "number" && sc.question_rate > 0.1 ? "You ask a question in most messages." : null;
  const greet = list(sc.greeting_forms).map((g) => g.replace(/<name>/g, "Name"));
  const signoff = list(sc.signoff_forms).map((g) => g.replace(/<name>/g, "your name"));
  const fav = list(sc.favorite_phrases);
  const avoid = list(sc.banned_phrases);
  const examples = list(sc.examples).slice(0, 3);
  const count = typeof sc.source_count === "number" ? sc.source_count : null;
  const rows: [string, string][] = [];
  if (len) rows.push(["Length", `About ${len} words${sentence ? `, short sentences of about ${sentence} words` : ""}.`]);
  if (tone) rows.push(["Tone", `${tone.charAt(0).toUpperCase()}${tone.slice(1)}.${questions ? ` ${questions}` : ""}`]);
  if (greet.length || signoff.length) rows.push(["Open and close", [greet.length ? `Opens with “${greet[0]}”` : "", signoff.length ? `signs off “${signoff[0]}”` : ""].filter(Boolean).join(", ") + "."]);
  if (typeof sc.how_they_ask === "string" && sc.how_they_ask) rows.push(["How you ask", sc.how_they_ask]);
  return (
    <div className="card mt-2 space-y-4 p-4 text-[13.5px] leading-relaxed sm:p-5">
      {count ? <p className="text-[12.5px] text-muted-foreground">Built from {count} of your sent messages.</p> : null}
      <dl className="space-y-2">
        {rows.map(([k, v]) => (
          <div key={k} className="grid gap-1 sm:grid-cols-[140px_minmax(0,1fr)] sm:gap-3">
            <dt className="text-muted-foreground">{k}</dt>
            <dd className="text-foreground">{v}</dd>
          </div>
        ))}
      </dl>
      {fav.length ? (
        <div>
          <div className="mb-1.5 text-[12.5px] text-muted-foreground">Phrases you use</div>
          <div className="flex flex-wrap gap-1.5">
            {fav.map((p) => (
              <span key={p} className="rounded-md bg-success-soft px-2 py-0.5 text-[12.5px] text-success">{p}</span>
            ))}
          </div>
        </div>
      ) : null}
      {avoid.length ? (
        <div>
          <div className="mb-1.5 text-[12.5px] text-muted-foreground">Phrases Cog never writes for you</div>
          <div className="flex flex-wrap gap-1.5">
            {avoid.map((p) => (
              <span key={p} className="rounded-md bg-muted px-2 py-0.5 text-[12.5px] text-muted-foreground line-through decoration-muted-foreground/50">{p}</span>
            ))}
          </div>
        </div>
      ) : null}
      {examples.length ? (
        <div>
          <div className="mb-1.5 text-[12.5px] text-muted-foreground">Lines that sound like you</div>
          <ul className="space-y-1">
            {examples.map((e) => (
              <li key={e} className="border-l-2 border-brand/40 pl-2 italic text-text-secondary">{e}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
