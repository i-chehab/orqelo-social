// Tiny i18n: English text is the key; Arabic maps it. Missing keys fall back to
// English. Replaceable later by the host app's i18n (configure the locale with
// setLocale(), e.g. from Orqelo's user settings).
import { ref, watchEffect } from "vue";
import ar from "./ar";

export type Locale = "en" | "ar";
const KEY = "orqelo_social_locale";
const dictionaries: Record<Locale, Record<string, string>> = { en: {}, ar };

function initial(): Locale {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "ar" || saved === "en") return saved;
  } catch {
    /* storage unavailable */
  }
  return navigator.language?.startsWith("ar") ? "ar" : "en";
}

export const locale = ref<Locale>(initial());

export function setLocale(l: Locale) {
  locale.value = l;
  try {
    localStorage.setItem(KEY, l);
  } catch {
    /* keep it for this page only */
  }
}

/** Translate and fill {placeholders}. */
export function t(text: string, params: Record<string, string | number> = {}): string {
  const out = dictionaries[locale.value][text] ?? text;
  return out.replace(/\{(\w+)\}/g, (_, k) => (k in params ? String(params[k]) : `{${k}}`));
}

/** Pick a singular/plural English key, then translate. */
export function tn(n: number, one: string, many: string, params: Record<string, string | number> = {}) {
  return t(n === 1 ? one : many, { n, ...params });
}

/** BCP 47 tag for Intl: Arabic with Latin digits, as most MENA business apps use. */
export function intlLocale(): string | undefined {
  return locale.value === "ar" ? "ar-u-nu-latn" : undefined;
}

export function isRtl(): boolean {
  return locale.value === "ar";
}

watchEffect(() => {
  if (typeof document === "undefined") return;
  document.documentElement.lang = locale.value;
  document.documentElement.dir = isRtl() ? "rtl" : "ltr";
});
