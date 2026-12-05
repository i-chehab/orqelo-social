import { describe, expect, it } from "vitest";
import type { AuditEntry } from "../api";
import { describeEntry } from "../lib/audit";

const base: AuditEntry = {
  at: "2026-12-01T10:00:00Z", kind: "workspace", action: "account_connected", actor: "u1", actor_name: "Sara",
  post_id: null, caption_preview: "", account_name: "", platform: "", detail: {},
};

describe("describeEntry", () => {
  it("describes workspace events", () => {
    expect(describeEntry({ ...base, detail: { platform: "instagram", account: "acme" } })).toEqual(["Connected acme (Instagram)"]);
    expect(describeEntry({ ...base, action: "settings_changed", detail: { fields: ["utm_domains", "utm_campaign"] } }))
      .toEqual(["Changed settings: link tracking domains, link tracking campaign"]);
    expect(describeEntry({ ...base, action: "settings_changed", detail: { fields: ["require_approval"], require_approval: false } }))
      .toEqual(["Turned approvals off"]);
    expect(describeEntry({ ...base, action: "report_created", detail: { month: "2026-11" } })).toEqual(["Made the report for 2026-11"]);
  });
  it("uses the post timeline wording for post events", () => {
    expect(describeEntry({ ...base, kind: "post", action: "cancelled", post_id: 4 })).toEqual(["Cancelled"]);
  });
});
