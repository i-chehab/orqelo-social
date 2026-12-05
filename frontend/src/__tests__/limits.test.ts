import { beforeEach, describe, expect, it } from "vitest";
import type { LimitWarning } from "../api";
import { dismiss, dismissed, limitMessage, warningId } from "../lib/limits";

const w: LimitWarning = { key: "posts_per_month", used: 246, limit: 300, level: "near", period: "2026-12" };

describe("limit warnings", () => {
  beforeEach(() => localStorage.clear());
  it("says how much is used", () => {
    expect(limitMessage(w)).toBe("246 of 300 posts this month are used (82%).");
    expect(limitMessage({ ...w, level: "full", used: 300 })).toMatch(/^This month's 300 posts are used up/);
  });
  it("dismissal is per level and month", () => {
    dismiss(w);
    expect(dismissed().has(warningId(w))).toBe(true);
    expect(dismissed().has(warningId({ ...w, level: "full" }))).toBe(false);
    expect(dismissed().has(warningId({ ...w, period: "2027-01" }))).toBe(false);
  });
});
