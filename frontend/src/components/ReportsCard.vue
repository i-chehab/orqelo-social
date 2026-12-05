<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, type MonthlyReport } from "../api";
import { locale, t } from "../i18n";
import { serverConfig } from "../lib/config";
import { toast } from "../lib/toast";

const reports = ref<MonthlyReport[] | null>(null);
const now = new Date();
const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
const lastMonth = (() => {
  const d = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
})();
const month = ref(lastMonth);
const language = ref<"en" | "ar">(locale.value === "ar" ? "ar" : "en");
const busy = ref(false);

function monthLabel(iso: string) {
  const [y, m] = iso.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString(locale.value === "ar" ? "ar" : undefined, { month: "long", year: "numeric" });
}

async function load() {
  try {
    reports.value = await api.reports.list();
  } catch {
    reports.value = [];
  }
}

async function create() {
  busy.value = true;
  try {
    const r = await api.reports.create(month.value, language.value);
    reports.value = [r, ...(reports.value ?? [])];
    toast(t("Report ready."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

async function get(r: MonthlyReport) {
  try {
    const { blob, filename } = await api.reports.download(r.id);
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement("a"), { href: url, download: filename });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

async function remove(r: MonthlyReport) {
  try {
    await api.reports.remove(r.id);
    reports.value = reports.value!.filter((x) => x.id !== r.id);
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

async function setAuto(e: Event) {
  const lang = (e.target as HTMLSelectElement).value as "" | "en" | "ar";
  try {
    serverConfig.value = await api.updateConfig({ monthly_report_language: lang });
    toast(lang ? t("A report will be made on the 1st of each month.") : t("Monthly reports turned off."), "good");
  } catch (err) {
    toast((err as Error).message, "bad");
  }
}

onMounted(load);
</script>

<template>
  <section class="card block stack">
    <div>
      <h2>{{ $t("Monthly reports (PDF)") }}</h2>
      <p class="muted small">{{ $t("A one-page summary of a month to share with your team or client: posts, numbers, comparison with the month before, best posts, times and hashtags.") }}</p>
    </div>
    <form class="row wrap" @submit.prevent="create">
      <label class="field"><span>{{ $t("Month") }}</span><input v-model="month" type="month" class="input" :max="thisMonth" required /></label>
      <label class="field"><span>{{ $t("Language") }}</span>
        <select v-model="language" class="input"><option value="en">English</option><option value="ar">العربية</option></select>
      </label>
      <button class="btn primary" type="submit" :disabled="busy">{{ busy ? $t("Making…") : $t("Make report") }}</button>
    </form>
    <label v-if="serverConfig" class="field auto">
      <span>{{ $t("Make one automatically on the 1st of each month") }}</span>
      <select class="input" :value="serverConfig.monthly_report_language" :disabled="!serverConfig.can_approve" @change="setAuto">
        <option value="">{{ $t("Off") }}</option><option value="en">English</option><option value="ar">العربية</option>
      </select>
    </label>
    <p v-if="reports === null" class="muted">{{ $t("Loading…") }}</p>
    <ul v-else-if="reports.length" class="list">
      <li v-for="r in reports" :key="r.id" class="row">
        <b>{{ monthLabel(r.month) }}</b>
        <span class="muted small">{{ r.language === "ar" ? "العربية" : "English" }} · {{ Math.max(1, Math.round(r.size_bytes / 1024)) }} KB · {{ r.created_by ? $t("made by hand") : $t("automatic") }}</span>
        <span class="spacer" />
        <button class="btn sm" @click="get(r)">{{ $t("Download") }}</button>
        <button class="btn ghost sm danger" @click="remove(r)">{{ $t("Delete") }}</button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.wrap { flex-wrap: wrap; align-items: flex-end; gap: 10px; }
.wrap .field { min-width: 160px; }
.auto select { max-width: 200px; }
.list { list-style: none; margin: 0; padding: 0; }
.list li { padding: 8px 0; border-top: 1px solid var(--line); gap: 10px; }
</style>
