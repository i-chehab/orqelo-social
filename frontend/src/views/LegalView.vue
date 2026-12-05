<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { api, type AuthOptions } from "../api";
import { locale, setLocale } from "../i18n";
import { fill, PRIVACY, TERMS } from "../lib/legal";

const route = useRoute();
const opts = ref<AuthOptions | null>(null);
onMounted(() => api.auth.options().then((o) => (opts.value = o)).catch(() => {}));
const doc = computed(() => (route.name === "terms" ? TERMS : PRIVACY)[locale.value === "ar" ? "ar" : "en"]);
const vars = computed(() => ({
  app: opts.value?.app_name ?? "Social Studio",
  company: opts.value?.legal_name || "[company name]",
  email: opts.value?.contact_email || "[contact email]",
  country: opts.value?.legal_country || "[country]",
}));
/** Text and links, with a sentence's final full stop kept out of the link. */
const linkify = (s: string) => s.split(/(https?:\/\/[^\s)]*[^\s).,])/g);
</script>

<template>
  <div class="legal">
    <header class="bar">
      <RouterLink to="/" class="brand"><span class="mark" aria-hidden="true" /> {{ vars.app }}</RouterLink>
      <span class="spacer" />
      <button class="btn ghost sm" @click="setLocale(locale === 'ar' ? 'en' : 'ar')">{{ locale === "ar" ? "English" : "العربية" }}</button>
    </header>
    <article class="card doc">
      <h1>{{ doc.title }}</h1>
      <p class="muted small">{{ $t("Last updated {date}", { date: doc.updated }) }}</p>
      <section v-for="s in doc.sections" :key="s.h">
        <h2>{{ s.h }}</h2>
        <p v-for="(para, i) in s.p" :key="i">
          <template v-for="(part, j) in linkify(fill(para, vars))" :key="j">
            <a v-if="/^https?:/.test(part)" :href="part" target="_blank" rel="noopener" dir="ltr">{{ part }}</a><template v-else>{{ part }}</template>
          </template>
        </p>
      </section>
    </article>
    <footer class="foot">
      <RouterLink :to="{ name: 'privacy' }">{{ $t("Privacy") }}</RouterLink>
      <RouterLink :to="{ name: 'terms' }">{{ $t("Terms") }}</RouterLink>
    </footer>
  </div>
</template>

<style scoped>
.legal { max-width: 820px; margin: 0 auto; padding: 16px; }
.bar { display: flex; align-items: center; gap: 8px; padding: 8px 0 16px; }
.brand { display: flex; align-items: center; gap: 8px; font-weight: 700; color: var(--ink); text-decoration: none; }
.mark { width: 22px; height: 22px; border-radius: 6px; background: var(--primary); display: inline-block; }
.spacer { flex: 1; }
.doc { padding: 28px; line-height: 1.7; }
.doc h1 { margin: 0 0 4px; font-size: 26px; }
.doc h2 { font-size: 17px; margin: 22px 0 6px; }
.doc p { margin: 0 0 8px; }
.foot { display: flex; gap: 16px; justify-content: center; padding: 20px; font-size: 13px; }
.small { font-size: 13px; }
</style>
