import { afterEach, describe as group, expect, it } from "vitest";
import { configure, currentUserId, type PostActivity } from "../api";
import { setLocale } from "../i18n";
import { actorLabel, describe } from "../lib/activity";

const ev = (over: Partial<PostActivity>): PostActivity => ({
  id: 1, at: "2026-12-04T10:00:00Z", actor: "u1", actor_name: "", action: "created",
  account_name: "", platform: "", detail: {}, ...over,
});

afterEach(() => setLocale("en"));

group("activity lines", () => {
  it("describes creation as draft, scheduled or CSV import", () => {
    expect(describe(ev({}))).toEqual(["Created as a draft"]);
    expect(describe(ev({ detail: { scheduled_at: "2026-12-05T10:00:00Z" } }))[0]).toMatch(/^Created and scheduled for /);
    expect(describe(ev({ detail: { scheduled_at: "2026-12-05T10:00:00Z", source: "csv" } }))[0]).toMatch(/^Imported from CSV/);
  });

  it("lists each part of an edit on its own line", () => {
    const lines = describe(ev({
      action: "edited",
      detail: { changes: ["caption", "account_captions"], added: ["acme", "Ibrahim"], schedule: "draft" },
    }));
    expect(lines).toEqual(["Changed caption, per-account captions", "Added acme, Ibrahim", "Moved to drafts"]);
  });

  it("lists the accounts sent again", () => {
    expect(describe(ev({ action: "retried", detail: { accounts: ["acme", "Ibrahim"] } })))
      .toEqual(["Sent again to acme, Ibrahim"]);
  });

  it("names the account for publisher events", () => {
    expect(describe(ev({ action: "failed", actor: "", account_name: "acme" }))).toEqual(["Failed on acme"]);
  });

  it("translates to Arabic with the Arabic comma", () => {
    setLocale("ar");
    expect(describe(ev({ action: "edited", detail: { changes: ["caption", "media"] } })))
      .toEqual(["عُدّل: النص، الوسائط"]);
  });

  it("labels the actor", () => {
    expect(actorLabel(ev({ actor: "" }), "u1")).toBe("System");
    expect(actorLabel(ev({ actor: "u1" }), "u1")).toBe("You");
    expect(actorLabel(ev({ actor: "u9" }), "u1")).toBe("User u9");
    expect(actorLabel(ev({ actor: "u9", actor_name: "Rana" }), "u1")).toBe("Rana");
  });
});

group("currentUserId", () => {
  const b64url = (o: object) => btoa(JSON.stringify(o)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

  it("reads sub from the token without verifying it", () => {
    configure({ getToken: () => `h.${b64url({ sub: 42 })}.s` });
    expect(currentUserId()).toBe("42");
  });

  it("returns null for missing or broken tokens", () => {
    configure({ getToken: () => null });
    expect(currentUserId()).toBeNull();
    configure({ getToken: () => "not-a-jwt" });
    expect(currentUserId()).toBeNull();
    configure({ getToken: () => "a.%%%.c" });
    expect(currentUserId()).toBeNull();
  });
});

group("approval activity", () => {
  const base = { id: 1, at: "2026-12-01T10:00:00Z", actor: "9", actor_name: "Boss", account_name: "", platform: "" as const };
  it("describes submit, approve and send back", () => {
    expect(describe({ ...base, action: "submitted", detail: {} })).toEqual(["Sent for approval"]);
    expect(describe({ ...base, action: "approved", detail: { late: true, note: "ok" } }))
      .toEqual(["Approved; its time had passed, so it goes out now", "Note: ok"]);
    expect(describe({ ...base, action: "rejected", detail: { note: "Fix price" } })).toEqual(["Sent back: Fix price"]);
  });
});
