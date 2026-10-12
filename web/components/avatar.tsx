"use client";

import { Face, initialsOf } from "@/components/person-face";

export const initials = initialsOf;

/** Stable hue from a name so initials avatars stay the same colour across renders and views. */
export function hueOf(name: string | null | undefined): number {
  let h = 0;
  for (const ch of name ?? "") h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

/** Kept for the buying map's call sites; renders the shared Face (local /faces file, then photo URL, then initials). */
export function Avatar({ src, name, size = 24, className, ring, fill }: { src?: string | null; name: string; size?: number; className?: string; ring?: string; fill?: string }) {
  return <Face name={name} src={src} size={size} className={className} ring={ring} fill={fill} title={name} />;
}
