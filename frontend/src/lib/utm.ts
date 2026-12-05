/** Mirror of apps/posts/utm.py, for showing which links will be tagged. */
const URL_RE = /https?:\/\/[^\s<>"'\u00ab\u00bb]+/gi;
const TRAILING = ".,;:!?)]}\u060c\u061b\u061f";

function trim(url: string): string {
  while (url && TRAILING.includes(url[url.length - 1])) {
    if (url.endsWith(")") && (url.match(/\(/g)?.length ?? 0) >= (url.match(/\)/g)?.length ?? 0)) break;
    url = url.slice(0, -1);
  }
  return url;
}

function ours(host: string, domains: string[]): boolean {
  const h = host.toLowerCase();
  return domains.some((d) => h === d || h.endsWith("." + d));
}

/** Links in `text` (plus extra links) that will get tracking tags. */
export function trackedLinks(text: string, domains: string[], extra: string[] = []): string[] {
  if (!domains.length) return [];
  const urls = [...(text.match(URL_RE) ?? []).map(trim), ...extra.filter(Boolean)];
  return urls.filter((u) => {
    try {
      const url = new URL(u);
      return ours(url.hostname, domains) && ![...url.searchParams.keys()].some((k) => k.toLowerCase().startsWith("utm_"));
    } catch {
      return false;
    }
  });
}
