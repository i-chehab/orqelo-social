/** Quote a CSV field when needed (RFC 4180). */
export function csvField(v: string): string {
  return /[",\n\r]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export function csvTemplate(exampleAccount: string, exampleMedia: string, when: string): string {
  const rows = [
    ["scheduled_at", "accounts", "caption", "format", "media"],
    [when, exampleAccount, "First post from the CSV", "feed", exampleMedia],
  ];
  return rows.map((r) => r.map(csvField).join(",")).join("\r\n") + "\r\n";
}
