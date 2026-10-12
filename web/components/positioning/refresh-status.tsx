"use client";

/** A small pill saying whether the last check of Cognition's sites found anything to update. */

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { fmtDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { humanDate, type RefreshStatus as Status } from "./kb";
import { Citation } from "./kb-prose";

export function RefreshStatus({ status }: { status: Status | null }) {
  if (!status) return null;
  const n = status.updates.length;
  const checked = status.checkedAt ? fmtDate(status.checkedAt) : null;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className={cn(
            "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-[12.5px] font-medium transition-colors",
            n
              ? "bg-[#fbf3db] text-[#8a5a00] hover:bg-[#f7e9c0] dark:bg-[#38301f] dark:text-[#ffdc99] dark:hover:bg-[#45391f]"
              : "bg-[#edf3ec] text-[#2f6b4a] hover:bg-[#dfece0] dark:bg-[#1f2d25] dark:text-[#8ed1a8] dark:hover:bg-[#25382d]",
          )}
        >
          <span className={cn("size-1.5 rounded-full", n ? "bg-[#cb912f]" : "bg-[#448361]")} aria-hidden="true" />
          {n ? `${n} suggested update${n === 1 ? "" : "s"}` : "Up to date"}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(92vw,380px)] p-0">
        <div className="border-b border-border px-4 py-3">
          <div className="text-[14px] font-semibold">{n ? `${n} suggested update${n === 1 ? "" : "s"}` : "Up to date"}</div>
          <p className="mt-0.5 text-[12.5px] leading-[1.5] text-muted-foreground">
            {checked ? `Checked ${checked} against Cognition's websites and release notes. ` : ""}
            {n ? "A teammate reviews these before anything on these pages changes." : "Nothing new changes what we say."}
          </p>
        </div>
        {n ? (
          <ul className="max-h-[360px] divide-y divide-border overflow-y-auto">
            {status.updates.map((u) => (
              <li key={u.url} className="space-y-1 px-4 py-3">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-muted-foreground">
                  {u.page ? <span className="font-medium text-foreground">{u.page}</span> : null}
                  {u.changed ? <span>changed {humanDate(u.changed)}</span> : null}
                  <Citation href={u.url} className="mx-0" />
                </div>
                <p className="text-[13.5px] leading-[1.5]">{u.note}</p>
                {u.check.length ? <p className="text-[12px] text-muted-foreground">Double-check: {u.check.join(", ")}</p> : null}
              </li>
            ))}
          </ul>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
