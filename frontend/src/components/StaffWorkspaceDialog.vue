<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type StaffPlan, type StaffWorkspaceDetail } from "../api";
import { t } from "../i18n";
import { vDialog } from "../lib/dialog";
import { PLATFORMS } from "../lib/platforms";
import { me } from "../lib/session";
import { daysFrom, fmtDate, LIMIT_KEYS, money, statusOf } from "../lib/staff";
import { toast } from "../lib/toast";

const props = defineProps<{ id: string; plans: StaffPlan[] }>();
const emit = defineEmits<{ close: []; changed: [] }>();

const d = ref<StaffWorkspaceDetail | null>(null);
const busy = ref(false);
const plan = ref("");
const months = ref(1);
const days = ref(7);
const w = computed(() => d.value?.workspace ?? null);
const studio = computed(() => w.value?.source === "studio");
/** Staff can't suspend a workspace they're in (they'd lock themselves out). */
const mine = computed(() => !!d.value?.members.some((m) => m.user === me.value?.id));
const canExtend = computed(() => ["trial", "expired", "free"].includes(w.value?.status ?? ""));
const ROLE: Record<string, string> = { owner: "Owner", admin: "Admin", editor: "Editor", viewer: "Viewer" };
const platformLabel = (p: string) => (PLATFORMS as Record<string, { label: string }>)[p]?.label ?? p;
const fmtLimit = (n: number | null | undefined) => (n === null || n === undefined ? t("Unlimited") : String(n));

async function load() {
  try {
    d.value = await api.staff.workspace(props.id);
    const open = d.value.requests.find((r) => !r.handled_at);
    plan.value = open?.plan ?? d.value.workspace.plan ?? props.plans[0]?.code ?? "";
  } catch (e) {
    toast((e as Error).message, "bad");
    emit("close");
  }
}

