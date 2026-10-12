"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2 } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { ErrorBanner, Loading } from "@/components/empty-state";
import { RepBackgroundCard } from "@/components/rep/background-card";
import { ApiError, isReadOnlyError } from "@/lib/api";
import { useDataMode } from "@/lib/use-api";
import { fetchBackground, markOnboarded, submitLinkedIn, useMe, type RepBackground } from "@/lib/me";

type Step = "loading" | "ask" | "building" | "show";

export function OnboardingFlow() {
  const router = useRouter();
  const params = useSearchParams();
  const rebuild = params?.get("rebuild") === "1";
  const mode = useDataMode();
  const { me, loading: meLoading, error: meError } = useMe();
  const [step, setStep] = useState<Step>("loading");
  const [bg, setBg] = useState<RepBackground | null>(null);
  const [url, setUrl] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!me) return;
    let alive = true;
    fetchBackground(me.id)
      .then((b) => {
        if (!alive) return;
        setBg(b);
        if (b && !b.placeholder && !rebuild) setStep("show");
        else {
          if (b?.linkedin_url) setUrl(b.linkedin_url);
          setStep("ask");
        }
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setError(e instanceof ApiError ? e : new ApiError(0, (e as Error).message));
        setStep("ask");
      });
    return () => {
      alive = false;
    };
  }, [me, rebuild]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!me || !url.trim() || step === "building") return;
    setError(null);
    setStep("building");
    try {
      const built = await submitLinkedIn(me.id, url.trim());
      setBg(built);
      setStep("show");
    } catch (err) {
      if (!isReadOnlyError(err)) setError(err instanceof ApiError ? err : new ApiError(0, (err as Error).message));
      setStep("ask");
    }
  };

  const finish = async () => {
    setDone(true);
    try {
      await markOnboarded();
    } finally {
      router.replace("/");
      router.refresh();
    }
  };

  if (meLoading || (me && step === "loading")) {
    return (
      <div className="mx-auto max-w-3xl py-8">
        <Loading rows={4} />
      </div>
    );
  }
  if (!me) {
    return (
      <div className="mx-auto max-w-md py-16 text-center text-[13px] text-muted-foreground">
        {meError ?? "Not signed in."}{" "}
        <a href="/login" className="text-brand hover:underline">
          Sign in
        </a>
      </div>
    );
  }

  if (step === "show" && bg) {
    return (
      <div className="mx-auto max-w-5xl space-y-5 py-4">
        <header className="space-y-1">
          <h1 className="text-[18px] font-semibold tracking-tight">Here is what Cog knows about you, {me.name.split(" ")[0]}</h1>
          <p className="text-[12px] leading-5 text-muted-foreground">
            Built from your LinkedIn profile and recent posts. Cog uses it to find shared history with people at your accounts
            (same past employer, same school) and to seed your writing voice when there is no sent mail yet.
          </p>
        </header>
        <RepBackgroundCard background={bg} />
        <div className="flex flex-wrap items-center gap-2 border-t pt-4">
          <Button onClick={finish} disabled={done} className="h-9 text-[13px]">
            {done ? <Loader2 className="size-3.5 animate-spin" /> : null}
            Looks right
          </Button>
          {mode === "live" ? (
            <Button variant="outline" className="h-9 text-[13px]" onClick={() => setStep("ask")}>
              Use a different LinkedIn URL
            </Button>
          ) : null}
          {bg.placeholder ? <span className="text-[11px] text-muted-foreground">This is a placeholder; the live API is needed to build the real one.</span> : null}
        </div>
      </div>
    );
  }

  const readOnly = mode === "static";
  return (
    <div className="mx-auto flex max-w-xl flex-col items-center py-10">
      <form onSubmit={submit} className="w-full rounded-md border bg-card p-6 shadow-sm" aria-label="Paste your LinkedIn URL">
        <h1 className="text-[18px] font-semibold tracking-tight">Paste your LinkedIn URL</h1>
        <p className="mt-1 text-[12px] leading-5 text-muted-foreground">
          Signed in as <span className="font-medium text-foreground">{me.name}</span>. Cog reads your profile and your last 10 posts
          through Crustdata (about 11 credits) and writes a short background: who you are, what you can speak to, what you post about.
        </p>
        <div className="mt-4 space-y-1.5">
          <Label htmlFor="linkedin" className="text-[12px]">
            LinkedIn profile URL
          </Label>
          <Input
            id="linkedin"
            type="url"
            inputMode="url"
            autoFocus
            placeholder="https://www.linkedin.com/in/your-handle"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={readOnly || step === "building"}
            className="h-9 text-[13px]"
          />
        </div>
        {readOnly ? (
          <div className="mt-3 flex gap-2 rounded-[4px] bg-[#fbf3db] px-3 py-2.5 text-[13px] leading-5 dark:bg-[#38301f]">
            <span aria-hidden="true">⚠️</span>
            <span>This demo shows saved research, so it cannot build your background yet. Ask an admin to switch Cog to the live research service, then come back here.</span>
          </div>
        ) : null}
        <ErrorBanner error={error} />
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button type="submit" disabled={readOnly || !url.trim() || step === "building"} className="h-9 text-[13px]">
            {step === "building" ? <Loader2 className="size-3.5 animate-spin" /> : null}
            {step === "building" ? "Building (about 20 seconds)" : "Build my background"}
          </Button>
          {bg ? (
            <Button type="button" variant="outline" className="h-9 text-[13px]" onClick={() => setStep("show")}>
              {bg.placeholder ? "View placeholder" : "Keep the current one"}
            </Button>
          ) : (
            <Button type="button" variant="ghost" className="h-9 text-[13px]" onClick={finish} disabled={done}>
              Skip for now
            </Button>
          )}
        </div>
      </form>
    </div>
  );
}
