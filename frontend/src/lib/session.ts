import { computed, ref } from "vue";
import { api, configure, hasToken, setStudioSession, type Me, type Session } from "../api";
import { setLocale } from "../i18n";

/** The signed-in person (Social Studio sign-in), or null. */
export const me = ref<Me | null>(null);
/** "studio": signed in here. "token": a pasted Orqelo/dev token. null: signed out. */
export const mode = ref<"studio" | "token" | null>(null);
export const ready = ref(false);
export const signedIn = computed(() => mode.value !== null);
export const role = computed(() => me.value?.workspaces.find((w) => w.id === me.value?.workspace)?.role ?? null);
export const canWrite = computed(() => mode.value !== "studio" || (role.value !== null && role.value !== "viewer"));
export const canManage = computed(() => mode.value !== "studio" || role.value === "owner" || role.value === "admin");

let renewing: Promise<boolean> | null = null;
const listeners: (() => void)[] = [];
/** Called when the session ends (refresh failed): the app goes to sign-in. */
export function onSignedOut(fn: () => void) {
  listeners.push(fn);
}

export function useSession(s: Session) {
  setStudioSession(s.access, String(s.me.id));
  me.value = s.me;
  mode.value = "studio";
  if (s.me.locale === "ar" || s.me.locale === "en") setLocale(s.me.locale);
}

function clear() {
  setStudioSession(null);
  me.value = null;
  mode.value = hasToken() ? "token" : null;
}

/** Renew the access token with the refresh cookie (one at a time). */
export function renew(): Promise<boolean> {
  renewing ??= api.auth.refresh()
    .then((s) => { useSession(s); return true; })
    .catch(() => { const was = mode.value === "studio"; clear(); if (was) listeners.forEach((f) => f()); return false; })
    .finally(() => { renewing = null; });
  return renewing;
}

configure({ onUnauthorized: () => (mode.value === "studio" ? renew() : Promise.resolve(false)) });

/** On page load: a pasted token wins (dev / Orqelo); otherwise try the cookie. */
export async function start(): Promise<void> {
  if (hasToken()) {
    mode.value = "token";
  } else {
    await api.auth.refresh().then(useSession).catch(() => clear());
  }
  ready.value = true;
}

export async function signOut(): Promise<void> {
  await api.auth.logout().catch(() => {});
  clear();
}

export async function switchWorkspace(id: string): Promise<void> {
  useSession(await api.auth.switchTo(id));
}
