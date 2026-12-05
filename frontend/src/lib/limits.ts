import type { LimitWarning } from "../api";
import { t } from "../i18n";
import { mode } from "./session";

const STORE = "orqelo_social_limit_dismissed";

/** One sentence about a limit at 80% or more, already translated. */
export function limitMessage(w: LimitWarning): string {
  const v = { used: w.used, limit: w.limit, pct: Math.floor((w.used / Math.max(w.limit, 1)) * 100) };
  const studio = mode.value === "studio";  // signed in here: plans are on the Plan page, not in Orqelo
  if (w.key === "accounts" && w.used > w.limit) {
    return t("{used} accounts are connected but your plan allows {limit}. Disconnect some, or choose a bigger plan, to schedule new posts.", v);
  }
  if (w.level === "full") {
    switch (w.key) {
      case "accounts": return studio
        ? t("All {limit} accounts on your plan are connected. To add another, disconnect one or choose a bigger plan.", v)
        : t("All {limit} accounts on your plan are connected. To add another, disconnect one or upgrade the plan in Orqelo.", v);
      case "posts_per_month": return t("This month's {limit} posts are used up. New posts for this month won't schedule until next month or a plan upgrade.", v);
      case "ai_captions_per_month": return studio
        ? t("This month's {limit} AI captions are used up. They come back next month, or choose a bigger plan.", v)
        : t("This month's {limit} AI captions are used up. They come back next month, or upgrade the plan in Orqelo.", v);
    }
  }
  switch (w.key) {
    case "accounts": return t("{used} of {limit} accounts on your plan are connected ({pct}%).", v);
    case "posts_per_month": return t("{used} of {limit} posts this month are used ({pct}%).", v);
    case "ai_captions_per_month": return t("{used} of {limit} AI captions this month are used ({pct}%).", v);
  }
}

/** A dismissal covers one limit, level and month: a new month or the next level shows again. */
export const warningId = (w: LimitWarning) => `${w.key}:${w.period}:${w.level}`;

export function dismissed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(STORE) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

export function dismiss(w: LimitWarning): void {
  const s = dismissed();
  s.add(warningId(w));
  try {
    localStorage.setItem(STORE, JSON.stringify([...s].slice(-30)));
  } catch { /* private mode: it shows again next time */ }
}
