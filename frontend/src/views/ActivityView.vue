<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, currentUserId, type AuditEntry, type AuditFilters, type PostActivity } from "../api";
import { actorLabel } from "../lib/activity";
import { ACTION_GROUPS, describeEntry } from "../lib/audit";
import { fmtDateTime } from "../lib/dates";
import { toast } from "../lib/toast";

const me = currentUserId();
const rows = ref<AuditEntry[] | null>(null);
const next = ref<string | null>(null);
const error = ref("");
const busy = ref(false);
const action = ref("");
const from = ref("");
const to = ref("");
const mine = ref(false);

/** Date inputs are local days; the API takes instants. "to" includes the whole day. */
function filters(): AuditFilters {
  const day = (s: string, plus = 0) => {
    const d = new Date(`${s}T00:00:00`);
    d.setDate(d.getDate() + plus);
    return d.toISOString();
  };
  return {
    action: action.value || undefined,
    actor: mine.value && me ? me : undefined,
    from: from.value ? day(from.value) : undefined,
    to: to.value ? day(to.value, 1) : undefined,
  };
}

async function load(more = false) {
  error.value = "";
  busy.value = true;
  try {
    const page = await api.activity.list({ ...filters(), before: more ? next.value ?? undefined : undefined });
    rows.value = more ? [...(rows.value ?? []), ...page.results] : page.results;
    next.value = page.next_before;
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}

async function exportCsv() {
  try {
    const { blob, filename } = await api.activity.csv(filters());
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  } catch (e) {
    toast((e as Error).message, "bad", 8000);
  }
}

const who = (e: AuditEntry) => actorLabel(e as unknown as PostActivity, me);
onMounted(() => load());
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Activity") }}</h1>
        <p>{{ $t("Who did what in this workspace, and when.") }}</p>
      </div>
      <button class="btn" @click="exportCsv">{{ $t("Export CSV") }}</button>
    </div>

    <form class="card block filters" @submit.prevent="load()">
      <label>{{ $t("Action") }}
        <select v-model="action" class="input">
          <option value="">{{ $t("Everything") }}</option>
          <optgroup v-for="g in ACTION_GROUPS" :key="g.label" :label="$t(g.label)">
            <option v-for="[v, l] in g.actions" :key="v" :value="v">{{ $t(l) }}</option>
          </optgroup>
        </select>
      </label>
      <label>{{ $t("From") }} <input v-model="from" class="input" type="date" /></label>
      <label>{{ $t("To") }} <input v-model="to" class="input" type="date" /></label>
      <label class="check"><input v-model="mine" type="checkbox" /> {{ $t("Only mine") }}</label>
      <button class="btn primary" type="submit" :disabled="busy">{{ $t("Show") }}</button>
    </form>

    <p v-if="error" class="error-text">{{ error }}</p>
    <p v-else-if="rows === null" class="muted">{{ $t("Loading…") }}</p>
    <section v-else-if="!rows.length" class="card block">
      <p class="muted">{{ $t("Nothing here for these filters.") }}</p>
    </section>
    <ul v-else class="card log">
      <li v-for="(e, i) in rows" :key="i">
        <time class="muted small">{{ fmtDateTime(e.at) }}</time>
        <div class="what">
          <b><bdi>{{ who(e) }}</bdi></b>
          <span v-for="(line, j) in describeEntry(e)" :key="j" class="line"><bdi>{{ line }}</bdi></span>
          <RouterLink v-if="e.post_id && e.action !== 'post_deleted'" class="cap small"
            :to="{ name: 'posts', query: { open: String(e.post_id) } }" dir="auto">{{ e.caption_preview || $t("Open post") }}</RouterLink>
          <span v-else-if="e.caption_preview" class="cap small muted" dir="auto">{{ e.caption_preview }}</span>
        </div>
      </li>
    </ul>
    <div v-if="next" class="more">
      <button class="btn" :disabled="busy" @click="load(true)">{{ $t("Show older") }}</button>
    </div>
  </main>
</template>

<style scoped>
.filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; margin-bottom: 16px; }
.filters label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
.filters label.check { flex-direction: row; align-items: center; padding-bottom: 8px; }
.log { list-style: none; margin: 0; padding: 0; }
.log li { display: grid; grid-template-columns: 150px 1fr; gap: 12px; padding: 12px 16px; border-bottom: 1px solid var(--line, #e5e5ea); }
.log li:last-child { border-bottom: 0; }
.what { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.cap { align-self: flex-start; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.more { display: flex; justify-content: center; margin-top: 16px; }
@media (max-width: 640px) { .log li { grid-template-columns: 1fr; gap: 4px; } }
</style>
