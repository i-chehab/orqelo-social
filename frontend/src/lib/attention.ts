import { ref } from "vue";
import { api, type Attention } from "../api";

/** Recent failures and accounts to reconnect, for the nav badge and banners. */
export const attention = ref<Attention | null>(null);

export async function refreshAttention(): Promise<void> {
  try {
    attention.value = await api.attention();
  } catch {
    /* keep the last known value */
  }
}

let timer: number | undefined;
const onVisible = () => { if (document.visibilityState === "visible") refreshAttention(); };

/** Poll while the app is open: every minute, and when the tab comes back. */
export function watchAttention(): () => void {
  refreshAttention();
  timer = window.setInterval(refreshAttention, 60_000);
  document.addEventListener("visibilitychange", onVisible);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisible);
  };
}
