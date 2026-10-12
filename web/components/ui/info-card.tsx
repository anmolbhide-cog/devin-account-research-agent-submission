"use client"

/* Profile card from 21st.dev (user-supplied). Used by the archetypes page: one card per buying role per industry.
   Exports ProfileCard. The original demo wrapper was dropped. */

import { Star, MessageCircle, UserPlus } from "lucide-react"
import { cn } from "@/lib/utils"

export type ProfileCardProps = {
  name: string
  role: string
  status: "online" | "offline" | "away"
  avatar: string
  tags?: string[]
  isVerified?: boolean
  followers?: number
  followersLabel?: string
  onPrimary?: () => void
  onSecondary?: () => void
  primaryTitle?: string
  secondaryTitle?: string
  /** Tooltip for the status dot. */
  statusLabel?: string
  className?: string
}

const STATUS_DOT = { online: "bg-success", away: "bg-[var(--orange)]", offline: "bg-border-strong" } as const;

/**
 * The 21st.dev profile card, retokened to the app (white card, hairline border, purple accent, purple ring on
 * hover) and with labelled actions so a first-time rep knows what each button does. Props are unchanged.
 */
export function ProfileCard({ name, role, status, avatar, tags = [], isVerified, followers, followersLabel = "followers", onPrimary, onSecondary, primaryTitle = "Connect", secondaryTitle = "Message", statusLabel, className }: ProfileCardProps) {
  return (
    <div className={cn("card card-link group relative flex w-full max-w-[20rem] flex-col self-start p-5", className)}>
      <span
        className={cn("absolute right-4 top-4 size-2.5 rounded-full ring-2 ring-card", STATUS_DOT[status])}
        title={statusLabel ?? status}
        aria-label={statusLabel ?? status}
      />
      <div className="relative mx-auto mb-3">
        <div className="size-[72px] overflow-hidden rounded-full border border-line bg-card">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={avatar} alt="" className="h-full w-full object-cover" />
        </div>
        {isVerified ? (
          <span className="absolute -bottom-0.5 -right-0.5 inline-flex size-6 items-center justify-center rounded-full bg-purple ring-2 ring-card" title="Backed by real customers">
            <Star className="size-3 fill-white text-white" />
          </span>
        ) : null}
      </div>
      <div className="text-center">
        <h3 className="text-[15px] font-semibold leading-5 tracking-tight">{name}</h3>
        <p className="mt-0.5 text-[13px] text-muted-foreground">{role}</p>
        {followers !== undefined ? (
          <p className="mt-1.5 text-[12px] text-muted-foreground">
            <span className="num font-semibold text-foreground">{followers.toLocaleString()}</span> {followersLabel}
          </p>
        ) : null}
      </div>
      {tags.length > 0 ? (
        <div className="mt-3 flex flex-wrap justify-center gap-1.5">
          {tags.map((tag, i) => (
            <span key={i} className={cn("inline-flex h-5 items-center rounded-[3px] px-1.5 text-[12px]", i === 0 ? "bg-tag-blue text-tag-blue-foreground" : "bg-tag-gray text-tag-gray-foreground")}>
              {tag}
            </span>
          ))}
        </div>
      ) : null}
      <div className="mt-auto flex gap-2 pt-4">
        <button type="button" title={primaryTitle} onClick={onPrimary} className="inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-md bg-purple-tint px-2 text-[12.5px] font-medium text-purple-ink hover:bg-notion-selected">
          <UserPlus className="size-3.5 shrink-0" />
          {primaryTitle}
        </button>
        <button type="button" title={secondaryTitle} onClick={onSecondary} className="inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-md border border-line px-2 text-[12.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
          <MessageCircle className="size-3.5 shrink-0" />
          {secondaryTitle}
        </button>
      </div>
    </div>
  )
}
