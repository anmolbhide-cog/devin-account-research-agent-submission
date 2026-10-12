"use client";

import { Face, initialsOf } from "@/components/person-face";

export { initialsOf };

const SIZES = { xs: 20, sm: 24, md: 32, lg: 40 } as const;

/** Kept for the warm-route cards' call sites; renders the shared Face (local /faces file, then photo URL, then initials). */
export function PersonAvatar({ name, src, srcs, size = "md", className, title }: { name: string | null | undefined; src?: string | null; srcs?: (string | null | undefined)[]; size?: keyof typeof SIZES; className?: string; title?: string }) {
  return <Face name={name} src={src} srcs={srcs} size={SIZES[size]} className={className} title={title ?? name ?? ""} />;
}
