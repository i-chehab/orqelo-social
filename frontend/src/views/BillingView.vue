<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { BillingPlan } from "../api";
import { api } from "../api";
import { locale, t } from "../i18n";
import { billing, daysLeft, loadBilling } from "../lib/billing";
import { fmtDateTime } from "../lib/dates";
import { canManage } from "../lib/session";
import { toast } from "../lib/toast";

const note = ref("");
const busy = ref<string | null>(null);
const KEYS: [string, string][] = [
  ["accounts", "Connected accounts"], ["posts_per_month", "Posts a month"],
  ["ai_captions_per_month", "AI captions a month"], ["seats", "People"],
];
const STATUS: Record<string, string> = {
  trial: "Free trial", free: "Free plan", active: "Active", past_due: "Payment due", expired: "Ended", canceled: "Cancelled",
};
const planName = (p: BillingPlan) => (locale.value === "ar" && p.name_ar ? p.name_ar : p.name);
const price = (p: BillingPlan) =>
  new Intl.NumberFormat("en", { style: "currency", currency: p.currency, maximumFractionDigits: 0 })
    .format(Number(p.price_monthly));
const left = computed(() => daysLeft(billing.value?.trial_ends_at ?? null));
const contactHref = computed(() => {
  const c = billing.value?.contact ?? "";
  return /^https?:\/\//.test(c) ? c : c.includes("@") ? `mailto:${c}` : "";
});

async function ask(p: BillingPlan) {
  busy.value = p.code;
  try {
    await api.billing.request(p.code, note.value);
    toast(t("Request sent. We'll contact you to arrange payment and switch the plan on."), "good", 8000);
    await loadBilling();
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    busy.value = null;
  }
}
const notePlaceholder = computed(() => t("e.g. paying by bank transfer"));
const fmtLimit = (n: number | undefined) => (n === undefined ? t("Unlimited") : new Intl.NumberFormat(locale.value).format(n));
onMounted(loadBilling);
</script>

<template>
  <main class="page">
    <div class="page-head"><div><h1>{{ $t("Plan") }}</h1><p>{{ $t("Your plan, what's used, and how to change it.") }}</p></div></div>
    <p v-if="!billing" class="muted">{{ $t("Loading…") }}</p>
    <template v-else>
      <section class="card block stack">
        <div class="row">
          <h2>{{ billing.plan ? planName(billing.plan) : $t("No plan") }}</h2>
          <span class="status" :class="billing.status">{{ $t(STATUS[billing.status] ?? billing.status) }}</span>
        </div>
        <p v-if="billing.status === 'trial' && left !== null" class="muted">
          {{ $t("{n} days left in your free trial (until {date}).", { n: left, date: fmtDateTime(billing.trial_ends_at!) }) }}</p>
        <p v-else-if="billing.status === 'active' && billing.paid_until" class="muted">{{ $t("Paid until {date}.", { date: fmtDateTime(billing.paid_until) }) }}</p>
        <p v-else-if="billing.status === 'free'" class="muted">{{ $t("You're on the free plan. Choose a plan for more accounts, posts and people, and AI captions.") }}</p>
        <p v-else-if="billing.status === 'past_due'" class="warn-text">{{ $t("Your payment is due. Posting stops in a few days if it isn't renewed.") }}</p>
        <p v-else-if="billing.status === 'expired'" class="error-text">{{ $t("Your plan has ended. Nothing is posted until you choose one; your posts and settings are kept.") }}</p>
        <div class="usage">
          <div v-for="[k, label] in KEYS" :key="k" class="u">
            <span class="muted small">{{ $t(label) }}</span>
            <b>{{ billing.usage[k]?.used ?? 0 }} <span class="muted">/ {{ fmtLimit(billing.usage[k]?.limit ?? undefined) }}</span></b>
            <span v-if="billing.usage[k]?.limit" class="bar"><span :style="{ width: Math.min(100, (billing.usage[k].used / Math.max(billing.usage[k].limit!, 1)) * 100) + '%' }" /></span>
          </div>
        </div>
      </section>

      <div class="plans">
        <section v-for="p in billing.plans" :key="p.code" class="card plan" :class="{ current: billing.plan?.code === p.code }">
          <h3>{{ planName(p) }}</h3>
          <p class="price"><bdi>{{ price(p) }}</bdi> <span v-if="!p.free" class="muted small">{{ $t("/ month") }}</span></p>
          <ul>
            <li v-for="[k, label] in KEYS" :key="k"><b>{{ fmtLimit(p.limits[k as keyof typeof p.limits]) }}</b>
              {{ k === "seats" && p.limits.seats === 1 ? $t("person") : $t(label).toLowerCase() }}</li>
          </ul>
          <span v-if="billing.plan?.code === p.code && (billing.status === 'active' || billing.status === 'free')" class="muted small">{{ $t("Your plan") }}</span>
          <span v-else-if="p.free" class="muted small">{{ $t("When the trial ends, you move here unless you choose a plan.") }}</span>
          <span v-else-if="billing.pending_request === p.code" class="muted small">{{ $t("Requested. We'll be in touch.") }}</span>
          <button v-else-if="canManage" class="btn" :class="{ primary: p.code === 'pro' }" :disabled="busy !== null" @click="ask(p)">
            {{ busy === p.code ? $t("Sending…") : $t("Choose {plan}", { plan: planName(p) }) }}</button>
        </section>
      </div>
      <section v-if="canManage" class="card block stack">
        <label class="field"><span>{{ $t("Anything we should know? (optional)") }}</span>
          <input v-model="note" class="input" maxlength="500" dir="auto" :placeholder="notePlaceholder" /></label>
        <p class="hint">{{ $t("Online payment is coming. For now, choosing a plan sends us a request and we confirm the payment with you.") }}
          <a v-if="contactHref" :href="contactHref" target="_blank" rel="noopener">{{ $t("Contact us") }}</a></p>
      </section>
      <p v-else class="hint">{{ $t("Only the owner or an admin can change the plan.") }}</p>
    </template>
  </main>
</template>

<style scoped>
.block { padding: 18px; margin-bottom: 16px; }
.row { display: flex; align-items: center; gap: 10px; }
.row h2 { margin: 0; font-size: 18px; }
.status { font-size: 12px; font-weight: 600; padding: 3px 8px; border-radius: 999px; background: #eceef1; }
.status.trial { background: var(--info-soft, #e0f2fe); color: var(--info, #0369a1); }
.status.active { background: var(--good-soft); color: var(--good); }
.status.past_due { background: var(--warn-soft); color: var(--warn); }
.status.expired, .status.canceled { background: var(--bad-soft); color: var(--bad); }
.warn-text { color: var(--warn); }
.usage { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 14px; }
.u { display: flex; flex-direction: column; gap: 4px; }
.bar { height: 6px; border-radius: 3px; background: #eceef1; overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--primary); }
.plans { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 16px; }
.plan { padding: 18px; display: flex; flex-direction: column; gap: 10px; }
.plan.current { outline: 2px solid var(--primary); }
.plan h3 { margin: 0; font-size: 16px; }
.price { margin: 0; font-size: 24px; font-weight: 700; }
.plan ul { margin: 0; padding-inline-start: 18px; font-size: 14px; display: flex; flex-direction: column; gap: 4px; flex: 1; }
.small { font-size: 12px; }
</style>