async function act(fn: () => Promise<unknown>, ok: string, ask?: string) {
  if (ask && !confirm(ask)) return;
  busy.value = true;
  try {
    await fn();
    toast(ok, "good");
    emit("changed");
    await load();
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

const chosen = computed(() => props.plans.find((p) => p.code === plan.value));
const chosenFree = computed(() => !!chosen.value && Number(chosen.value.price_monthly) === 0);
const activate = () => act(() => api.staff.setPlan(props.id, plan.value, { months: months.value }),
  t("Plan switched on."),
  chosenFree.value
    ? t("Move {name} to {plan}?", { plan: chosen.value?.name ?? plan.value, name: w.value?.name ?? "" })
    : t("Switch on {plan} for {n} months for {name}?", { plan: chosen.value?.name ?? plan.value, n: months.value, name: w.value?.name ?? "" }));
const extend = () => act(() => api.staff.extendTrial(props.id, days.value), t("Trial extended."));
const cancel = () => act(() => api.staff.cancel(props.id), t("Plan cancelled."),
  t("Cancel the plan for {name}? The workspace becomes read-only right away.", { name: w.value?.name ?? "" }));
const suspend = () => act(() => api.staff.suspend(props.id), t("Workspace suspended."),
  t("Suspend {name}? Nobody can sign in to it and nothing is published until you resume it.", { name: w.value?.name ?? "" }));
async function resume() {
  busy.value = true;
  try {
    const r = await api.staff.resume(props.id);
    toast(r.missed ? t("Resumed. {n} posts whose time passed were marked as missed.", { n: r.missed }) : t("Resumed."), "good", 7000);
    emit("changed");
    await load();
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    busy.value = false;
  }
}
onMounted(load);
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <section v-dialog="() => emit('close')" class="card dlg" role="dialog" aria-modal="true" :aria-label="w?.name ?? id" tabindex="-1">
      <p v-if="!d || !w" class="muted">{{ $t("Loading…") }}</p>
      <template v-else>
        <header class="head">
          <div>
            <h2><bdi>{{ w.name || w.id }}</bdi></h2>
            <p class="muted small"><bdi>{{ w.id }}</bdi> · {{ $t("Created {date}", { date: fmtDate(w.created_at) }) }}</p>
          </div>
          <span class="chip" :class="statusOf(w).key">{{ statusOf(w).label }}</span>
          <button class="btn ghost sm close" :aria-label="$t('Close')" @click="emit('close')">✕</button>
        </header>

        <div class="facts">
          <div><span class="muted small">{{ $t("Plan") }}</span><b>{{ w.plan_name ?? "—" }}</b></div>
          <div v-if="w.status === 'trial'"><span class="muted small">{{ $t("Trial ends") }}</span>
            <b>{{ fmtDate(w.trial_ends_at) }}</b></div>
          <div v-if="w.paid_until"><span class="muted small">{{ $t("Paid until") }}</span><b>{{ fmtDate(w.paid_until) }}</b></div>
          <div><span class="muted small">{{ $t("Published (30 days)") }}</span><b>{{ d.published_30d }}</b></div>
          <div><span class="muted small">{{ $t("Failed (30 days)") }}</span><b :class="{ bad: d.failed_30d }">{{ d.failed_30d }}</b></div>
        </div>

        <h3>{{ $t("Usage") }}</h3>
        <div class="facts">
          <div v-for="[k, label] in LIMIT_KEYS" :key="k"><span class="muted small">{{ $t(label) }}</span>
            <b>{{ d.usage[k]?.used ?? 0 }} <span class="muted">/ {{ fmtLimit(d.usage[k]?.limit) }}</span></b></div>
        </div>
        <p v-if="Object.keys(d.accounts_by_platform).length" class="small muted">
          <span v-for="(n, p) in d.accounts_by_platform" :key="p" class="pl">{{ platformLabel(String(p)) }}: {{ n }}</span></p>

        <template v-if="studio">
          <h3>{{ $t("Change the plan") }}</h3>
          <div v-if="d.requests.some((r) => !r.handled_at)" class="note">
            <template v-for="r in d.requests.filter((x) => !x.handled_at)" :key="r.id">
              {{ $t("{by} asked for {plan} on {date}.", { by: r.by || r.contact, plan: r.plan_name, date: fmtDate(r.created_at) }) }}
              <span v-if="r.note" class="muted">“<bdi>{{ r.note }}</bdi>”</span>
            </template>
          </div>
          <div class="row wrap">
            <label class="field"><span>{{ $t("Plan") }}</span>
              <select v-model="plan" class="input">
                <option v-for="p in plans" :key="p.code" :value="p.code">{{ p.name }} · {{ money(p.price_monthly, p.currency) }}</option>
              </select></label>
            <label v-if="!chosenFree" class="field"><span>{{ $t("Months paid") }}</span>
              <select v-model.number="months" class="input">
                <option v-for="m in [1, 2, 3, 6, 12]" :key="m" :value="m">{{ m }}</option>
              </select></label>
            <button class="btn primary" :disabled="busy || !plan" @click="activate">
              {{ chosenFree ? $t("Move to this plan") : $t("Payment received: switch on") }}</button>
          </div>
          <p v-if="chosen && !chosenFree" class="hint">{{ $t("Total: {amount}. If they're already on this plan, the months are added after the current paid-until date.",
            { amount: money(Number(chosen.price_monthly) * months, chosen.currency) }) }}</p>
          <div class="row wrap">
            <template v-if="canExtend">
              <label class="field"><span>{{ $t("Extend the trial by (days)") }}</span>
                <input v-model.number="days" class="input days" type="number" min="1" max="90" /></label>
              <button class="btn" :disabled="busy || !(days >= 1 && days <= 90)" @click="extend">{{ $t("Extend trial") }}</button>
            </template>
            <button v-if="w.status !== 'canceled'" class="btn danger" :disabled="busy" @click="cancel">{{ $t("Cancel plan") }}</button>
          </div>
          <p v-if="daysFrom(w.trial_ends_at) !== null && w.status === 'trial'" class="hint">
            {{ $t("{n} days left in the trial.", { n: Math.max(0, daysFrom(w.trial_ends_at)!) }) }}</p>
        </template>
        <p v-else class="hint">{{ $t("This workspace's plan and billing are handled in Orqelo.") }}</p>

        <h3>{{ $t("People") }}</h3>
        <table class="tbl">
          <tbody>
            <tr v-for="m in d.members" :key="m.user">
              <td><bdi>{{ m.name }}</bdi></td><td class="muted"><bdi>{{ m.contact }}</bdi></td>
              <td>{{ $t(ROLE[m.role] ?? m.role) }}</td>
              <td><span v-if="!m.active" class="chip suspended">{{ $t("Blocked") }}</span></td>
            </tr>
            <tr v-if="!d.members.length"><td class="muted">{{ $t("No one signs in here directly (Orqelo users).") }}</td></tr>
          </tbody>
        </table>

        <h3>{{ $t("Access") }}</h3>
        <div class="row wrap">
          <button v-if="w.active && !mine" class="btn danger" :disabled="busy" @click="suspend">{{ $t("Suspend workspace") }}</button>
          <button v-else class="btn primary" :disabled="busy" @click="resume">{{ $t("Resume workspace") }}</button>
          <span v-if="mine && w.active" class="hint">{{ $t("You're a member of this workspace, so you can't suspend it.") }}</span>
          <span v-else class="hint">{{ $t("Suspending is for abuse or disputes. To stop a plan, cancel it instead: they keep read access and can export.") }}</span>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(720px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 20px; display: flex; flex-direction: column; gap: 12px; }
.head { display: flex; align-items: flex-start; gap: 10px; }
.head > div { flex: 1; min-width: 0; }
.head h2 { margin: 0; font-size: 18px; overflow-wrap: anywhere; }
h3 { margin: 6px 0 0; font-size: 14px; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; }
.facts > div { display: flex; flex-direction: column; gap: 2px; }
.bad { color: var(--bad); }
.small { font-size: 12px; }
.pl { margin-inline-end: 12px; }
.row { display: flex; align-items: flex-end; gap: 10px; }
.wrap { flex-wrap: wrap; }
.days { width: 110px; }
.note { background: var(--warn-soft); border-radius: 8px; padding: 10px 12px; font-size: 14px; }
.tbl { width: 100%; border-collapse: collapse; font-size: 14px; }
.tbl td { padding: 6px 4px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
.chip { font-size: 12px; font-weight: 600; padding: 3px 8px; border-radius: 999px; background: #eceef1; white-space: nowrap; }
.chip.trial { background: var(--info-soft, #e0f2fe); color: var(--info, #0369a1); }
.chip.active { background: var(--good-soft); color: var(--good); }
.chip.past_due { background: var(--warn-soft); color: var(--warn); }
.chip.expired, .chip.canceled, .chip.suspended { background: var(--bad-soft); color: var(--bad); }
</style>
