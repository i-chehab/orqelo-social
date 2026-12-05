<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type Paged, type StaffOverview, type StaffPlan, type StaffRequest, type StaffUser, type StaffWorkspace } from "../api";
import StaffWorkspaceDialog from "../components/StaffWorkspaceDialog.vue";
import { t } from "../i18n";
import { vDialog } from "../lib/dialog";
import { daysFrom, fmtDate, LIMIT_KEYS, money, statusOf } from "../lib/staff";
import { toast } from "../lib/toast";

type Tab = "overview" | "workspaces" | "requests" | "users" | "plans";
const TABS: [Tab, string][] = [
  ["overview", "Overview"], ["workspaces", "Workspaces"], ["requests", "Plan requests"], ["users", "People"], ["plans", "Plans"],
];
const route = useRoute();
const router = useRouter();
const tab = computed<Tab>(() => (TABS.some(([k]) => k === route.query.tab) ? (route.query.tab as Tab) : "overview"));
const go = (k: Tab) => router.replace({ query: { tab: k } });
const open = ref<string | null>(null);

const overview = ref<StaffOverview | null>(null);
const plans = ref<StaffPlan[]>([]);
const ws = ref<Paged<StaffWorkspace> | null>(null);
const wsQ = ref("");
const wsStatus = ref("");
const requests = ref<StaffRequest[] | null>(null);
const showHandled = ref(false);
const users = ref<Paged<StaffUser> | null>(null);
const userQ = ref("");

const fail = (e: unknown) => toast((e as Error).message, "bad", 7000);
const loadOverview = () => api.staff.overview().then((o) => (overview.value = o)).catch(fail);
const loadPlans = () => api.staff.plans().then((r) => (plans.value = r.results)).catch(fail);
async function loadWs(more = false) {
  try {
    const r = await api.staff.workspaces({ q: wsQ.value.trim(), status: wsStatus.value, offset: more ? ws.value?.next ?? 0 : 0 });
    ws.value = more && ws.value ? { ...r, results: [...ws.value.results, ...r.results] } : r;
  } catch (e) { fail(e); }
}
const loadRequests = () => api.staff.requests(showHandled.value).then((r) => (requests.value = r.results)).catch(fail);
async function loadUsers(more = false) {
  try {
    const r = await api.staff.users({ q: userQ.value.trim(), offset: more ? users.value?.next ?? 0 : 0 });
    users.value = more && users.value ? { ...r, results: [...users.value.results, ...r.results] } : r;
  } catch (e) { fail(e); }
}
function loadTab() {
  if (tab.value === "overview") loadOverview();
  if (tab.value === "workspaces") loadWs();
  if (tab.value === "requests") loadRequests();
  if (tab.value === "users") loadUsers();
}
watch(tab, loadTab);
watch(showHandled, loadRequests);
let timer: ReturnType<typeof setTimeout> | undefined;
watch([wsQ, wsStatus], () => { clearTimeout(timer); timer = setTimeout(() => loadWs(), 300); });
watch(userQ, () => { clearTimeout(timer); timer = setTimeout(() => loadUsers(), 300); });
onMounted(() => { loadTab(); loadPlans(); });
function changed() { loadTab(); loadPlans(); }

const revenue = computed(() => Object.entries(overview.value?.monthly_revenue ?? {}).map(([c, v]) => money(v, c)));
const STATUS_FILTERS: [string, string][] = [
  ["", "All"], ["trial", "Free trial"], ["free", "Free plan"], ["active", "Active"], ["past_due", "Payment due"], ["expired", "Ended"],
  ["canceled", "Cancelled"], ["suspended", "Suspended"],
];

async function dismiss(r: StaffRequest) {
  if (!confirm(t("Close this request without changing the plan?"))) return;
  try { await api.staff.dismiss(r.id); await loadRequests(); } catch (e) { fail(e); }
}
async function setActive(u: StaffUser, active: boolean) {
  const who = u.email || u.phone || u.name;
  if (!active && !confirm(t("Block {who}? They're signed out everywhere and can't sign in until you unblock them.", { who }))) return;
  try {
    const r = await api.staff.setUserActive(u.id, active);
    if (users.value) users.value.results = users.value.results.map((x) => (x.id === u.id ? r.user : x));
    toast(active ? t("Unblocked.") : t("Blocked."), "good");
  } catch (e) { fail(e); }
}

/** "email (not confirmed) · phone · Google", with each part kept left-to-right. */
function contactLine(u: StaffUser): string {
  const parts: string[] = [];
  if (u.email) parts.push("\u2066" + u.email + "\u2069" + (u.email_verified ? "" : ` (${t("not confirmed")})`));
  if (u.phone) parts.push("\u2066" + u.phone + "\u2069");
  if (u.google) parts.push("Google");
  return parts.join(" · ");
}

