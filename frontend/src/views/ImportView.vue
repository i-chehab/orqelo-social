<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, type ImportResult, type SocialAccount } from "../api";
import { csvTemplate } from "../lib/csv";
import { fmtDateTime } from "../lib/dates";
import { toast } from "../lib/toast";

const router = useRouter();
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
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
    result.value = await api.bulkImport(file.value, tz, false);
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
    result.value = await api.bulkImport(file.value, tz, true);
    toast(`Scheduled ${result.value.valid} post${result.value.valid === 1 ? "" : "s"}.`, "good");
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
        <h1>Import posts from CSV</h1>
        <p>Schedule many posts at once. Nothing is saved until you confirm.</p>
      </div>
    </div>

    <section class="card block stack">
      <h2>1. Prepare the file</h2>
      <ul class="help">
        <li><b>scheduled_at</b>: date and time in your time zone ({{ tz }}), e.g. <code>2026-12-20 18:30</code></li>
        <li><b>accounts</b>: account names separated by <code>|</code>. If two accounts share a name, write <code>platform:name</code></li>
        <li><b>caption</b>, <b>format</b> (feed, carousel, reel, story; default feed)</li>
        <li><b>media</b>: file names from your <RouterLink to="/media">media library</RouterLink>, separated by <code>|</code>. Upload the files there first</li>
      </ul>
      <div><button class="btn sm" @click="downloadTemplate">Download a template</button></div>
    </section>

    <section class="card block stack">
      <h2>2. Upload and check</h2>
      <label class="pick">
        <input type="file" accept=".csv,text/csv" @change="onPick" />
      </label>
      <p v-if="busy" class="muted">Checking…</p>

      <template v-if="result">
        <p class="summary">
          <b class="good">{{ result.valid }} ready</b>
          <span v-if="result.invalid"> · <b class="bad">{{ result.invalid }} with problems</b> (they'll be skipped)</span>
        </p>
        <table class="tbl">
          <thead><tr><th>Row</th><th>When</th><th>Caption</th><th>Accounts</th><th>Status</th></tr></thead>
          <tbody>
            <tr v-for="r in result.rows" :key="r.row" :class="{ badrow: !r.ok }">
              <td>{{ r.row }}</td>
              <td class="nowrap">{{ r.scheduled_at ? fmtDateTime(r.scheduled_at) : "—" }}</td>
              <td class="cap" dir="auto">{{ r.caption || "—" }}</td>
              <td>{{ r.accounts ?? "—" }}</td>
              <td>
                <span v-if="r.ok" class="good">{{ result.committed ? "Scheduled" : "Ready" }}</span>
                <span v-else class="bad">{{ r.error }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div class="row">
          <button v-if="!result.committed" class="btn primary" :disabled="!canImport || busy" @click="commit">
            Schedule {{ result.valid }} post{{ result.valid === 1 ? "" : "s" }}
          </button>
          <button v-else class="btn primary" @click="router.push({ name: 'posts' })">Go to posts</button>
          <button v-if="!result.committed" class="btn" :disabled="busy" @click="preview">Check again</button>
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
