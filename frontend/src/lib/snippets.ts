/** Put saved text into a caption. Captions go where the cursor is; hashtags
 *  go at the end on their own line, skipping tags the caption already has. */
export function insertSnippet(
  caption: string, kind: "caption" | "hashtags", text: string, cursor: number | null,
): { caption: string; cursor: number } {
  if (kind === "hashtags") {
    const have = new Set((caption.match(/#[^\s#]+/g) ?? []).map((h) => h.toLowerCase()));
    const add = text.split(/\s+/).filter((h) => h && !have.has(h.toLowerCase()));
    if (!add.length) return { caption, cursor: caption.length };
    const sep = !caption ? "" : caption.endsWith("\n") ? "" : "\n";
    const next = caption + sep + add.join(" ");
    return { caption: next, cursor: next.length };
  }
  const at = cursor === null ? caption.length : Math.max(0, Math.min(cursor, caption.length));
  const before = caption.slice(0, at), after = caption.slice(at);
  const lead = before && !/\s$/.test(before) ? " " : "";
  const next = before + lead + text + after;
  return { caption: next, cursor: (before + lead + text).length };
}
