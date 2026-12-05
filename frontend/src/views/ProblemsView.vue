<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type ErrorKind, type Problem, type Problems } from "../api";
import { t } from "../i18n";
import { fmtDateTime } from "../lib/dates";
import { FORMAT_LABELS } from "../lib/platforms";
import { KIND_INFO, KIND_ORDER } from "../lib/problems";
import { toast } from "../lib/toast";
import PlatformLabel from "../components/PlatformLabel.vue";

const data = ref<Problems | null>(null);
const error = ref("");
const busy = ref<number | null>(null);
const DAYS = 30;

const groups = computed(() => KIND_ORDER
  .map((kind) => ({ kind, items: (data.value?.items ?? []).filter((p) => p.kind === kind) }))
  .filter((g) => g.items.length));

async function load() {
  error.value = "";
  try {
    data.value = await api.problems(DAYS);
  } catch (e) {
    error.value = (e as Error).message;
  }
}

async function retry(p: Problem) {
  if (p.kind === "uncertain" && !confirm(t("Is the post missing on the platform? Retrying when it's already there posts it twice."))) return;
  busy.value = p.target_id;
  try {
    await api.posts.retry(p.post_id, [p.target_id]);
    toast(t("Sending again."), "good");
    data.value = { ...data.value!, items: data.value!.items.filter((x) => x.target_id !== p.target_id) };
  } catch (e) {
    toast((e as Error).message, "bad", 8000);
  } finally {
    busy.value = null;
  }
}

const canRetry = (p: Problem) => p.kind !== "account" || p.account_status === "active";
const info = (k: ErrorKind) => KIND_INFO[k];
onMounted(load);
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Problems") }}</h1>
        <p>{{ $t("Posts that didn't go out in the last {n} days, why, and how to fix them.", { n: DAYS }) }}</p>
      </div>
    </div>
    <p v-if="error" class="error-text">{{ error }}</p>
    <p v-else-if="!data" class="muted">{{ $t("Loading…") }}</p>
    <section v-else-if="!groups.length" class="card block empty-ok">
      <h2>{{ $t("Nothing to fix") }}</h2>
      <p class="muted">{{ $t("Every post in the last {n} days went out, or was retried.", { n: DAYS }) }}</p>
    </section>
    <section v-for="g in groups" v-else :key="g.kind" class="card block stack" :class="'k-' + g.kind">
      <div>
        <h2>{{ $t(info(g.kind).title) }} <span class="count">{{ g.items.length }}</span></h2>
        <p class="muted">{{ $t(info(g.kind).why) }}</p>
        <p class="fix"><b>{{ $t("Fix:") }}</b> {{ $t(info(g.kind).fix) }}</p>
      </div>
      <ul class="items">
        <li v-for="p in g.items" :key="p.target_id">
          <div class="who">
            <PlatformLabel :platform="p.platform" :name="p.account_name" />
            <small class="muted">{{ fmtDateTime(p.failed_at) }} · {{ $t(FORMAT_LABELS[p.format]) }}</small>
          </div>
          <RouterLink class="cap" :to="{ name: 'posts', query: { open: String(p.post_id) } }" dir="auto">{{ p.caption_preview || $t(FORMAT_LABELS[p.format]) }}</RouterLink>
          <p class="said"><span class="muted">{{ $t("Message:") }}</span> <bdi dir="ltr">{{ p.error }}</bdi></p>
          <div class="row">
            <RouterLink v-if="p.kind === 'account' && p.account_status !== 'active'" class="btn sm primary" to="/accounts">{{ $t("Reconnect") }}</RouterLink>
            <RouterLink v-if="p.kind === 'content'" class="btn sm" :to="{ name: 'edit', params: { id: String(p.post_id) } }">{{ $t("Edit post") }}</RouterLink>
            <button v-if="canRetry(p)" class="btn sm" :class="{ primary: p.kind !== 'content' && p.kind !== 'uncertain' }" :disabled="busy === p.target_id" @click="retry(p)">{{ $t("Retry") }}</button>
          </div>
        </li>
      </ul>
    </section>
    <p v-if="data?.truncated" class="hint">{{ $t("Showing the latest 200.") }}</p>
  </main>
</template>

<style scoped>
h2 { display: flex; align-items: center; gap: 8px; }
section.card { padding-inline-start: 18px; }
section.card + section.card { margin-top: 14px; }
.count { font-size: 12px; background: var(--bad-soft); color: var(--bad); border-radius: 999px; padding: 1px 8px; }
.fix { margin: 4px 0 0; }
.k-account { border-inline-start: 4px solid var(--warn); }
.k-content, .k-internal { border-inline-start: 4px solid var(--bad); }
.k-uncertain, .k-gave_up { border-inline-start: 4px solid var(--warn); }
.items { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.items li { border-top: 1px solid var(--line); padding: 12px 0; display: grid; gap: 4px; }
.who { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.cap { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }
.said { margin: 0; font-size: 13px; color: var(--ink-2); overflow-wrap: anywhere; }
.empty-ok h2 { color: var(--good); }
</style>
