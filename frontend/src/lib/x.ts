// X's character count, mirroring apps/publishing/adapters/x.py (twitter-text v3,
// close enough for a counter: the server checks again before posting).
const URL_RE = /\b(?:https?:\/\/|www\.)[^\s<>"]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|co|me|ly|ai|app|dev|info|biz|xyz|news|shop|store|online|site|lb|ae|sa|eg|qa|kw|bh|om|jo|uk|us|de|fr)\b(?:\/[^\s<>"]*)?/gi;
const LIGHT: [number, number][] = [[0, 4351], [8192, 8205], [8208, 8223], [8242, 8247]];
const URL_WEIGHT = 23;

function weigh(s: string): number {
  let n = 0;
  for (const ch of s) {
    const cp = ch.codePointAt(0)!;
    if ((cp >= 0xfe00 && cp <= 0xfe0f) || cp === 0x200d) continue;
    n += LIGHT.some(([lo, hi]) => cp >= lo && cp <= hi) ? 1 : 2;
  }
  return n;
}

/** Links count as 23, most Latin/Arabic characters 1, CJK and emoji 2. */
export function xLength(text: string): number {
  const s = (text ?? "").normalize("NFC");
  let total = 0, pos = 0;
  for (const m of s.matchAll(URL_RE)) {
    total += weigh(s.slice(pos, m.index)) + URL_WEIGHT;
    pos = m.index! + m[0].length;
  }
  return total + weigh(s.slice(pos));
}

export function hasLink(text: string): boolean {
  return new RegExp(URL_RE.source, "i").test(text ?? "");
}
