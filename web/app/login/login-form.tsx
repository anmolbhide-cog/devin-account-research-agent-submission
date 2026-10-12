"use client";

import { useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2 } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { CogMark } from "@/components/app-shell";
import { ThemeToggle } from "@/components/theme-toggle";

function safeNext(raw: string | null): string {
  // Same-origin paths only; never bounce to another host.
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/login")) return "/";
  return raw;
}

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params?.get("next") ?? null);
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: identifier.trim(), password }),
        cache: "no-store",
      });
      if (res.ok) {
        let onboarding = false;
        try {
          onboarding = !!((await res.json()) as { onboarding?: boolean }).onboarding;
        } catch {
          /* fine */
        }
        router.replace(onboarding ? "/onboarding" : next);
        router.refresh();
        return;
      }
      let message = "Invalid rep id or password";
      try {
        const body = (await res.json()) as { error?: string };
        if (body.error) message = body.error;
      } catch {
        /* keep generic */
      }
      setError(message);
      setBusy(false);
    } catch {
      setError("Could not reach the server");
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-dvh w-full flex-col bg-background">
      <div className="flex h-11 items-center justify-end px-3">
        <ThemeToggle />
      </div>
      <main className="flex flex-1 items-center justify-center px-4 pb-16">
        <form onSubmit={submit} className="w-full max-w-[360px] rounded-md border bg-card p-6 shadow-sm" aria-label="Sign in to Cog">
          <div className="flex items-center gap-2.5">
            <CogMark className="size-7" />
            <div className="leading-tight">
              <h1 className="text-[18px] font-semibold tracking-tight">Cog</h1>
              <p className="text-[11px] text-muted-foreground">Account research for Devin</p>
            </div>
          </div>
          <p className="mt-4 text-[12px] leading-5 text-muted-foreground">This console is private. Sign in with your rep id or email.</p>
          <div className="mt-4 space-y-1.5">
            <Label htmlFor="identifier" className="text-[12px]">
              Rep id or email
            </Label>
            <Input
              id="identifier"
              name="id"
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              autoFocus
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              placeholder="e.g. anmol"
              className="h-9 text-[13px]"
            />
          </div>
          <div className="mt-3 space-y-1.5">
            <Label htmlFor="password" className="text-[12px]">
              Password
            </Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "password-error" : undefined}
              className="h-9 text-[13px]"
            />
            {error ? (
              <p id="password-error" role="alert" className="text-[12px] text-danger">
                {error}
              </p>
            ) : null}
          </div>
          <Button type="submit" disabled={busy || !password} className="mt-4 h-9 w-full text-[13px]">
            {busy ? <Loader2 className="size-3.5 animate-spin" /> : null}
            Continue
          </Button>
          <p className="mt-3 text-[11px] leading-4 text-muted-foreground">Leave the rep id empty to use the shared admin password.</p>
        </form>
      </main>
    </div>
  );
}
