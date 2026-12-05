<script setup lang="ts">
import { computed, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, storeDevToken } from "./api";
import { loadConfig, serverConfig } from "./lib/config";
import { attention, watchAttention } from "./lib/attention";
import { locale, setLocale, t, tn } from "./i18n";
import { billing, daysLeft, loadBilling } from "./lib/billing";
import { dismiss, toast, toasts } from "./lib/toast";
import { browserTimeZone } from "./lib/tz";
import { canWrite, me, mode, onSignedOut, signedIn, signOut, switchWorkspace, useSession } from "./lib/session";
import LimitBanner from "./components/LimitBanner.vue";

const route = useRoute();
const router = useRouter();
const shell = computed(() => signedIn.value && !route.meta.public);

let stopAttention: (() => void) | null = null;
watch([shell, () => me.value?.workspace], ([on]) => {
  stopAttention?.();
  stopAttention = null;
  if (on) {
    serverConfig.value = null;
    loadConfig();
    stopAttention = watchAttention();
    if (mode.value === "studio") loadBilling(); else billing.value = null;
  }
}, { immediate: true });

const planBanner = computed(() => {
  const b = billing.value;
  if (!b || route.name === "billing") return null;
  if (b.status === "expired") return { tone: "bad", text: t("Your trial or plan has ended: nothing is posted until you choose a plan.") };
  if (b.status === "past_due") return { tone: "warn", text: t("Your payment is due. Posting stops in a few days if it isn't renewed.") };
  const n = daysLeft(b.trial_ends_at);
  if (b.status === "trial" && n !== null && n <= 5) return { tone: "info", text: tn(n, "{n} day left in your free trial.", "{n} days left in your free trial.") };
  return null;
});

onSignedOut(() => router.push({ name: "login", query: { next: route.fullPath } }));

async function leave() {
  if (mode.value === "token") storeDevToken(null);
  await signOut();
  await router.push({ name: "login" });
}

async function onWorkspace(e: Event) {
  const sel = e.target as HTMLSelectElement;
  const id = sel.value;
  if (id === "__new") {
    sel.value = me.value?.workspace ?? "";
    const name = window.prompt(t("Name of the new workspace"));
    if (!name?.trim()) return;
    try {
      useSession(await api.auth.newWorkspace(name.trim(), browserTimeZone));
      await router.push("/posts");
    } catch (err) {
      toast((err as Error).message, "bad");
    }
    return;
  }
  try {
    await switchWorkspace(id);
    await router.push("/posts");
  } catch (err) {
    toast((err as Error).message, "bad");
  }
}

function flipLocale() {
  const next = locale.value === "ar" ? "en" : "ar";
  setLocale(next);
  if (mode.value === "studio") api.auth.updateMe({ locale: next }).then((m) => (me.value = m)).catch(() => {});
}

