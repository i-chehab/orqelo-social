import { describe, expect, it } from "vitest";
import type { StaffWorkspace } from "../api";
import { daysFrom, money, statusOf } from "../lib/staff";

const ws = (o: Partial<StaffWorkspace>): StaffWorkspace => ({
  id: "ws_1", name: "Acme", source: "studio", active: true, status: "trial", blocked: false, plan: "pro",
  plan_name: "Pro", trial_ends_at: null, paid_until: null, created_at: "2026-12-01T00:00:00Z", owner: null,
  members: 1, accounts: 0, ...o,
});

describe("staff status chip", () => {
  it("puts suspended, Orqelo, ended trials and no plan first", () => {
    expect(statusOf(ws({ active: false, status: "active" })).key).toBe("suspended");
    expect(statusOf(ws({ source: "orqelo", status: "" })).key).toBe("orqelo");
    expect(statusOf(ws({ status: "trial", blocked: true })).key).toBe("expired");
    expect(statusOf(ws({ status: "" })).key).toBe("none");
    expect(statusOf(ws({ status: "past_due" })).key).toBe("past_due");
  });
});

describe("staff helpers", () => {
  it("formats money with Western digits", () => {
    expect(money("49.00", "USD")).toBe("$49");
    expect(money(19.5, "USD")).toBe("$19.50");
  });
  it("counts days until a date", () => {
    const now = Date.parse("2026-12-05T00:00:00Z");
    expect(daysFrom("2026-12-12T00:00:00Z", now)).toBe(7);
    expect(daysFrom(null, now)).toBeNull();
  });
});
