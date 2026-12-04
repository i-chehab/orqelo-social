<script setup lang="ts">
import { timeZone } from "../lib/tz";
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, type ImportResult, type SocialAccount } from "../api";
import { csvTemplate } from "../lib/csv";
import { fmtDateTime } from "../lib/dates";
import { tn } from "../i18n";
import { toast } from "../lib/toast";

const router = useRouter();
const tz = timeZone; // business time zone (falls back to the browser's)
const file = ref<File | null>(null);
const result = ref<ImportResult | null>(null);
const busy = ref(false);
const accounts = ref<SocialAccount[]>([]);
const firstMediaName = ref("");

const canImport = computed(() => !!file.value && !!result.value && !result.value.committed && result.value.valid > 0);

onMounted(async () => {
  try {
    accounts.value = (await api.accounts.list()).results;
    const media = await api.media.list({ kind: "image", page_size: 1 });
    firstMediaName.value = media.results[0]?.original_name || "";
  } catch {
    /* the template still works without examples */
  }
});

function downloadTemplate() {
  const a = accounts.value[0];
  const account = a ? `${a.platform}:${a.display_name || a.external_id}` : "instagram:your.account";
  const d = new Date(Date.now() + 3 * 86_400_000);
  const when = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} 18:30`;
  const blob = new Blob([csvTemplate(account, firstMediaName.value || "photo.jpg", when)], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "orqelo-social-import.csv";
  link.click();
  URL.revokeObjectURL(url);
}

function onPick(e: Event) {
  file.value = (e.target as HTMLInputElement).files?.[0] ?? null;
  result.value = null;
  if (file.value) preview();
}

async function preview() {
  if (!file.value) return;
  busy.value = true;
  try {
    result.value = await api.bulkImport(file.value, tz.value, false);
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

async function commit() {
  if (!file.value) return;
  busy.value = true;
  try {
    result.value = await api.bulkImport(file.value, tz.value, true);
    toast(tn(result.value.valid, "Scheduled {n} post.", "Scheduled {n} posts."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Import posts from CSV") }}</h1>
        <p>{{ $t("Schedule many posts at once. Nothing is saved until you confirm.") }}</p>
      </div>
    </div>

    <section class="card block stack">
      <h2>{{ $t("1. Prepare the file") }}</h2>
      <ul class="help">
        <li><b>scheduled_at</b>: {{ $t("date and time in your time zone ({tz}), e.g.", { tz }) }} <code>2026-12-20 18:30</code></li>
        <li><b>accounts</b>: {{ $t("account names separated by") }} <code>|</code>. {{ $t("If two accounts share a name, write") }} <code>platform:name</code></li>
        <li><b>caption</b>, <b>format</b> ({{ $t("feed, carousel, reel, story; default feed") }})</li>
        <li><b>media</b>: {{ $t("file names from your media library, separated by") }} <code>|</code>. <RouterLink to="/media">{{ $t("Upload the files there first") }}</RouterLink></li>
      </ul>
      <div><button class="btn sm" @click="downloadTemplate">{{ $t("Download a template") }}</button></div>
    </section>

    <section class="card block stack">
      <h2>{{ $t("2. Upload and check") }}</h2>
      <label class="pick">
        <input type="file" accept=".csv,text/csv" @change="onPick" />
      </label>
      <p v-if="busy" class="muted">{{ $t("Checking…") }}</p>

      <template v-if="result">
        <p class="summary">
          <b class="good">{{ $t("{n} ready", { n: result.valid }) }}</b>
          <span v-if="result.invalid"> · <b class="bad">{{ $t("{n} with problems", { n: result.invalid }) }}</b> {{ $t("(they'll be skipped)") }}</span>
        </p>
        <table class="tbl">
          <thead><tr><th>{{ $t("Row") }}</th><th>{{ $t("When") }}</th><th>{{ $t("Caption") }}</th><th>{{ $t("Accounts") }}</th><th>{{ $t("Status") }}</th></tr></thead>
          <tbody>
            <tr v-for="r in result.rows" :key="r.row" :class="{ badrow: !r.ok }">
              <td>{{ r.row }}</td>
              <td class="nowrap">{{ r.scheduled_at ? fmtDateTime(r.scheduled_at) : "—" }}</td>
              <td class="cap" dir="auto">{{ r.caption || "—" }}</td>
              <td>{{ r.accounts ?? "—" }}</td>
              <td>
                <span v-if="r.ok" class="good">{{ result.committed ? $t("Scheduled") : $t("Ready") }}</span>
                <span v-else class="bad">{{ r.error }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div class="row">
          <button v-if="!result.committed" class="btn primary" :disabled="!canImport || busy" @click="commit">
            {{ $tn(result.valid, "Schedule {n} post", "Schedule {n} posts") }}
          </button>
          <button v-else class="btn primary" @click="router.push({ name: 'posts' })">{{ $t("Go to posts") }}</button>
          <button v-if="!result.committed" class="btn" :disabled="busy" @click="preview">{{ $t("Check again") }}</button>
        </div>
      </template>
    </section>
  </main>
</template>

<style scoped>
.block { padding: 18px; margin-bottom: 16px; }
.help { margin: 0; padding-inline-start: 18px; display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ink-2); }
code { background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 12px; }
.summary { font-size: 14px; }
.good { color: var(--good); }
.bad { color: var(--bad); }
.tbl { width: 100%; border-collapse: collapse; font-size: 13px; }
.tbl th { text-align: start; color: var(--muted); font-weight: 600; padding: 8px; border-bottom: 1px solid var(--line); }
.tbl td { padding: 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
.badrow { background: #fffafa; }
.cap { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.nowrap { white-space: nowrap; }
</style>