async function resend() {
  try {
    await api.auth.resendVerify();
    toast(t("Sent. Check your inbox (and spam)."), "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}
</script>

<template>
  <RouterView v-if="!shell" />

  <template v-else>
    <header class="topbar">
      <div class="brand"><span class="mark" aria-hidden="true" /><span class="brand-text">{{ $t("Social") }}</span></div>
      <nav>
        <RouterLink to="/posts">
          {{ $t("Posts") }}
          <span v-if="attention?.failed_posts" class="badge-n" :title="$tn(attention.failed_posts, '{n} post failed recently', '{n} posts failed recently')">{{ attention.failed_posts }}</span>
          <span v-if="attention?.approvals" class="badge-n warn" :title="$tn(attention.approvals, '{n} post waiting for approval', '{n} posts waiting for approval')">{{ attention.approvals }}</span>
        </RouterLink>
        <RouterLink v-if="serverConfig?.comments_inbox" to="/inbox">
          {{ $t("Comments") }}
          <span v-if="attention?.comments_open" class="badge-n info" :title="$tn(attention.comments_open, '{n} comment to answer', '{n} comments to answer')">{{ attention.comments_open }}</span>
        </RouterLink>
        <RouterLink v-if="attention?.failed_posts" to="/problems">{{ $t("Problems") }}</RouterLink>
        <RouterLink to="/analytics">{{ $t("Analytics") }}</RouterLink>
        <RouterLink to="/media">{{ $t("Media") }}</RouterLink>
        <RouterLink to="/accounts">
          {{ $t("Accounts") }}
          <span v-if="attention?.reconnect.length" class="badge-n" :title="$tn(attention.reconnect.length, '{n} account needs reconnecting', '{n} accounts need reconnecting')">{{ attention.reconnect.length }}</span>
        </RouterLink>
        <RouterLink v-if="mode === 'studio'" to="/team">{{ $t("Team") }}</RouterLink>
        <RouterLink v-if="mode === 'studio'" to="/billing">{{ $t("Plan") }}</RouterLink>
        <RouterLink to="/settings">{{ $t("Settings") }}</RouterLink>
        <RouterLink v-if="me?.is_staff" to="/staff">{{ $t("Admin panel") }}</RouterLink>
      </nav>
      <div class="spacer" />
      <select v-if="me && me.workspaces.length" class="input ws" :value="me.workspace ?? ''" :aria-label="$t('Workspace')" @change="onWorkspace">
        <option v-for="w in me.workspaces" :key="w.id" :value="w.id">{{ w.name }}</option>
        <option value="__new">{{ $t("+ New workspace") }}</option>
      </select>
      <RouterLink v-if="canWrite" to="/compose" class="btn primary">{{ $t("New post") }}</RouterLink>
      <RouterLink v-if="me" to="/account" class="btn ghost sm who" :title="$t('Your account')"><bdi>{{ me.name || me.email || me.phone }}</bdi></RouterLink>
      <button class="btn ghost sm" @click="leave">{{ $t("Sign out") }}</button>
      <button class="btn ghost sm lang" :title="$t('Language')" @click="flipLocale">{{ locale === "ar" ? "English" : "العربية" }}</button>
    </header>
    <div v-if="me?.email && !me.email_verified" class="verify-banner" role="status">
      <span>{{ $t("Confirm your email ({email}) to keep your account safe.", { email: me.email }) }}</span>
      <button class="btn ghost sm" @click="resend">{{ $t("Send the email again") }}</button>
    </div>
    <div v-if="planBanner" class="plan-banner" :class="planBanner.tone" role="status">
      <span>{{ planBanner.text }}</span>
      <RouterLink to="/billing" class="btn sm">{{ $t("See plans") }}</RouterLink>
    </div>
    <LimitBanner />
    <RouterView :key="$route.path" />
  </template>

  <div class="toasts" aria-live="polite">
    <div v-for="t in toasts" :key="t.id" class="toast" :class="t.tone" @click="dismiss(t.id)">{{ t.text }}</div>
  </div>
</template>

<style scoped>
.topbar {
  position: sticky; top: 0; z-index: 20;
  display: flex; align-items: center; gap: 20px;
  height: 56px; padding: 0 24px;
  background: var(--surface); border-bottom: 1px solid var(--line);
}
.brand { display: flex; align-items: center; gap: 8px; font-weight: 650; font-size: 15px; }
.mark { width: 22px; height: 22px; border-radius: 6px; background: var(--primary); }
nav { display: flex; gap: 4px; }
nav a {
  padding: 6px 10px; border-radius: var(--radius-sm);
  color: var(--ink-2); text-decoration: none; font-weight: 550;
}
nav a:hover { background: #f3f4f6; }
nav a.router-link-active { background: var(--primary-soft); color: var(--primary); }
.topbar .btn.primary { text-decoration: none; }

code { background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 12px; }

.toasts { position: fixed; inset-inline-end: 20px; top: 68px; display: flex; flex-direction: column; gap: 8px; z-index: 100; }
.toast {
  max-width: 380px; padding: 10px 14px; border-radius: var(--radius-sm);
  background: var(--ink); color: #fff; box-shadow: var(--shadow-lg); cursor: pointer;
}
.toast.good { background: var(--good); }
@media (max-width: 760px) {
  /* Two rows: brand + actions, then the nav as a strip that scrolls sideways. */
  .topbar { flex-wrap: wrap; height: auto; gap: 8px; padding: 8px 12px 0; }
  .brand-text { display: none; }
  nav {
    order: 3; flex: 1 0 100%; overflow-x: auto; scrollbar-width: none;
    margin: 0 -12px; padding: 0 8px 6px; white-space: nowrap;
  }
  nav::-webkit-scrollbar { display: none; }
  nav a { padding: 6px 8px; flex: none; }
  .topbar .btn { padding: 0 10px; }
  .toasts { inset-inline: 12px; top: 100px; }
  .toast { max-width: none; }
}
.toast.bad { background: var(--bad); }
.badge-n.warn { background: var(--warn); }
.badge-n.info { background: var(--primary); }
.badge-n { display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 18px; padding: 0 5px; margin-inline-start: 4px; border-radius: 9px; background: var(--bad); color: #fff; font-size: 11px; font-weight: 600; line-height: 1; }
.brand-text { white-space: nowrap; }
@media (max-width: 1360px) { .brand-text { display: none; } }
.ws { width: auto; max-width: 180px; height: 34px; padding-block: 0; }
.who { max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.plan-banner { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 8px 16px; font-size: 13px; flex-wrap: wrap; }
.plan-banner.bad { background: var(--bad-soft); }
.plan-banner.warn { background: var(--warn-soft); }
.plan-banner.info { background: var(--info-soft, #e0f2fe); }
.verify-banner { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 8px 16px; background: var(--info-soft, #e0f2fe); font-size: 13px; flex-wrap: wrap; }
@media (max-width: 760px) { .ws { max-width: 120px; } .who { display: none; } }
</style>
