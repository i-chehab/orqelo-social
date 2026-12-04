import { intlLocale } from "../i18n";

export const fmtNum = (n: number | undefined | null) =>
  n === undefined || n === null
    ? "—"
    : new Intl.NumberFormat(intlLocale(), { notation: "compact", maximumFractionDigits: 1 }).format(n);