// ---- plans editor
const editing = ref<Partial<StaffPlan> & { limitsText?: Record<string, string> } | null>(null);
function edit(p?: StaffPlan) {
  const base: Omit<StaffPlan, "id" | "workspaces"> & { id?: number } =
    p ?? { code: "", name: "", name_ar: "", price_monthly: "0", currency: "USD", limits: {}, is_public: true, sort: 0 };
  editing.value = { ...base, limitsText: Object.fromEntries(LIMIT_KEYS.map(([k]) => [k, base.limits[k]?.toString() ?? ""])) };
}
async function savePlan() {
  const e = editing.value;
  if (!e) return;
  const limits: Record<string, number> = {};
  for (const [k] of LIMIT_KEYS) {
    const v = (e.limitsText?.[k] ?? "").trim();
    if (v !== "") limits[k] = Math.max(0, Math.floor(Number(v)));
  }
  const body: Partial<StaffPlan> = {
    name: e.name, name_ar: e.name_ar, price_monthly: String(e.price_monthly), currency: e.currency,
    limits: limits as StaffPlan["limits"], is_public: e.is_public, sort: Number(e.sort) || 0,
  };
  try {
    if (e.id) await api.staff.updatePlan(e.id, body);
    else await api.staff.createPlan({ ...body, code: e.code });
    toast(t("Plan saved."), "good");
    editing.value = null;
    await loadPlans();
  } catch (err) { fail(err); }
}
</script>

