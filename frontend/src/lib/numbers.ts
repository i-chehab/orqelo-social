const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
export const fmtNum = (n: number | undefined | null) => (n === undefined || n === null ? "—" : compact.format(n));
