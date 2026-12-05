<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type AuthOptions, type Session } from "../api";
import { locale, setLocale, t } from "../i18n";
import { browserTimeZone } from "../lib/tz";
import { mode, useSession } from "../lib/session";
import { storeDevToken } from "../api";

const devMode = import.meta.env.DEV;
const pasted = ref("");
async function useDevToken() {
  storeDevToken(pasted.value.trim());
  mode.value = "token";
  await router.replace(next.value);
}

type Page = "login" | "signup" | "forgot" | "reset" | "verify" | "magic" | "google";
const route = useRoute();
const router = useRouter();
const page = computed(() => route.meta.auth as Page);
const next = computed(() => {
  const n = String(route.query.next ?? "/posts");
  return n.startsWith("/") && !n.startsWith("//") && !n.startsWith("/login") ? n : "/posts";
});

const opts = ref<AuthOptions | null>(null);
const method = ref<"password" | "link" | "phone">("password");
const email = ref("");
const password = ref("");
const name = ref("");
const workspace = ref("");
const phone = ref("");
const code = ref("");
const codeSent = ref(false);
const busy = ref(false);
const error = ref("");
const done = ref("");

const appName = computed(() => opts.value?.app_name ?? "Social Studio");

function fail(e: unknown) {
  error.value = (e as Error).message;
}

async function go(s: Session) {
  useSession(s);
  await router.replace(next.value);
}

async function run(fn: () => Promise<void>) {
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}

const login = () => run(async () => go(await api.auth.login(email.value, password.value)));
const signup = () => run(async () => go(await api.auth.signup({
  email: email.value, password: password.value, name: name.value, workspace: workspace.value,
  timezone: browserTimeZone, locale: locale.value,
})));
const sendLink = () => run(async () => {
  await api.auth.magicLink(email.value);
  done.value = t("If there's an account for {email}, a sign-in link is on its way. It works once, for 15 minutes.", { email: email.value });
});
const sendCode = () => run(async () => {
  await api.auth.phoneStart(phone.value, locale.value);
  codeSent.value = true;
});
const checkCode = () => run(async () => go(await api.auth.phoneVerify({
  phone: phone.value, code: code.value, name: name.value, timezone: browserTimeZone, locale: locale.value,
})));
const forgot = () => run(async () => {
  await api.auth.forgot(email.value);
  done.value = t("If there's an account for {email}, we've sent a link to choose a new password.", { email: email.value });
});
const reset = () => run(async () => go(await api.auth.reset(String(route.query.token ?? ""), password.value)));
const google = () => run(async () => {
  window.location.href = (await api.auth.googleStart(next.value)).authorize_url;
});

const GOOGLE_ERRORS: Record<string, string> = {
  cancelled: "Google sign-in was cancelled.",
  expired: "The sign-in took too long. Try again.",
  google_failed: "Google didn't confirm the sign-in. Try again.",
  no_email: "Your Google account has no verified email.",
  signup_closed: "Sign-up is by invitation only.",
  disabled: "This account is disabled.",
};

onMounted(async () => {
  api.auth.options().then((o) => (opts.value = o)).catch(() => {});
  const token = String(route.query.token ?? "");
  if (page.value === "verify") {
    await run(async () => {
      await api.auth.verifyEmail(token);
      done.value = t("Your email is confirmed.");
    });
  } else if (page.value === "magic") {
    await run(async () => go(await api.auth.magicVerify(token)));
  } else if (page.value === "google") {
    const err = String(route.query.error ?? "");
    if (err) error.value = t(GOOGLE_ERRORS[err] ?? "Google sign-in failed.");
    else await run(async () => {
      useSession(await api.auth.handoff(String(route.query.code ?? "")));
      await router.replace(String(route.query.next ?? "/posts"));
    });
  }
});
</script>

