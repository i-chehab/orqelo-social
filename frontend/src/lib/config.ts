import { computed, ref } from "vue";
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

/** This user's scheduled posts wait for an approver. */
export const needsApproval = computed(() => !!serverConfig.value?.require_approval && !serverConfig.value.can_approve);
/** This user can approve, and the workspace uses approval (or has posts waiting). */
export const isApprover = computed(() => !!serverConfig.value?.approvals_supported && !!serverConfig.value.can_approve);
