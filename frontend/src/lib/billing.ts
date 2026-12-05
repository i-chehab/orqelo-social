import { ref } from "vue";
import { api, type Billing } from "../api";

/** The workspace's plan (studio workspaces only), for the banner and the plans page. */
export const billing = ref<Billing | null>(null);

export async function loadBilling(): Promise<void> {
  try {
    billing.value = await api.billing.get();
  } catch {
    billing.value = null;
  }
}

export function daysLeft(iso: string | null, now = new Date()): number | null {
  if (!iso) return null;
  return Math.max(0, Math.ceil((new Date(iso).getTime() - now.getTime()) / 86_400_000));
}