<template>
  <div class="auth">
    <div class="card box stack">
      <div class="brand"><span class="mark" aria-hidden="true" /> <b>{{ appName }}</b>
        <span class="spacer" />
        <button class="btn ghost sm" type="button" @click="setLocale(locale === 'ar' ? 'en' : 'ar')">{{ locale === "ar" ? "English" : "العربية" }}</button>
      </div>

      <!-- sign in -->
      <template v-if="page === 'login'">
        <h1>{{ $t("Sign in") }}</h1>
        <button v-if="opts?.google" class="btn wide" type="button" :disabled="busy" @click="google">
          <span class="g" aria-hidden="true">G</span> {{ $t("Continue with Google") }}
        </button>
        <div class="seg" role="tablist">
          <button type="button" :class="{ on: method === 'password' }" @click="method = 'password'; done = ''; error = ''">{{ $t("Password") }}</button>
          <button type="button" :class="{ on: method === 'link' }" @click="method = 'link'; done = ''; error = ''">{{ $t("Email link") }}</button>
          <button v-if="opts?.phone !== false" type="button" :class="{ on: method === 'phone' }" @click="method = 'phone'; done = ''; error = ''">{{ $t("Phone") }}</button>
        </div>
        <form v-if="method === 'password'" class="stack" @submit.prevent="login">
          <label class="field"><span>{{ $t("Email") }}</span><input v-model="email" class="input" type="email" autocomplete="email" dir="ltr" required /></label>
          <label class="field"><span>{{ $t("Password") }}</span><input v-model="password" class="input" type="password" autocomplete="current-password" required /></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Sign in") }}</button>
          <RouterLink class="small" :to="{ name: 'forgot' }">{{ $t("Forgot your password?") }}</RouterLink>
        </form>
        <form v-else-if="method === 'link'" class="stack" @submit.prevent="sendLink">
          <label class="field"><span>{{ $t("Email") }}</span><input v-model="email" class="input" type="email" autocomplete="email" dir="ltr" required /></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Email me a sign-in link") }}</button>
        </form>
        <form v-else class="stack" @submit.prevent="codeSent ? checkCode() : sendCode()">
          <label class="field"><span>{{ $t("Mobile number") }}</span>
            <input v-model="phone" class="input" type="tel" autocomplete="tel" dir="ltr" placeholder="+961 71 123 456" required :disabled="codeSent" />
          </label>
          <template v-if="codeSent">
            <p class="hint">{{ $t("We sent a 6-digit code to {phone}.", { phone: "\u2066" + phone + "\u2069" }) }}</p>
            <label class="field"><span>{{ $t("Code") }}</span>
              <input v-model="code" class="input code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" dir="ltr" required />
            </label>
            <label class="field"><span>{{ $t("Your name (new accounts)") }}</span><input v-model="name" class="input" autocomplete="name" dir="auto" /></label>
            <button class="btn primary wide" :disabled="busy">{{ $t("Continue") }}</button>
            <button class="btn ghost sm" type="button" @click="codeSent = false; code = ''">{{ $t("Use another number") }}</button>
          </template>
          <button v-else class="btn primary wide" :disabled="busy">{{ $t("Send me a code") }}</button>
        </form>
        <details v-if="devMode" class="small">
          <summary>{{ $t("Developer: paste a token") }}</summary>
          <form class="stack" @submit.prevent="useDevToken">
            <textarea v-model="pasted" class="input" rows="3" placeholder="eyJhbGciOi…" dir="ltr" />
            <span class="hint"><code>python manage.py dev_token</code></span>
            <button class="btn sm" :disabled="!pasted.trim()">{{ $t("Continue") }}</button>
          </form>
        </details>
        <p v-if="opts?.signup !== false" class="small center">{{ $t("New here?") }} <RouterLink :to="{ name: 'signup', query: route.query }">{{ $t("Create an account") }}</RouterLink></p>
      </template>

      <!-- sign up -->
      <template v-else-if="page === 'signup'">
        <h1>{{ $t("Create your account") }}</h1>
        <p class="muted small">{{ $t("Free for {n} days. No card needed.", { n: 14 }) }}</p>
        <button v-if="opts?.google" class="btn wide" type="button" :disabled="busy" @click="google">
          <span class="g" aria-hidden="true">G</span> {{ $t("Sign up with Google") }}
        </button>
        <form class="stack" @submit.prevent="signup">
          <label class="field"><span>{{ $t("Your name") }}</span><input v-model="name" class="input" autocomplete="name" dir="auto" required /></label>
          <label class="field"><span>{{ $t("Business name") }}</span><input v-model="workspace" class="input" autocomplete="organization" dir="auto" maxlength="200" /></label>
          <label class="field"><span>{{ $t("Email") }}</span><input v-model="email" class="input" type="email" autocomplete="email" dir="ltr" required /></label>
          <label class="field"><span>{{ $t("Password") }}</span><input v-model="password" class="input" type="password" autocomplete="new-password" minlength="10" required />
            <span class="hint">{{ $t("At least 10 characters.") }}</span></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Create account") }}</button>
          <p class="small muted">{{ $t("By creating an account you agree to the") }}
            <RouterLink :to="{ name: 'terms' }" target="_blank">{{ $t("Terms") }}</RouterLink> {{ $t("and the") }}
            <RouterLink :to="{ name: 'privacy' }" target="_blank">{{ $t("Privacy policy") }}</RouterLink>.</p>
        </form>
        <p class="small center">{{ $t("Prefer your phone?") }} <RouterLink :to="{ name: 'login' }" @click="method = 'phone'">{{ $t("Sign up with a code") }}</RouterLink></p>
        <p class="small center">{{ $t("Have an account?") }} <RouterLink :to="{ name: 'login', query: route.query }">{{ $t("Sign in") }}</RouterLink></p>
      </template>

      <!-- forgot / reset -->
      <template v-else-if="page === 'forgot'">
        <h1>{{ $t("Forgot your password?") }}</h1>
        <form v-if="!done" class="stack" @submit.prevent="forgot">
          <label class="field"><span>{{ $t("Email") }}</span><input v-model="email" class="input" type="email" dir="ltr" required /></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Send me a link") }}</button>
        </form>
        <RouterLink class="small" :to="{ name: 'login' }">{{ $t("Back to sign in") }}</RouterLink>
      </template>
      <template v-else-if="page === 'reset'">
        <h1>{{ $t("Choose a new password") }}</h1>
        <form class="stack" @submit.prevent="reset">
          <label class="field"><span>{{ $t("New password") }}</span><input v-model="password" class="input" type="password" autocomplete="new-password" minlength="10" required />
            <span class="hint">{{ $t("At least 10 characters.") }}</span></label>
          <button class="btn primary wide" :disabled="busy">{{ $t("Save and sign in") }}</button>
        </form>
      </template>

      <!-- link landings -->
      <template v-else>
        <h1>{{ page === "verify" ? $t("Confirm your email") : $t("Signing you in…") }}</h1>
        <p v-if="busy" class="muted">{{ $t("Loading…") }}</p>
        <RouterLink v-if="done || error" class="btn primary" :to="{ name: done && page === 'verify' ? 'posts' : 'login' }">
          {{ done && page === "verify" ? $t("Continue") : $t("Back to sign in") }}</RouterLink>
      </template>

      <p v-if="done" class="ok" role="status">{{ done }}</p>
      <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.auth { min-height: 100vh; display: grid; place-items: center; padding: 24px 16px; }
.box { width: min(420px, 100%); padding: 28px; gap: 14px; }
.brand { display: flex; align-items: center; gap: 8px; }
.mark { width: 22px; height: 22px; border-radius: 6px; background: var(--primary); display: inline-block; }
.spacer { flex: 1; }
h1 { margin: 4px 0 0; font-size: 22px; }
.wide { width: 100%; justify-content: center; }
.g { font-weight: 800; color: #4285f4; }
.seg { display: flex; padding: 3px; background: #eceef1; border-radius: 8px; }
.seg button { flex: 1; border: 0; background: transparent; padding: 7px 8px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.seg button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }
.code { letter-spacing: 6px; font-size: 20px; text-align: center; }
.center { text-align: center; }
.small { font-size: 13px; }
.ok { color: var(--good); font-size: 14px; }
</style>
