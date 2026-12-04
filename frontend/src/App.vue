<script setup lang="ts">
import { ref } from "vue";
import { hasToken, storeDevToken } from "./api";
import { dismiss, toasts } from "./lib/toast";

const signedIn = ref(hasToken());
// Sign-out only makes sense for the pasted dev token; inside Orqelo the host owns auth.
const devMode = import.meta.env.DEV;
const pasted = ref("");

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
        Inside Orqelo you're signed in automatically. For local development, paste a token from
        <code>python manage.py dev_token</code>.
      </p>
      <label class="field">
        <span>Dev token</span>
        <textarea v-model="pasted" class="input" rows="4" placeholder="eyJhbGciOi…" />
      </label>
      <button class="btn primary" :disabled="!pasted.trim()" @click="useToken">Continue</button>
    </div>
  </div>

  <template v-else>
    <header class="topbar">
      <div class="brand"><span class="mark" aria-hidden="true" /><span class="brand-text">Social</span></div>
      <nav>
        <RouterLink to="/posts">Posts</RouterLink>
        <RouterLink to="/analytics">Analytics</RouterLink>
        <RouterLink to="/media">Media</RouterLink>
        <RouterLink to="/accounts">Accounts</RouterLink>
        <RouterLink to="/settings">Settings</RouterLink>
      </nav>
      <div class="spacer" />
      <RouterLink to="/compose" class="btn primary">New post</RouterLink>
      <button v-if="devMode" class="btn ghost sm" title="Forget the dev token" @click="signOut">Sign out</button>
    </header>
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

.toasts { position: fixed; right: 20px; top: 68px; display: flex; flex-direction: column; gap: 8px; z-index: 100; }
.toast {
  max-width: 380px; padding: 10px 14px; border-radius: var(--radius-sm);
  background: var(--ink); color: #fff; box-shadow: var(--shadow-lg); cursor: pointer;
}
.toast.good { background: var(--good); }
@media (max-width: 640px) {
  .topbar { gap: 8px; padding: 0 12px; }
  .brand-text { display: none; }
  nav a { padding: 6px 8px; }
  .topbar .btn { padding: 0 10px; }
  .toasts { left: 12px; right: 12px; }
}
.toast.bad { background: var(--bad); }
</style>
