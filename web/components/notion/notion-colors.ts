/**
 * Notion's select / tag palette, ported from notion-kit (MIT, (c) 2023 Julius Marminge,
 * https://github.com/notion-kit) packages/ui/src/colors and design/notion-theme.css.
 * Light values are Notion's tag fills; dark values are Notion's dark-mode tag fills.
 */

export const NOTION_COLOR = {
  default: "#55534E",
  gray: "#A6A299",
  brown: "#9F6B53",
  yellow: "#CB912F",
  orange: "#D9730D",
  green: "#448361",
  blue: "#337EA9",
  purple: "#9065B0",
  pink: "#C14C8A",
  red: "#D44C47",
} as const;

export type NotionColor = keyof typeof NOTION_COLOR;

/** Tailwind classes for a tag fill and its text, light and dark. Literal strings so Tailwind sees them. */
export const NOTION_TAG_CLASS: Record<NotionColor, string> = {
  default: "bg-[#e3e2e080] text-[#32302c] dark:bg-[#ffffff14] dark:text-[#ffffffcf]",
  gray: "bg-[#e3e2e0] text-[#32302c] dark:bg-[#5a5a5a] dark:text-[#ffffffcf]",
  brown: "bg-[#eee0da] text-[#442a1e] dark:bg-[#603b2c] dark:text-[#ffffffcf]",
  orange: "bg-[#fadec9] text-[#49290e] dark:bg-[#854c1d] dark:text-[#ffffffcf]",
  yellow: "bg-[#fdecc8] text-[#402c1b] dark:bg-[#89632a] dark:text-[#ffffffcf]",
  green: "bg-[#dbeddb] text-[#1c3829] dark:bg-[#2b593f] dark:text-[#ffffffcf]",
  blue: "bg-[#d3e5ef] text-[#183347] dark:bg-[#28456c] dark:text-[#ffffffcf]",
  purple: "bg-[#e8deee] text-[#412454] dark:bg-[#492f64] dark:text-[#ffffffcf]",
  pink: "bg-[#f5e0e9] text-[#4c2337] dark:bg-[#69314c] dark:text-[#ffffffcf]",
  red: "bg-[#ffe2dd] text-[#5d1715] dark:bg-[#6e3630] dark:text-[#ffffffcf]",
};