<template>
  <main class="page">
    <div class="page-head"><div><h1>{{ $t("Admin panel") }}</h1>
      <p>{{ $t("Every workspace, plan requests, people and plans. Only you and other staff see this.") }}</p></div></div>

    <nav class="tabs" role="tablist">
      <button v-for="[k, label] in TABS" :key="k" role="tab" class="tab" :class="{ on: tab === k }" :aria-selected="tab === k" @click="go(k)">
        {{ $t(label) }}<span v-if="k === 'requests' && overview?.open_requests" class="count">{{ overview.open_requests }}</span>
      </button>
    </nav>

    <!-- Overview -->
    <template v-if="tab === 'overview'">
      <p v-if="!overview" class="muted">{{ $t("Loading…") }}</p>
      <template v-else>
        <div class="tiles">
          <div class="card tile"><span class="muted small">{{ $t("Paying") }}</span><b>{{ overview.workspaces.active }}</b>
            <span v-if="overview.workspaces.past_due" class="small warn">{{ $t("{n} payment due", { n: overview.workspaces.past_due }) }}</span></div>
          <div class="card tile"><span class="muted small">{{ $t("On a free trial") }}</span><b>{{ overview.workspaces.trial }}</b></div>
          <div class="card tile"><span class="muted small">{{ $t("On the free plan") }}</span><b>{{ overview.workspaces.free }}</b></div>
          <div class="card tile"><span class="muted small">{{ $t("Monthly revenue (active plans)") }}</span>
            <b><bdi>{{ revenue.join(" + ") || money(0, "USD") }}</bdi></b></div>
          <div class="card tile"><span class="muted small">{{ $t("New workspaces") }}</span><b>{{ overview.signups["7d"] }}</b>
            <span class="small muted">{{ $t("this week · {n} in 30 days", { n: overview.signups["30d"] }) }}</span></div>
          <button class="card tile link" @click="go('requests')"><span class="muted small">{{ $t("Open plan requests") }}</span>
            <b :class="{ warn: overview.open_requests }">{{ overview.open_requests }}</b></button>
          <div class="card tile"><span class="muted small">{{ $t("Ended or cancelled") }}</span>
            <b>{{ overview.workspaces.expired + overview.workspaces.canceled }}</b></div>
          <div class="card tile"><span class="muted small">{{ $t("People") }}</span><b>{{ overview.users }}</b>
            <span v-if="overview.workspaces.orqelo" class="small muted">{{ $t("+ {n} Orqelo workspaces", { n: overview.workspaces.orqelo }) }}</span></div>
          <div class="card tile"><span class="muted small">{{ $t("Posts published (30 days)") }}</span><b>{{ overview.published_30d }}</b>
            <span v-if="overview.failed_30d" class="small bad">{{ $t("{n} failed", { n: overview.failed_30d }) }}</span></div>
        </div>
        <p class="hint">{{ $t("Revenue is the price of every active plan for one month, not money received. Payments are confirmed by hand.") }}</p>

        <div class="cols">
          <section class="card block">
            <h2>{{ $t("Trials ending this week") }}</h2>
            <p v-if="!overview.trials_ending.length" class="muted small">{{ $t("None.") }}</p>
            <button v-for="w in overview.trials_ending" :key="w.id" class="line" @click="open = w.id">
              <span class="name"><bdi>{{ w.name || w.id }}</bdi></span><span class="muted small"><bdi>{{ w.owner }}</bdi></span>
              <span class="small">{{ $t("in {n} days", { n: Math.max(0, daysFrom(w.trial_ends_at) ?? 0) }) }}</span>
            </button>
          </section>
          <section class="card block">
            <h2>{{ $t("Renewals due this week") }}</h2>
            <p v-if="!overview.renewals_due.length" class="muted small">{{ $t("None.") }}</p>
            <button v-for="w in overview.renewals_due" :key="w.id" class="line" @click="open = w.id">
              <span class="name"><bdi>{{ w.name || w.id }}</bdi></span><span class="muted small">{{ w.plan_name }}</span>
              <span class="small" :class="{ bad: (daysFrom(w.paid_until) ?? 0) < 0 }">{{ fmtDate(w.paid_until) }}</span>
            </button>
          </section>
        </div>
      </template>
    </template>

    <!-- Workspaces -->
    <template v-if="tab === 'workspaces'">
      <div class="filters">
        <input v-model="wsQ" class="input" type="search" dir="auto" :placeholder="$t('Search by name, id, email or phone')" :aria-label="$t('Search')" />
        <select v-model="wsStatus" class="input" :aria-label="$t('Status')">
          <option v-for="[k, label] in STATUS_FILTERS" :key="k" :value="k">{{ $t(label) }}</option>
        </select>
      </div>
      <p v-if="!ws" class="muted">{{ $t("Loading…") }}</p>
      <section v-else class="card list">
        <div class="thead"><span>{{ $t("Workspace") }}</span><span>{{ $t("Status") }}</span><span>{{ $t("Plan") }}</span>
          <span>{{ $t("Until") }}</span><span>{{ $t("People") }}</span><span>{{ $t("Accounts") }}</span></div>
        <button v-for="w in ws.results" :key="w.id" class="trow" @click="open = w.id">
          <span class="ws"><span class="name"><bdi>{{ w.name || w.id }}</bdi></span><span class="muted small"><bdi>{{ w.owner ?? w.id }}</bdi></span></span>
          <span><span class="chip" :class="statusOf(w).key">{{ statusOf(w).label }}</span></span>
          <span>{{ w.plan_name ?? "—" }}</span>
          <span class="small">{{ fmtDate(w.status === "trial" ? w.trial_ends_at : w.paid_until) }}</span>
          <span><span class="lbl muted small">{{ $t("People") }}: </span>{{ w.members }}</span>
          <span><span class="lbl muted small">{{ $t("Accounts") }}: </span>{{ w.accounts }}</span>
        </button>
        <p v-if="!ws.results.length" class="muted pad">{{ $t("No workspaces match.") }}</p>
      </section>
      <p v-if="ws" class="hint">{{ $t("{shown} of {total}", { shown: ws.results.length, total: ws.count }) }}
        <button v-if="ws.next !== null" class="btn sm" @click="loadWs(true)">{{ $t("Show more") }}</button></p>
    </template>

    <!-- Plan requests -->
    <template v-if="tab === 'requests'">
      <label class="check"><input v-model="showHandled" type="checkbox" /> {{ $t("Show handled requests too") }}</label>
      <p v-if="!requests" class="muted">{{ $t("Loading…") }}</p>
      <p v-else-if="!requests.length" class="muted">{{ $t("No open requests.") }}</p>
      <section v-for="r in requests ?? []" :key="r.id" class="card block req">
        <div class="grow">
          <b><bdi>{{ r.workspace_name || r.workspace }}</bdi></b>
          <span class="muted"> · {{ r.plan_name }} · <bdi>{{ money(r.price_monthly, r.currency) }}</bdi> {{ $t("/ month") }}</span>
          <p class="small"><bdi>{{ r.by }}</bdi> · <bdi>{{ r.contact }}</bdi> · {{ fmtDate(r.created_at) }}</p>
          <p v-if="r.note" class="small">“<bdi>{{ r.note }}</bdi>”</p>
          <p v-if="r.handled_at" class="small muted">{{ $t("Handled {date}", { date: fmtDate(r.handled_at) }) }}</p>
        </div>
        <div v-if="!r.handled_at" class="actions">
          <button class="btn primary sm" @click="open = r.workspace">{{ $t("Open workspace") }}</button>
          <button class="btn sm" @click="dismiss(r)">{{ $t("Close request") }}</button>
        </div>
      </section>
    </template>

    <!-- People -->
    <template v-if="tab === 'users'">
      <div class="filters">
        <input v-model="userQ" class="input" type="search" dir="auto" :placeholder="$t('Search by name, email or phone')" :aria-label="$t('Search')" />
      </div>
      <p v-if="!users" class="muted">{{ $t("Loading…") }}</p>
      <section v-else class="card list">
        <div v-for="u in users.results" :key="u.id" class="urow">
          <div class="grow">
            <b><bdi>{{ u.name || u.email || u.phone }}</bdi></b>
            <span v-if="u.is_staff" class="chip active">{{ $t("Staff") }}</span>
            <span v-if="!u.active" class="chip suspended">{{ $t("Blocked") }}</span>
            <p class="small muted">
              {{ contactLine(u) }}
            </p>
            <p class="small">
              <span v-for="w in u.workspaces" :key="w.id" class="wslink" @click="open = w.id"><bdi>{{ w.name }}</bdi></span>
            </p>
            <p class="small muted">{{ $t("Joined {date}", { date: fmtDate(u.created_at) }) }} ·
              {{ u.last_login_at ? $t("last sign-in {date}", { date: fmtDate(u.last_login_at) }) : $t("never signed in") }}</p>
          </div>
          <button v-if="u.active && !u.is_staff" class="btn sm danger" @click="setActive(u, false)">{{ $t("Block") }}</button>
          <button v-else-if="!u.active" class="btn sm" @click="setActive(u, true)">{{ $t("Unblock") }}</button>
        </div>
        <p v-if="!users.results.length" class="muted pad">{{ $t("No one matches.") }}</p>
      </section>
      <p v-if="users" class="hint">{{ $t("{shown} of {total}", { shown: users.results.length, total: users.count }) }}
        <button v-if="users.next !== null" class="btn sm" @click="loadUsers(true)">{{ $t("Show more") }}</button></p>
    </template>

    <!-- Plans -->
    <template v-if="tab === 'plans'">
      <div class="plans">
        <section v-for="p in plans" :key="p.id" class="card block">
          <div class="row"><h2>{{ p.name }}</h2><span v-if="!p.is_public" class="chip">{{ $t("Hidden") }}</span></div>
          <p class="price"><bdi>{{ money(p.price_monthly, p.currency) }}</bdi> <span class="muted small">{{ $t("/ month") }}</span></p>
          <ul class="small">
            <li v-for="[k, label] in LIMIT_KEYS" :key="k">{{ $t(label) }}: <b>{{ p.limits[k] ?? $t("Unlimited") }}</b></li>
          </ul>
          <p class="small muted"><bdi>{{ p.code }}</bdi> · {{ $t("{n} workspaces", { n: p.workspaces }) }}</p>
          <button class="btn sm" @click="edit(p)">{{ $t("Edit") }}</button>
        </section>
      </div>
      <button class="btn" @click="edit()">{{ $t("New plan") }}</button>
      <p class="hint">{{ $t("Changing a plan's limits applies them to every workspace on it right away. Prices apply from the next payment.") }}</p>
    </template>

    <div v-if="editing" class="scrim" @click.self="editing = null">
      <form v-dialog="() => (editing = null)" class="card dlg stack" role="dialog" aria-modal="true" :aria-label="$t('Plan')" @submit.prevent="savePlan">
        <h2>{{ editing.id ? $t("Edit {plan}", { plan: editing.name ?? "" }) : $t("New plan") }}</h2>
        <label v-if="!editing.id" class="field"><span>{{ $t("Code (fixed once saved)") }}</span>
          <input v-model="editing.code" class="input" dir="ltr" required pattern="[a-z0-9][a-z0-9_\-]{0,29}" /></label>
        <div class="two">
          <label class="field"><span>{{ $t("Name") }}</span><input v-model="editing.name" class="input" dir="auto" required maxlength="60" /></label>
          <label class="field"><span>{{ $t("Name in Arabic") }}</span><input v-model="editing.name_ar" class="input" dir="rtl" maxlength="60" /></label>
        </div>
        <div class="two">
          <label class="field"><span>{{ $t("Price a month") }}</span>
            <input v-model="editing.price_monthly" class="input" dir="ltr" inputmode="decimal" required pattern="\d+(\.\d{1,2})?" /></label>
          <label class="field"><span>{{ $t("Currency") }}</span>
            <input v-model="editing.currency" class="input" dir="ltr" maxlength="3" required pattern="[A-Za-z]{3}" /></label>
        </div>
        <div class="two">
          <label v-for="[k, label] in LIMIT_KEYS" :key="k" class="field"><span>{{ $t(label) }}</span>
            <input v-model="editing.limitsText![k]" class="input" type="number" min="0" :placeholder="$t('Unlimited')" /></label>
        </div>
        <label class="check"><input v-model="editing.is_public" type="checkbox" /> {{ $t("Show on the plans page") }}</label>
        <div class="row end">
          <button type="button" class="btn ghost" @click="editing = null">{{ $t("Cancel") }}</button>
          <button class="btn primary">{{ $t("Save") }}</button>
        </div>
      </form>
    </div>

    <StaffWorkspaceDialog v-if="open" :id="open" :plans="plans" @close="open = null" @changed="changed" />
  </main>
