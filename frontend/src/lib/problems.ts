import type { ErrorKind } from "../api";

/** Plain-language explanation and fix for each kind of failure (English keys, translated with $t). */
export const KIND_INFO: Record<ErrorKind, { title: string; why: string; fix: string }> = {
  account: {
    title: "The account needs reconnecting",
    why: "The platform stopped accepting our access, usually because the password changed, access was removed, or it expired.",
    fix: "Reconnect the account on the Accounts page, then retry.",
  },
  content: {
    title: "The platform refused the post",
    why: "Something in the post doesn't meet the platform's rules: file type or size, length, or a setting.",
    fix: "Edit the post to fix what the platform said, then retry.",
  },
  gave_up: {
    title: "The platform kept failing",
    why: "We tried several times and the platform kept answering with an error. This is usually temporary.",
    fix: "Retry. If it keeps failing, wait an hour and try again.",
  },
  uncertain: {
    title: "Publishing stopped half-way",
    why: "It stopped in the middle, so the post may already be live.",
    fix: "Check the account on the platform first. Retry only if the post isn't there, or it will appear twice.",
  },
  internal: {
    title: "Something went wrong on our side",
    why: "This is a bug, not something you did.",
    fix: "Retry. If it fails again, contact support and mention the post.",
  },
};

export const KIND_ORDER: ErrorKind[] = ["account", "content", "uncertain", "gave_up", "internal"];
