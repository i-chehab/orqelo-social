<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api";
import { setLocale, t } from "../i18n";
import { me, mode, useSession } from "../lib/session";
import { toast } from "../lib/toast";

const name = ref(me.value?.name ?? "");
watch(me, (m) => { if (m) name.value = m.name; });
const current = ref("");
const password = ref("");
const busy = ref(false);

async function saveProfile() {
  busy.value = true;
  try {
    me.value = await api.auth.updateMe({ name: name.value });
    toast(t("Saved."), "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    busy.value = false;
  }
}

async function language(l: "en" | "ar") {
  setLocale(l);
  me.value = await api.auth.updateMe({ locale: l }).catch(() => me.value);
}

async function savePassword() {
  busy.value = true;
  try {
    useSession(await api.auth.changePassword(password.value, current.value || undefined));
    current.value = password.value = "";
    toast(t("Password saved. You were signed out on your other devices."), "good", 6000);
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

async function resend() {
  try {
    await api.auth.resendVerify();
    toast(t("Sent. Check your inbox (and spam)."), "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

const PREFS: ["problems" | "approvals" | "plan", string][] = [
  ["problems", "Posts that fail and accounts to reconnect"],
  ["approvals", "Posts waiting for approval, approved or sent back"],
  ["plan", "Plan limits and trial reminders"],
];
async function setPref(k: "problems" | "approvals" | "plan", on: boolean) {
  try {
    me.value = await api.auth.updateMe({ email_prefs: { [k]: on } });
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

const roleLabel: Record<string, string> = { owner: "Owner", admin: "Admin", editor: "Editor", viewer: "Viewer" };
</script>

<template>
  <main class="page narrow">
    <div class="page-head"><div><h1>{{ $t("Your account") }}</h1></div></div>
    <p v-if="mode !== 'studio'" class="muted">{{ $t("You're signed in through Orqelo; manage your account there.") }}</p>
    <template v-else-if="me">
      <section class="card block stack">
        <h2>{{ $t("Profile") }}</h2>
        <form class="stack" @submit.prevent="saveProfile">
          <label class="field"><span>{{ $t("Your name") }}</span><input v-model="name" class="input" maxlength="150" dir="auto" /></label>
          <div class="row"><button class="btn primary sm" :disabled="busy">{{ $t("Save") }}</button></div>
        </form>
        <dl class="facts">
          <template v-if="me.email"><dt>{{ $t("Email") }}</dt><dd><bdi dir="ltr">{{ me.email }}</bdi>
            <span v-if="me.email_verified" class="good small"> · {{ $t("confirmed") }}</span>
            <template v-else> · <button class="link" @click="resend">{{ $t("Send the confirmation again") }}</button></template></dd></template>
          <template v-if="me.phone"><dt>{{ $t("Mobile number") }}</dt><dd><bdi dir="ltr">{{ me.phone }}</bdi></dd></template>
          <dt>{{ $t("Google") }}</dt><dd>{{ me.google ? $t("Linked") : $t("Not linked (sign in with Google once to link it)") }}</dd>
          <dt>{{ $t("Language") }}</dt>
          <dd><button class="btn sm" :class="{ primary: me.locale === 'en' }" @click="language('en')">English</button>
            <button class="btn sm" :class="{ primary: me.locale === 'ar' }" @click="language('ar')">العربية</button></dd>
        </dl>
      </section>
      <section v-if="me.email" class="card block stack">
        <h2>{{ $t("Emails") }}</h2>
        <label v-for="[k, label] in PREFS" :key="k" class="check">
          <input type="checkbox" :checked="me.email_prefs[k]" @change="setPref(k, ($event.target as HTMLInputElement).checked)" />
          {{ $t(label) }}
        </label>
      </section>
      <section class="card block stack">
        <h2>{{ me.has_password ? $t("Change password") : $t("Set a password") }}</h2>
        <form class="stack" @submit.prevent="savePassword">
          <label v-if="me.has_password" class="field"><span>{{ $t("Current password") }}</span>
            <input v-model="current" class="input" type="password" autocomplete="current-password" required /></label>
          <label class="field"><span>{{ $t("New password") }}</span>
            <input v-model="password" class="input" type="password" autocomplete="new-password" minlength="10" required />
            <span class="hint">{{ $t("At least 10 characters.") }}</span></label>
          <div class="row"><button class="btn primary sm" :disabled="busy">{{ $t("Save") }}</button></div>
        </form>
      </section>
      <section class="card block stack">
        <h2>{{ $t("Workspaces") }}</h2>
        <ul class="ws">
          <li v-for="w in me.workspaces" :key="w.id"><b dir="auto">{{ w.name }}</b>
            <span class="muted small">{{ $t(roleLabel[w.role]) }}</span>
            <span v-if="w.id === me.workspace" class="good small">{{ $t("current") }}</span></li>
        </ul>
      </section>
    </template>
  </main>
</template>

<style scoped>
.narrow { max-width: 720px; }
.block { padding: 18px; margin-bottom: 16px; }
.block h2 { margin: 0; font-size: 16px; }
.facts { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 0; font-size: 14px; }
.facts dt { color: var(--muted); }
.facts dd { margin: 0; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.link { border: 0; background: none; color: var(--primary); text-decoration: underline; cursor: pointer; font: inherit; padding: 0; }
.good { color: var(--good); }
.ws { list-style: none; margin: 0; padding: 0; }
.ws li { display: flex; gap: 10px; align-items: center; padding: 6px 0; border-top: 1px solid var(--line); }
.row { display: flex; gap: 8px; }
.check { display: flex; gap: 8px; align-items: center; font-size: 14px; }
</style>
