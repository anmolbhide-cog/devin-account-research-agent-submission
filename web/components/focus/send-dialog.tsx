"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Loader2, Send, ShieldCheck } from "lucide-react";
import { api, isReadOnlyError, type BreakInPlan, type OutreachConfig, type PlanTarget } from "@/lib/api";
import { toast } from "@/lib/toast";
import { Face } from "@/components/person-face";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Pill, primaryBtn, secondaryBtn } from "./bits";
import { cn } from "@/lib/utils";

/** "Send to HeyReach": the confirmation step. Lists exactly who gets which message, says DRY RUN or LIVE in large
 *  letters, lets the rep untick people, and only then calls POST /accounts/{domain}/outreach. The first run is a dry
 *  run unless the rep ticks "Send for real", which is enabled only when the server's guard says live is possible. */
export function SendToHeyReach({ plan, domain, rep, className }: { plan: BreakInPlan; domain: string; rep: string | null; className?: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [cfg, setCfg] = useState<OutreachConfig | null>(null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [forReal, setForReal] = useState(false);
  const [busy, setBusy] = useState(false);

  const sendable = useMemo(() => plan.targets.filter((t) => t.linkedin && !(t.next_step ?? "").startsWith("Do not contact")), [plan.targets]);
  const inSequence = (t: PlanTarget) => /'s sequence/.test(t.next_step ?? "");

  useEffect(() => {
    if (!open) return;
    setSelected(new Set(sendable.filter((t) => !inSequence(t)).map((t) => t.contact_id)));
    setForReal(false);
    api.outreachConfig().then(setCfg).catch(() => setCfg(null));
  }, [open, sendable]);

  const liveAllowed = cfg?.heyreach.mode === "live";
  const live = forReal && liveAllowed;
  const allow = cfg?.heyreach.allowlist;
  const onList = (url: string | null) => {
    if (!url || allow === undefined) return false;
    if (allow === "*") return true;
    const slug = (url.toLowerCase().match(/linkedin\.com\/in\/([^/?#]+)/)?.[1] ?? url.toLowerCase()).replace(/\/$/, "");
    return allow.includes(slug);
  };
  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const go = async () => {
    if (!rep) {
      toast("Sign in first so the send is attributed to you.", { tone: "warning" });
      return;
    }
    setBusy(true);
    try {
      const doc = await api.startOutreach(domain, { rep, contact_ids: [...selected], channel: "linkedin", dry_run: !live });
      toast(doc.mode === "live" ? `Queued ${doc.counts.queued ?? 0} message(s) in HeyReach.` : `Dry run prepared for ${doc.counts.dry_run ?? 0} people. Nothing was sent.`);
      setOpen(false);
      router.push(`/outreach/${doc.outreach_id}`);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start the outreach loop.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };

  const count = selected.size;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={cn(primaryBtn, "whitespace-nowrap", className)} disabled={!sendable.length}>
        <Send className="size-4" /> Send to HeyReach
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[720px]">
          <DialogHeader>
            <DialogTitle>Send LinkedIn messages through HeyReach</DialogTitle>
            <DialogDescription>
              Each person below gets the message shown, through the HeyReach campaign a person started. Intro requests for warm routes stay with you as to-dos; nobody messages your connectors.
            </DialogDescription>
          </DialogHeader>

          <div
            role="status"
            className={cn("flex items-start gap-3 rounded-lg px-4 py-3", live ? "bg-tag-red text-tag-red-foreground" : "bg-tag-yellow text-tag-yellow-foreground")}
          >
            {live ? <AlertTriangle className="mt-0.5 size-5 shrink-0" /> : <ShieldCheck className="mt-0.5 size-5 shrink-0" />}
            <div className="min-w-0">
              <p className="text-[18px] font-semibold leading-tight">{live ? "LIVE: these messages will be sent" : "DRY RUN: nothing will be sent"}</p>
              <p className="mt-0.5 text-[13px]">
                {cfg
                  ? liveAllowed
                    ? live
                      ? `HeyReach is connected, ARA_SEND_LIVE=1, allowlist ${allow === "*" ? "everyone" : `${(allow as string[]).length} profile(s)`}. People off the allowlist stay a dry run.`
                      : "Live sending is possible on this server. Tick \"Send for real\" below to use it; otherwise the exact payloads are stored for review."
                    : `Live sending is off (${cfg.heyreach.reason}). The exact HeyReach payloads are stored and shown on the Outreach page.`
                  : "Checking what the server allows..."}
              </p>
            </div>
          </div>

          <ul className="divide-y divide-border rounded-xl border border-border">
            {sendable.map((t) => {
              const checked = selected.has(t.contact_id);
              const warm = t.route.type === "warm" && !!t.route.via_name;
              const seq = inSequence(t);
              const offList = live && !onList(t.linkedin);
              return (
                <li key={t.contact_id} className={cn("flex gap-3 px-4 py-3", !checked && "opacity-60")}>
                  <Checkbox id={`send-${t.contact_id}`} checked={checked} onCheckedChange={() => toggle(t.contact_id)} className="mt-1.5 size-5" />
                  <Face name={t.name} src={t.photo} size={40} />
                  <div className="min-w-0 flex-1">
                    <label htmlFor={`send-${t.contact_id}`} className="flex cursor-pointer flex-wrap items-center gap-2">
                      <span className="text-[15px] font-semibold">{t.name}</span>
                      <span className="text-[13px] text-muted-foreground">{t.title}</span>
                      {warm ? <Pill className="bg-success-soft text-success">warm via {t.route.via_name}</Pill> : <Pill>cold</Pill>}
                      {seq ? <Pill className="bg-tag-yellow text-tag-yellow-foreground">in a colleague&apos;s sequence</Pill> : null}
                      {offList ? <Pill className="bg-tag-yellow text-tag-yellow-foreground">not on allowlist: dry run</Pill> : null}
                    </label>
                    {t.drafts.linkedin?.body ? (
                      <p className="draft-body mt-1.5 rounded-md bg-muted px-3 py-2 text-[14px]">{t.drafts.linkedin.body}</p>
                    ) : (
                      <p className="mt-1.5 text-[13px] text-danger">No LinkedIn draft; this person will be skipped.</p>
                    )}
                    {warm && t.drafts.intro_request ? (
                      <p className="mt-1 text-[12px] text-muted-foreground">You will get a to-do to ask {t.route.via_name?.split(" ")[0]} for the intro; that note is not sent by ARA.</p>
                    ) : null}
                    {seq ? <p className="mt-1 text-[12px] text-muted-foreground">{t.next_step}</p> : null}
                  </div>
                </li>
              );
            })}
          </ul>

          <DialogFooter className="flex-col items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
            <label className={cn("inline-flex items-center gap-2 text-[14px]", !liveAllowed && "text-muted-foreground")} title={liveAllowed ? "" : cfg?.heyreach.reason ?? ""}>
              <Checkbox checked={forReal} disabled={!liveAllowed} onCheckedChange={(v) => setForReal(v === true)} className="size-5" />
              Send for real{liveAllowed ? "" : " (not available on this server)"}
            </label>
            <div className="flex gap-2">
              <button type="button" onClick={() => setOpen(false)} className={secondaryBtn}>
                Cancel
              </button>
              <button type="button" onClick={go} disabled={busy || !count} className={cn(primaryBtn, live && "bg-danger hover:bg-danger/85")}>
                {busy ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
                {live ? `Send ${count} message${count === 1 ? "" : "s"} now` : `Prepare dry run for ${count}`}
              </button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
