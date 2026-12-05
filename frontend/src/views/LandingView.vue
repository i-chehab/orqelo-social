<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type AuthOptions, type BillingPlan } from "../api";
import { locale, setLocale, t } from "../i18n";
import { PLATFORMS } from "../lib/platforms";

const opts = ref<AuthOptions | null>(null);
onMounted(() => api.auth.options().then((o) => (opts.value = o)).catch(() => {}));
const app = computed(() => opts.value?.app_name ?? "Social Studio");
const plans = computed<BillingPlan[]>(() => opts.value?.plans ?? []);
const FEATURES: [string, string][] = [
  ["One calendar for every account", "Instagram, Facebook, TikTok, YouTube, LinkedIn and X. Write once, adjust per platform, schedule, done."],
  ["Arabic and English, properly", "The whole app works right-to-left, captions in both languages, and AI captions in Arabic, English or both."],
  ["Plan around the season", "Ramadan, Eid, national days and shopping days on your calendar, and a Best time button from your own results."],
  ["Work as a team", "Invite people with roles, ask for approval before posts go out, and see who did what."],
  ["Know what worked", "Views, likes and comments per post, best posts per platform, hashtags that worked, and a monthly PDF report."],
  ["Checked before it fails", "Each platform's rules are checked while you write, and if a post still fails you're told why and how to fix it."],
];
const price = (p: BillingPlan) =>
  new Intl.NumberFormat("en", { style: "currency", currency: p.currency, maximumFractionDigits: 0 })
    .format(Number(p.price_monthly));
const LIMITS: [string, string][] = [["accounts", "connected accounts"], ["posts_per_month", "posts a month"], ["seats", "people"]];
</script>

<template>
  <div class="land">
    <header class="bar">
      <span class="brand"><span class="mark" aria-hidden="true" /> {{ app }}</span>
      <span class="spacer" />
      <button class="btn ghost sm" @click="setLocale(locale === 'ar' ? 'en' : 'ar')">{{ locale === "ar" ? "English" : "العربية" }}</button>
      <RouterLink class="btn ghost sm" :to="{ name: 'login' }">{{ $t("Sign in") }}</RouterLink>
      <RouterLink v-if="opts?.signup !== false" class="btn primary sm" :to="{ name: 'signup' }">{{ $t("Start free") }}</RouterLink>
    </header>

    <section class="hero">
      <h1>{{ $t("Plan and post to all your social accounts, in Arabic and English.") }}</h1>
      <p class="lead">{{ $t("{app} is the social media scheduler built for businesses in the region: one calendar, every platform, your team, and the seasons that matter here.", { app }) }}</p>
      <div class="cta">
        <RouterLink v-if="opts?.signup !== false" class="btn primary" :to="{ name: 'signup' }">{{ $t("Try it free for {n} days", { n: opts?.trial_days ?? 14 }) }}</RouterLink>
        <RouterLink class="btn" :to="{ name: 'login' }">{{ $t("Sign in") }}</RouterLink>
      </div>
      <div class="platforms">
        <span v-for="(p, k) in PLATFORMS" :key="k" class="chip"><span class="dot" :style="{ background: p.color }" />{{ $t(p.label) }}</span>
      </div>
    </section>

    <section class="features">
      <div v-for="[h, p] in FEATURES" :key="h" class="card feat">
        <h3>{{ $t(h) }}</h3>
        <p>{{ $t(p) }}</p>
      </div>
    </section>

    <section v-if="plans.length" class="pricing">
      <h2>{{ $t("Simple plans") }}</h2>
      <p class="muted">{{ $t("Start with a free trial of every feature, then keep the free plan or choose one. No card needed.") }}</p>
      <div class="plans">
        <div v-for="p in plans" :key="p.code" class="card plan" :class="{ pick: p.code === 'pro' }">
          <h3>{{ locale === "ar" && p.name_ar ? p.name_ar : p.name }}</h3>
          <p class="price"><bdi>{{ price(p) }}</bdi> <span v-if="!p.free" class="muted small">{{ $t("/ month") }}</span></p>
          <ul>
            <li v-for="[k, label] in LIMITS" :key="k"><b>{{ (p.limits as Record<string, number>)[k] ?? t("Unlimited") }}</b>
              {{ k === "seats" && p.limits.seats === 1 ? $t("person") : $t(label) }}</li>
          </ul>
        </div>
      </div>
    </section>

    <footer class="foot">
      <span class="muted">© {{ new Date().getFullYear() }} {{ opts?.legal_name || app }}</span>
      <RouterLink :to="{ name: 'privacy' }">{{ $t("Privacy") }}</RouterLink>
      <RouterLink :to="{ name: 'terms' }">{{ $t("Terms") }}</RouterLink>
      <a v-if="opts?.contact_email" :href="`mailto:${opts.contact_email}`">{{ $t("Contact us") }}</a>
    </footer>
  </div>
</template>

<style scoped>
.land { max-width: 1100px; margin: 0 auto; padding: 16px; }
.bar { display: flex; align-items: center; gap: 8px; padding: 8px 0; }
.brand { display: flex; align-items: center; gap: 8px; font-weight: 700; }
.mark { width: 24px; height: 24px; border-radius: 7px; background: var(--primary); display: inline-block; }
.spacer { flex: 1; }
.hero { text-align: center; padding: 64px 0 40px; display: flex; flex-direction: column; align-items: center; gap: 18px; }
.hero h1 { font-size: clamp(28px, 4.5vw, 46px); line-height: 1.15; margin: 0; max-width: 820px; }
.lead { font-size: 18px; color: var(--ink-2); max-width: 680px; margin: 0; line-height: 1.6; }
.cta { display: flex; gap: 10px; flex-wrap: wrap; justify-content: center; }
.cta .btn { padding: 0 20px; height: 44px; font-size: 15px; }
.platforms { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: #fff; border: 1px solid var(--line); font-size: 13px; }
.dot { width: 8px; height: 8px; border-radius: 50%; }
.features { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; padding: 20px 0 40px; }
.feat { padding: 20px; }
.feat h3 { margin: 0 0 6px; font-size: 16px; }
.feat p { margin: 0; color: var(--ink-2); line-height: 1.6; font-size: 14px; }
.pricing { text-align: center; padding: 20px 0 40px; }
.pricing h2 { font-size: 26px; margin: 0 0 4px; }
.plans { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-top: 18px; text-align: start; }
.plan { padding: 20px; }
.plan.pick { outline: 2px solid var(--primary); }
.plan h3 { margin: 0; }
.price { font-size: 26px; font-weight: 700; margin: 8px 0; }
.plan ul { margin: 0; padding-inline-start: 18px; display: flex; flex-direction: column; gap: 4px; }
.foot { display: flex; gap: 16px; justify-content: center; flex-wrap: wrap; padding: 24px 0; font-size: 13px; border-top: 1px solid var(--line); }
.small { font-size: 12px; }
</style>
