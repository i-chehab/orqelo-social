<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, ApiError, type Provider, type SocialAccount, type Usage } from "../api";
import PlatformLabel from "../components/PlatformLabel.vue";
import { daysUntil, PLATFORMS, PROVIDERS } from "../lib/platforms";
import { t, tn } from "../i18n";
import { toast } from "../lib/toast";

const route = useRoute();
const router = useRouter();
const accounts = ref<SocialAccount[]>([]);
const loading = ref(true);
const loadError = ref("");
const connecting = ref<Provider | null>(null);
const usage = ref<Usage | null>(null);

const REASONS: Record<string, string> = {
  user_denied: "you cancelled the permission screen",
  access_denied: "you cancelled the permission screen",
  no_pages: "no Facebook Pages were found on that login",
  no_channel: "no YouTube channel was found on that Google account",
  token_exchange_failed: "the platform rejected the sign-in; try again",
  missing_code: "the platform didn't send a sign-in code",
  tenant_not_found: "your workspace wasn't found",
  account_limit: "your plan's account limit is reached",
  pkce_expired: "the sign-in took too long; start again",
};

const grouped = computed(() =>
  PROVIDERS.map((p) => ({
    ...p,
    accounts: accounts.value.filter((a) => PLATFORMS[a.platform].provider === p.id),
  })),
);

async function load() {
  loading.value = true;
  loadError.value = "";
  try {
    [accounts.value, usage.value] = await Promise.all([
      api.accounts.list().then((r) => r.results),
      api.usage().catch(() => null),
    ]);
  } catch (e) {
    loadError.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

// After the OAuth round trip the backend sends us back with ?meta=connected&count=2
// or ?linkedin=error&reason=user_denied. Show it once, then clean the URL.
function readReturn() {
  for (const p of PROVIDERS) {
    const result = route.query[p.id];
    if (!result) continue;
    if (result === "connected") {
      const n = Number(route.query.count ?? 0);
      const skipped = Number(route.query.skipped ?? 0);
      toast(tn(n, "{p}: connected {n} account.", "{p}: connected {n} accounts.", { p: t(p.label) }), "good");
      if (skipped) toast(t("{n} more couldn't be added: your plan's account limit is reached.", { n: skipped }), "bad", 8000);
    } else {
      const reason = String(route.query.reason ?? "");
      toast(t("{p} not connected: {reason}.", { p: t(p.label), reason: REASONS[reason] ? t(REASONS[reason]) : reason || t("unknown error") }), "bad", 8000);
    }
    router.replace({ query: {} });
  }
}

async function connect(provider: Provider) {
  connecting.value = provider;
  try {
    const back = `${window.location.origin}${router.resolve({ name: "accounts" }).href}`;
    const { authorize_url } = await api.connect(provider, back);
    window.location.assign(authorize_url);
  } catch (e) {
    connecting.value = null;
    const msg = e instanceof ApiError && e.status === 503
      ? t("This platform's app keys aren't set on the server yet.")
      : (e as Error).message;
    toast(msg, "bad", 7000);
  }
}

async function disconnect(a: SocialAccount) {
  if (!window.confirm(t("Disconnect {name}? Its scheduled posts and posting history here are removed, and our access is revoked on the platform where it allows that.", { name: a.display_name || t(PLATFORMS[a.platform].label) }))) return;
  try {
    await api.accounts.remove(a.id);
    accounts.value = accounts.value.filter((x) => x.id !== a.id);
    toast(t("Account disconnected."), "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

function health(a: SocialAccount): { text: string; tone: "good" | "warn" | "bad" } {
  if (a.status === "needs_reauth") return { text: t("Reconnect needed"), tone: "bad" };
  if (a.status === "disabled") return { text: t("Disabled"), tone: "bad" };
  const days = daysUntil(a.token_expires_at);
  // Short-lived tokens that refresh on their own (YouTube, TikTok, X) aren't a warning.
  if (days !== null && !["youtube", "tiktok", "x"].includes(a.platform)) {
    if (days < 0) return { text: t("Expired — reconnect"), tone: "bad" };
    if (days <= 7) return { text: tn(days, "Expires in {n} day", "Expires in {n} days"), tone: "warn" };
  }
  return { text: t("Connected"), tone: "good" };
}

onMounted(() => {
  readReturn();
  load();
});
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Accounts") }}</h1>
        <p>{{ $t("Connect the profiles and pages you want to post to.") }}</p>
      </div>
    </div>

    <div v-if="usage && usage.accounts.limit !== null" class="usage card">
      <span>{{ $t("{used} of {limit} accounts connected", { used: usage.accounts.used, limit: usage.accounts.limit }) }}</span>
      <span class="bar"><span :style="{ width: Math.min(100, (usage.accounts.used / Math.max(usage.accounts.limit, 1)) * 100) + '%' }" /></span>
    </div>

    <p v-if="loadError" class="error-text">{{ $t("Couldn't load accounts: {error}", { error: loadError }) }}</p>

    <div class="grid">
      <section v-for="g in grouped" :key="g.id" class="card provider">
        <div class="provider-head">
          <div>
            <h2>{{ $t(g.label) }}</h2>
            <p class="muted">{{ $t(g.covers) }}</p>
          </div>
          <button class="btn sm" :disabled="connecting !== null" @click="connect(g.id)">
            {{ connecting === g.id ? $t("Opening…") : g.accounts.length ? $t("Reconnect / add") : $t("Connect") }}
          </button>
        </div>

        <ul v-if="g.accounts.length" class="list">
          <li v-for="a in g.accounts" :key="a.id">
            <span class="who">
              <PlatformLabel :platform="a.platform" :name="a.display_name || a.external_id" />
              <span class="health" :class="health(a).tone">{{ health(a).text }}</span>
            </span>
            <button class="btn ghost sm danger" @click="disconnect(a)">{{ $t("Disconnect") }}</button>
          </li>
        </ul>
        <p v-else-if="!loading" class="none">{{ $t("Nothing connected yet.") }}</p>
      </section>
    </div>
  </main>
</template>

<style scoped>
.usage { display: flex; align-items: center; gap: 14px; padding: 10px 16px; margin-bottom: 16px; font-size: 13px; }
.bar { flex: 1; max-width: 260px; height: 6px; background: #eceef1; border-radius: 3px; overflow: hidden; }
.bar span { display: block; height: 100%; background: var(--primary); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(360px, 100%), 1fr)); gap: 16px; }
.provider { padding: 18px; display: flex; flex-direction: column; gap: 14px; }
.provider-head { display: flex; align-items: flex-start; gap: 12px; justify-content: space-between; }
.provider-head p { font-size: 13px; margin-top: 2px; }
.list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.list li { display: flex; align-items: center; gap: 10px; padding: 10px 0; border-top: 1px solid var(--line); }
.none { color: var(--muted); font-size: 13px; border-top: 1px dashed var(--line); padding-top: 12px; }
.who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.who .health { padding-inline-start: 16px; }
.health { font-size: 12px; font-weight: 600; white-space: nowrap; }
.health.good { color: var(--good); }
.health.warn { color: var(--warn); }
.health.bad { color: var(--bad); }
</style>
