import type { PlanLimits, StaffWorkspace } from "../api";
import { intlLocale, t } from "../i18n";

/** Shared bits of the staff pages (/staff). */

export const STATUS: Record<string, string> = {
  trial: "Free trial", free: "Free plan", active: "Active", past_due: "Payment due", expired: "Ended", canceled: "Cancelled",
  "": "Managed by Orqelo",
};

export const LIMIT_KEYS: [keyof PlanLimits, string][] = [
  ["accounts", "Connected accounts"], ["posts_per_month", "Posts a month"],
  ["ai_captions_per_month", "AI captions a month"], ["seats", "People"],
];

/** What the status chip says: suspended and ended trials win over the stored status. */
export function statusOf(w: StaffWorkspace): { key: string; label: string } {
  if (!w.active) return { key: "suspended", label: t("Suspended") };
  if (w.source === "orqelo") return { key: "orqelo", label: t("Managed by Orqelo") };
  if (w.blocked && w.status === "trial") return { key: "expired", label: t("Trial ended") };
  if (!w.status) return { key: "none", label: t("No plan") };
  return { key: w.status, label: t(STATUS[w.status] ?? w.status) };
}

/** Prices are always shown with Western digits and the currency code's symbol. */
export function money(amount: string | number, currency: string): string {
  const n = Number(amount);
  const digits = Number.isInteger(n) ? 0 : 2;
  return new Intl.NumberFormat("en", { style: "currency", currency, maximumFractionDigits: digits, minimumFractionDigits: digits })
    .format(n);
}

export const fmtDate = (iso: string | null) =>
  iso ? new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium" }).format(new Date(iso)) : "—";

export function daysFrom(iso: string | null, now = Date.now()): number | null {
  return iso ? Math.ceil((new Date(iso).getTime() - now) / 86_400_000) : null;
}