</template>

<style scoped>
.tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); margin-bottom: 16px; overflow-x: auto; }
.tab { background: none; border: 0; border-bottom: 2px solid transparent; padding: 8px 12px; font: inherit; font-size: 14px; color: var(--muted); cursor: pointer; white-space: nowrap; }
.tab.on { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }
.count { margin-inline-start: 6px; background: var(--warn-soft); color: var(--warn); border-radius: 999px; padding: 0 7px; font-size: 12px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-bottom: 8px; }
.tile { padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; }
.tile b { font-size: 24px; }
.tile.link { cursor: pointer; font: inherit; color: inherit; text-align: start; }
.cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-top: 16px; }
.block { padding: 16px; }
.block h2 { margin: 0 0 8px; font-size: 16px; }
.line { display: flex; gap: 10px; align-items: baseline; width: 100%; background: none; border: 0; border-top: 1px solid var(--line); padding: 8px 0; font: inherit; text-align: start; cursor: pointer; color: inherit; }
.line .name { flex: 1; font-weight: 550; }
.filters { display: flex; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
.filters .input[type=search] { flex: 1; min-width: 220px; }
.filters select { width: auto; }
.list { overflow: hidden; }
.thead, .trow { display: grid; grid-template-columns: minmax(200px, 2.2fr) 1.2fr 1fr 1fr .6fr .6fr; gap: 10px; align-items: center; padding: 10px 14px; }
.thead { font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
.trow { width: 100%; background: none; border: 0; border-bottom: 1px solid var(--line); font: inherit; text-align: start; cursor: pointer; color: inherit; }
.trow:hover, .line:hover { background: #f7f8fa; }
.ws { display: flex; flex-direction: column; min-width: 0; }
.ws .name, .ws .small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.name { font-weight: 550; }
.lbl { display: none; }
.pad { padding: 14px; }
.urow { display: flex; gap: 12px; align-items: center; padding: 12px 14px; border-bottom: 1px solid var(--line); }
.urow p { margin: 2px 0; }
.wslink { color: var(--primary); cursor: pointer; margin-inline-end: 10px; }
.grow { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.req { display: flex; gap: 12px; align-items: center; margin-bottom: 10px; }
.req p { margin: 4px 0 0; }
.actions { display: flex; flex-direction: column; gap: 6px; }
.check { display: inline-flex; align-items: center; gap: 6px; font-size: 14px; margin-bottom: 12px; }
.plans { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 12px; }
.plans .block { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.plans ul { margin: 0; padding-inline-start: 18px; }
.row { display: flex; align-items: center; gap: 8px; }
.row h2 { margin: 0; }
.row.end { justify-content: flex-end; }
.price { margin: 0; font-size: 22px; font-weight: 700; }
.chip { font-size: 12px; font-weight: 600; padding: 3px 8px; border-radius: 999px; background: #eceef1; white-space: nowrap; margin-inline-start: 6px; }
.chip.trial { background: var(--info-soft, #e0f2fe); color: var(--info, #0369a1); }
.chip.active { background: var(--good-soft); color: var(--good); }
.chip.past_due { background: var(--warn-soft); color: var(--warn); }
.chip.expired, .chip.canceled, .chip.suspended { background: var(--bad-soft); color: var(--bad); }
.small { font-size: 12px; }
.warn { color: var(--warn); }
.bad { color: var(--bad); }
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(520px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 20px; }
.dlg h2 { margin: 0; font-size: 17px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 760px) {
  .thead { display: none; }
  .trow { grid-template-columns: 1fr auto; row-gap: 4px; }
  .trow > :nth-child(n+3) { font-size: 13px; }
  .lbl { display: inline; }
  .two { grid-template-columns: 1fr; }
  .req { flex-direction: column; align-items: stretch; }
  .actions { flex-direction: row; }
}
</style>
