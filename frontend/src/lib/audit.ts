import type { AuditEntry, PostActivity } from "../api";
import { intlLocale, t } from "../i18n";
import { describe as describePost } from "./activity";
import { PLATFORMS } from "./platforms";

const ROLE: Record<string, string> = { owner: "Owner", admin: "Admin", editor: "Editor", viewer: "Viewer" };

const SETTING_LABELS: Record<string, string> = {
  require_approval: "approvals",
  utm_domains: "link tracking domains",
  utm_campaign: "link tracking campaign",
  monthly_report_language: "monthly report language",
  timezone: "time zone",
};

function platform(p: string): string {
  return (PLATFORMS as Record<string, { label: string }>)[p]?.label ?? p;
}

/** Lines describing one entry, already translated. */
export function describeEntry(e: AuditEntry): string[] {
  const d = e.detail;
  if (e.kind === "post") return describePost(e as unknown as PostActivity);
  switch (e.action) {
    case "account_connected":
      return [t("Connected {account} ({platform})", { account: d.account ?? "", platform: platform(d.platform ?? "") })];
    case "account_disconnected":
      return [t("Disconnected {account} ({platform})", { account: d.account ?? "", platform: platform(d.platform ?? "") })];
    case "post_deleted":
      return [t("Deleted a post")];
    case "media_deleted":
      return [t("Deleted the file {name}", { name: d.name ?? "" })];
    case "settings_changed": {
      const what = (d.fields ?? []).map((f: string) => t(SETTING_LABELS[f] ?? f)).join(t(", "));
      if ("require_approval" in d) return [d.require_approval ? t("Turned approvals on") : t("Turned approvals off")];
      return [t("Changed settings: {what}", { what })];
    }
    case "member_invited":
      return [t("Invited {email} as {role}", { email: "\u2066" + (d.email ?? "") + "\u2069", role: t(ROLE[d.role] ?? d.role) })];
    case "member_joined":
      return [t("{name} joined as {role}", { name: d.name ?? "", role: t(ROLE[d.role] ?? d.role) })];
    case "member_role_changed":
      return [t("Made {name} {role}", { name: d.name ?? "", role: t(ROLE[d.role] ?? d.role) })];
    case "member_removed":
      return [d.left ? t("{name} left the workspace", { name: d.name ?? "" }) : t("Removed {name}", { name: d.name ?? "" })];
    case "owner_changed":
      return [t("Made {name} the owner", { name: d.name ?? "" })];
    case "export_started":
      return [d.include_media === false ? t("Exported the workspace (without media)") : t("Exported the workspace")];
    case "plan_requested":
      return [t("Asked for the {plan} plan", { plan: d.plan ?? "" })];
    case "plan_changed": {
      const when = (iso?: string) => (iso ? new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium" }).format(new Date(iso)) : "");
      if (d.status === "active") return [t("Plan switched on: {plan}, paid until {date}", { plan: d.plan ?? "", date: when(d.paid_until) })];
      if (d.status === "trial") return [t("Free trial extended until {date}", { date: when(d.trial_ends_at) })];
      if (d.status === "free") return [t("Moved to the free plan")];
      if (d.status === "canceled") return [t("Plan cancelled")];
      return [t("Plan changed")];
    }
    case "report_created":
      return [t("Made the report for {month}", { month: d.month ?? "" })];
    default:
      return [e.action];
  }
}

/** The action filter's choices, grouped for the select. */
export const ACTION_GROUPS: { label: string; actions: [string, string][] }[] = [
  { label: "Posts", actions: [
    ["created", "Created"], ["edited", "Edited"], ["post_deleted", "Deleted"], ["publish_now", "Published now"],
    ["published", "Published"], ["failed", "Failed"], ["cancelled", "Cancelled"],
    ["submitted", "Sent for approval"], ["approved", "Approved"], ["rejected", "Sent back"],
  ] },
  { label: "Workspace", actions: [
    ["account_connected", "Account connected"], ["account_disconnected", "Account disconnected"],
    ["media_deleted", "File deleted"], ["settings_changed", "Settings changed"], ["report_created", "Report made"],
    ["export_started", "Workspace exported"], ["member_invited", "Person invited"], ["member_joined", "Person joined"],
    ["member_role_changed", "Role changed"], ["member_removed", "Person removed"], ["owner_changed", "Owner changed"],
    ["plan_requested", "Plan requested"], ["plan_changed", "Plan changed"],
  ] },
];
