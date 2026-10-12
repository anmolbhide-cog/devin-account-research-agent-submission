"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { LOCAL_LOGOS, NAME_DOMAINS, NO_LOGO } from "@/lib/logos.generated";

const SIZES = {
  xs: { box: "size-4 rounded-[4px] text-[8px]", img: "size-3" },
  sm: { box: "size-6 rounded text-[10px]", img: "size-4" },
  md: { box: "size-8 rounded-md text-[12px]", img: "size-5" },
  lg: { box: "size-10 rounded-lg text-[14px]", img: "size-7" },
  xl: { box: "size-12 rounded-xl text-[17px]", img: "size-9" },
} as const;

function normalize(domain: string | null | undefined): string {
  return (domain ?? "")
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, "")
    .replace(/^www\./, "")
    .split("/")[0];
}

/** The domain for a company name we have seen in the data (accounts, customers, curated list), or null. */
export function domainForName(name: string | null | undefined): string | null {
  const k = (name ?? "").trim().toLowerCase().replace(/[\s.,;:]+$/, "");
  if (!k) return null;
  return NAME_DOMAINS[k] ?? NAME_DOMAINS[k.replace(/\s*\(.*$/, "")] ?? NAME_DOMAINS[k.replace(/,? inc\.?$|,? llc$|,? ltd\.?$/, "")] ?? null;
}

/** The company a free-text route names: "…, formerly at Citi", "ex-Capital One", "… @ Ford". */
export function companyInText(text: string | null | undefined): string | null {
  const t = text ?? "";
  const m = t.match(/formerly at ([^,;()]+)/i) ?? t.match(/\bex-([A-Z][^,;()]+)/) ?? t.match(/ @ ([^,;|()]+)/) ?? t.match(/, ([A-Z][^,;()]+)\)?$/);
  return m ? m[1].trim() : null;
}

/** Where to load a company's logo from: the committed copy under public/logos
 *  when the fetch script has one, otherwise Google's favicon service for
 *  accounts researched after the last script run. Null means "don't try". */
export function logoSrc(domain: string | null | undefined): string | null {
  const d = normalize(domain);
  if (!d) return null;
  const ext = LOCAL_LOGOS[d];
  if (ext) return `/logos/${d}.${ext}`;
  if (NO_LOGO.has(d)) return null;
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(d)}&sz=64`;
}

/**
 * Company mark: the logo for a domain, falling back to the first letter of the
 * name in the same box so layouts don't shift when a logo is missing or fails.
 */
export function CompanyLogo({
  domain,
  name,
  size = "sm",
  className,
}: {
  domain: string | null | undefined;
  name?: string | null;
  size?: keyof typeof SIZES;
  className?: string;
}) {
  const src = logoSrc(domain || domainForName(name));
  const [failed, setFailed] = useState<string | null>(null);
  const s = SIZES[size];
  const label = name ?? domain ?? "";
  const letter = (label.trim() || "?").slice(0, 1).toUpperCase();
  const showImg = src !== null && failed !== src;

  return (
    <span
      className={cn("flex shrink-0 items-center justify-center overflow-hidden border border-line bg-white font-semibold text-purple-ink", s.box, className)}
      title={label || undefined}
      aria-hidden="true"
    >
      {showImg ? (
        // Plain <img>: logos are tiny static files (or a third-party favicon
        // service), so next/image's optimizer and remotePatterns buy nothing.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          width={64}
          height={64}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          className={cn("object-contain", s.img)}
          onError={() => setFailed(src)}
        />
      ) : (
        letter
      )}
    </span>
  );
}
