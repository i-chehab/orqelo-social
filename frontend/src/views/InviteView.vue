<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type InviteInfo } from "../api";
import { locale, t } from "../i18n";
import { me, signedIn, useSession } from "../lib/session";

const route = useRoute();
const router = useRouter();
const token = String(route.query.token ?? "");
const info = ref<InviteInfo | null>(null);
const error = ref("");
const busy = ref(false);
const name = ref("");
const password = ref("");
const LABEL: Record<string, string> = { admin: "Admin", editor: "Editor", viewer: "Viewer" };

onMounted(async () => {
  try {
    info.value = await api.auth.invite(token);
  } catch (e) {
    error.value = (e as Error).message;
  }
});

async function accept() {
  busy.value = true;
  try {
    useSession(await api.auth.acceptInvite(token));
    await router.replace("/posts");
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}

async function create() {
  busy.value = true;
  error.value = "";
  try {
    useSession(await api.auth.signupInvited({
      email: info.value!.email, password: password.value, name: name.value, invite: token, locale: locale.value }));
    await router.replace("/posts");
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
const here = `/invite?token=${encodeURIComponent(token)}`;
</script>

<template>
  <div class="auth">
    <div class="card box stack">
      <h1>{{ $t("You're invited") }}</h1>
      <p v-if="!info && !error" class="muted">{{ $t("Loading…") }}</p>
      <template v-if="info">
        <p>{{ t("{inviter} invited you to {workspace} as {role}.", { inviter: info.invited_by, workspace: info.workspace, role: t(LABEL[info.role] ?? info.role) }) }}</p>
        <template v-if="signedIn && me">
          <p class="muted small">{{ t("You're signed in as {who}.", { who: me.email || me.phone || me.name }) }}</p>
          <button class="btn primary wide" :disabled="busy" @click="accept">{{ $t("Join {workspace}", { workspace: info.workspace }) }}</button>
        </template>
        <template v-else-if="info.has_account">
          <RouterLink class="btn primary wide" :to="{ name: 'login', query: { next: here } }">{{ $t("Sign in to join") }}</RouterLink>
        </template>
        <form v-else class="stack" @submit.prevent="create">
          <p class="muted small">{{ t("Create your account for {email}.", { email: "\u2066" + info.email + "\u2069" }) }}</p>
          <label class="field"><span>{{ $t("Your name") }}</span><input v-model="name" class="input" autocomplete="name" dir="auto" required /></label>
          <label class="field"><span>{{ $t("Password") }}</span><input v-model="password" class="input" type="password" autocomplete="new-password" minlength="10" required />
            <span class="hint">{{ $t("At least 10 characters.") }}</span></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Create account and join") }}</button>
          <RouterLink class="small" :to="{ name: 'login', query: { next: here } }">{{ $t("Or sign in another way") }}</RouterLink>
        </form>
      </template>
      <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.auth { min-height: 100vh; display: grid; place-items: center; padding: 24px 16px; }
.box { width: min(440px, 100%); padding: 28px; gap: 14px; }
h1 { margin: 0; font-size: 22px; }
.wide { width: 100%; justify-content: center; }
.small { font-size: 13px; }
</style>
