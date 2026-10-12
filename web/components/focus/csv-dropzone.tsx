"use client";

import { useRef, useState, type DragEvent } from "react";
import { FileUp, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Drop zone for LinkedIn's Connections.csv. Built on plain shadcn/Tailwind (the 21st.dev registry needs an account
 * key to install from), in the same clean dashed-card style as the 21st file-upload components.
 */
export function CsvDropzone({ onFile, busy, compact, error }: { onFile: (f: File) => void; busy?: string | null; compact?: boolean; error?: string | null }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const take = (files: FileList | null) => {
    const f = files?.[0];
    if (f) onFile(f);
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    take(e.dataTransfer.files);
  };
  return (
    <div className="space-y-2">
      <div
        role="button"
        tabIndex={0}
        aria-label="Upload your LinkedIn Connections.csv"
        onClick={() => input.current?.click()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            input.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed text-center transition-colors focus-visible:outline-2 focus-visible:outline-ring",
          compact ? "px-4 py-5 sm:flex-row sm:gap-3 sm:text-left" : "px-6 py-12",
          over ? "border-primary bg-brand-soft" : "border-border bg-card hover:border-border-strong hover:bg-muted",
        )}
      >
        <span className={cn("flex items-center justify-center rounded-full bg-muted text-muted-foreground", compact ? "size-10" : "size-14")}>
          {busy ? <Loader2 className="size-6 animate-spin" /> : <FileUp className={compact ? "size-5" : "size-7"} />}
        </span>
        <div className="space-y-0.5">
          <p className={cn("font-semibold", compact ? "text-[15px]" : "text-[18px]")}>
            {busy ? `Reading ${busy}…` : compact ? "Drop a newer Connections.csv to refresh" : "Drop your LinkedIn Connections.csv here"}
          </p>
          <p className="text-[14px] text-muted-foreground">or click to choose the file. It stays private to you.</p>
        </div>
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => {
            take(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      <p className="text-[13px] text-muted-foreground">
        How to get it: on LinkedIn open <span className="text-foreground">Settings → Data privacy → Get a copy of your data</span>, pick{" "}
        <span className="text-foreground">Connections</span>, and LinkedIn emails you the file in about 10 minutes.
      </p>
      {error ? (
        <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-[14px] text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
