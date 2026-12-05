<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { ApiError, api, type WorkspaceExport } from "../api";
import { t } from "../i18n";
import { fmtDateTime } from "../lib/dates";
import { serverConfig } from "../lib/config";
import { toast } from "../lib/toast";

const list = ref<WorkspaceExport[] | null>(null);
const withMedia = ref(true);
const busy = ref(false);
let timer: number | undefined;

const STATUS: Record<WorkspaceExport["status"], string> = {
  pending: "Waiting to start", running: "Being made…", ready: "Ready", failed: "Failed", expired: "Expired",
};

async function load() {
  try {
    list.value = await api.exports.list();
  } catch {
    list.value = list.value ?? [];
  }
  window.clearTimeout(timer);
  if (list.value?.some((e) => e.status === "pending" || e.status === "running")) timer = window.setTimeout(load, 5000);
}

async function start() {
  busy.value = true;
  try {
    await api.exports.start(withMedia.value);
    toast(t("Making the export. It can take a while with many files; you can leave this page."), "good", 7000);
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) toast(t("An export is already being made."), "info");
    else toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
    load();
  }
}

async function download(e: WorkspaceExport) {
  try {
    window.location.href = (await api.exports.link(e.id)).url;
  } catch (err) {
    toast((err as Error).message, "bad");
  }
}

const size = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
onMounted(load);
onBeforeUnmount(() => window.clearTimeout(timer));
</script>

<template>
  <section id="export" class="card block stack">
    <div>
      <h2>{{ $t("Export the workspace") }}</h2>
      <p class="muted small">{{ $t("One zip with your posts, accounts (no passwords or tokens), activity, reports, link-in-bio page and, if you want, every media file. The download link works for 7 days.") }}</p>
    </div>
    <div v-if="serverConfig?.can_approve" class="row">
      <label class="check"><input v-model="withMedia" type="checkbox" /> {{ $t("Include media files") }}</label>
      <button class="btn primary sm" :disabled="busy" @click="start">{{ $t("Export") }}</button>
    </div>
    <p v-else class="hint">{{ $t("Only approvers can export the workspace.") }}</p>
    <ul v-if="list?.length" class="exports">
      <li v-for="e in list" :key="e.id">
        <span class="when">{{ fmtDateTime(e.created_at) }}</span>
        <span class="muted small">{{ e.include_media ? $t("with media") : $t("without media") }}</span>
        <span class="st" :class="e.status">{{ $t(STATUS[e.status]) }}<template v-if="e.status === 'ready'"> · <bdi dir="ltr">{{ size(e.size_bytes) }}</bdi></template></span>
        <span class="spacer" />
        <button v-if="e.status === 'ready'" class="btn sm" @click="download(e)">{{ $t("Download") }}</button>
        <small v-if="e.status === 'failed'" class="error-text" :title="e.error">{{ e.error.slice(0, 80) }}</small>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.check { display: flex; align-items: center; gap: 6px; }
.exports { list-style: none; margin: 0; padding: 0; }
.exports li { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
.when { font-weight: 550; font-size: 13px; }
.st { font-size: 13px; }
.st.ready { color: var(--good); }
.st.failed { color: var(--bad); }
.st.pending, .st.running { color: var(--warn); }
.spacer { flex: 1; }
</style>
