import type { PostActivity } from "../api";
import { t } from "../i18n";
import { fmtDateTime } from "./dates";

/** Who did it: "You", "System", the user's name, or their ID if no name was sent. */
export function actorLabel(a: PostActivity, me: string | null): string {
  if (!a.actor) return t("System");
  if (me && a.actor === me) return t("You");
  return a.actor_name || t("User {id}", { id: a.actor });
}

function changeLabel(c: string): string {
  switch (c) {
    case "caption": return t("caption");
    case "format": return t("format");
    case "media": return t("media");
    case "account_captions": return t("per-account captions");
    case "options": return t("platform options");
    case "alt_text": return t("alt text");
    default: return c;
  }
}

function list(items: string[]): string {
  return items.join(t(", "));
}

/** One or more lines describing the event, already translated. */
export function describe(a: PostActivity): string[] {
  const d = a.detail;
  const when = d.scheduled_at ? fmtDateTime(d.scheduled_at) : "";
  switch (a.action) {
    case "created":
      if (d.source === "csv") return [t("Imported from CSV, scheduled for {when}", { when })];
      return [when ? t("Created and scheduled for {when}", { when }) : t("Created as a draft")];
    case "edited": {
      const lines: string[] = [];
      if (d.changes?.length) lines.push(t("Changed {what}", { what: list(d.changes.map(changeLabel)) }));
      if (d.added?.length) lines.push(t("Added {names}", { names: list(d.added) }));
      if (d.removed?.length) lines.push(t("Removed {names}", { names: list(d.removed) }));
      if (d.schedule === "draft") lines.push(t("Moved to drafts"));
      else if (d.schedule === "scheduled") lines.push(t("Scheduled for {when}", { when }));
      else if (d.schedule === "rescheduled") lines.push(t("Rescheduled to {when}", { when }));
      return lines.length ? lines : [t("Edited")];
    }
    case "publish_now":
      return [t("Asked to publish now")];
    case "retried":
      return [t("Sent again to {accounts}", { accounts: list(d.accounts ?? []) })];
    case "cancelled":
      return [t("Cancelled")];
    case "published":
      return [t("Published on {account}", { account: a.account_name })];
    case "in_inbox":
      return [t("Sent to the TikTok inbox of {account}", { account: a.account_name })];
    case "failed":
      return [t("Failed on {account}", { account: a.account_name })];
    case "submitted":
      return [when ? t("Sent for approval, for {when}", { when }) : t("Sent for approval")];
    case "approved": {
      const lines = [d.late ? t("Approved; its time had passed, so it goes out now") : t("Approved")];
      if (d.note) lines.push(t("Note: {note}", { note: d.note }));
      return lines;
    }
    case "rejected":
      return [t("Sent back: {note}", { note: d.note ?? "" })];
    default:
      return [a.action];
  }
}
