<script setup lang="ts">
import { ref, watch } from "vue";
import { hasToken, storeDevToken } from "./api";
import { loadConfig, serverConfig } from "./lib/config";
import { attention, watchAttention } from "./lib/attention";
import { locale, setLocale } from "./i18n";
import { dismiss, toasts } from "./lib/toast";
import LimitBanner from "./components/LimitBanner.vue";

const signedIn = ref(hasToken());
// Sign-out only makes sense for the pasted dev token; inside Orqelo the host owns auth.
const devMode = import.meta.env.DEV;
const pasted = ref("");

let stopAttention: (() => void) | null = null;
watch(signedIn, (yes) => {
  stopAttention?.();
  stopAttention = null;
  if (yes) {
    loadConfig();
    stopAttention = watchAttention();
  }
}, { immediate: true });

function useToken() {
  if (!pasted.value.trim()) return;
  storeDevToken(pasted.value.trim());
  signedIn.value = hasToken();
}

function signOut() {
  storeDevToken(null);
  signedIn.value = hasToken();
}
</script>

<template>
  <div v-if="!signedIn" class="login">
    <div class="card login-card stack">
      <h1>Orqelo Social</h1>
      <p class="muted">
        {{ $t("Inside Orqelo you're signed in automatically. For local development, paste a token from") }}
        <code>python manage.py dev_token</code>.
      </p>
      <label class="field">
        <span>{{ $t("Dev token") }}</span>
        <textarea v-model="pasted" class="input" rows="4" placeholder="eyJhbGciOi…" />
      </label>
      <button class="btn primary" :disabled="!pasted.trim()" @click="useToken">{{ $t("Continue") }}</button>
    </div>
  </div>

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
        <RouterLink to="/settings">{{ $t("Settings") }}</RouterLink>
      </nav>
      <div class="spacer" />
      <RouterLink to="/compose" class="btn primary">{{ $t("New post") }}</RouterLink>
      <button v-if="devMode" class="btn ghost sm"       :title="$t('Forget the dev token')" @click="signOut">{{ $t("Sign out") }}</button>
      <button class="btn ghost sm lang" :title="$t('Language')" @click="setLocale(locale === 'ar' ? 'en' : 'ar')">{{ locale === "ar" ? "English" : "العربية" }}</button>
    </header>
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

.login { min-height: 100vh; display: grid; place-items: center; padding: 24px; }
.login-card { width: min(440px, 100%); padding: 28px; }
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
</style>
