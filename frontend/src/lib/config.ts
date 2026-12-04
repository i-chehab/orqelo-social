import { ref } from "vue";
import { api, type ServerConfig } from "../api";
import { setTimeZone } from "./tz";

/** Server switches and the business time zone, loaded once after sign-in. */
export const serverConfig = ref<ServerConfig | null>(null);
/** True when the time zone came from Orqelo rather than the browser. */
export const hasBusinessTimeZone = ref(false);

export async function loadConfig(): Promise<void> {
  try {
    const c = await api.config();
    serverConfig.value = c;
    setTimeZone(c.timezone);
    hasBusinessTimeZone.value = !!c.timezone;
  } catch {
    /* keep defaults: browser time zone, features off */
  }
}
