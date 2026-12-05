<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { api, type InboxComment, type Platform } from "../api";
import { t, tn } from "../i18n";
import { fmtDateTime } from "../lib/dates";
import { refreshAttention } from "../lib/attention";
import { toast } from "../lib/toast";
import PlatformLabel from "../components/PlatformLabel.vue";

type Tab = "open" | "replied" | "done";
const TABS: { id: Tab; label: string }[] = [
  { id: "open", label: "To answer" }, { id: "replied", label: "Replied" }, { id: "done", label: "Done" },
];
const PLATFORMS: Platform[] = ["facebook", "instagram", "youtube"];
const tab = ref<Tab>("open");
const platform = ref<Platform | "">("");
const items = ref<InboxComment[]>([]);
const next = ref<string | null>(null);
const page = ref(1);
const loading = ref(false);
const error = ref("");
const drafts = reactive<Record<number, string>>({});
const busy = ref<number | null>(null);
const refreshing = ref(false);

async function load(more = false) {
  loading.value = true;
  error.value = "";
  try {
    page.value = more ? page.value + 1 : 1;
    const res = await api.comments.list({ state: tab.value, platform: platform.value || undefined, page: page.value });
    items.value = more ? [...items.value, ...res.results] : res.results;
    next.value = res.next;
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

async function reply(c: InboxComment) {
  const text = (drafts[c.id] ?? "").trim();
  if (!text) return;
  busy.value = c.id;
  try {
    await api.comments.reply(c.id, text);
    delete drafts[c.id];
    toast(t("Reply posted."), "good");
    if (tab.value === "open") items.value = items.value.filter((x) => x.id !== c.id);
    refreshAttention();
  } catch (e) {
    toast((e as Error).message, "bad", 8000);
  } finally {
    busy.value = null;
  }
}

async function mark(c: InboxComment, state: "open" | "done") {
  busy.value = c.id;
  try {
    await api.comments.mark(c.id, state);
    items.value = items.value.filter((x) => x.id !== c.id);
    refreshAttention();
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    busy.value = null;
  }
}

async function refresh() {
  refreshing.value = true;
  try {
    const r = await api.comments.refresh();
    toast(tn(r.new, "{n} new comment.", "{n} new comments."), "good");
    await load();
    refreshAttention();
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    refreshing.value = false;
  }
}

watch([tab, platform], () => load());
onMounted(() => load());
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Comments") }}</h1>
        <p>{{ $t("Comments on your posts from the last 14 days, on Facebook, Instagram and YouTube. Replies go out from the connected account.") }}</p>
      </div>
      <button class="btn" :disabled="refreshing" @click="refresh">{{ refreshing ? $t("Checking…") : $t("Check for new comments") }}</button>
    </div>
    <div class="row filters">
      <div class="tabs" role="tablist">
        <button v-for="x in TABS" :key="x.id" role="tab" :aria-selected="tab === x.id" :class="{ on: tab === x.id }" @click="tab = x.id">{{ $t(x.label) }}</button>
      </div>
      <select v-model="platform" class="input narrow" :aria-label="$t('Platform')">
        <option value="">{{ $t("All platforms") }}</option>
        <option v-for="p in PLATFORMS" :key="p" :value="p">{{ p === "facebook" ? "Facebook" : p === "instagram" ? "Instagram" : "YouTube" }}</option>
      </select>
    </div>
    <p v-if="error" class="error-text">{{ error }}</p>
    <p v-else-if="!loading && !items.length" class="empty">{{ tab === "open" ? $t("No comments waiting for an answer.") : $t("Nothing here.") }}</p>
    <ul class="list">
      <li v-for="c in items" :key="c.id" class="card item">
        <div class="head">
          <PlatformLabel :platform="c.platform" :name="c.account_name" />
          <span class="muted small">{{ c.commented_at ? fmtDateTime(c.commented_at) : "" }}</span>
          <span class="spacer" />
          <RouterLink class="small" :to="{ name: 'posts', query: { open: String(c.post_id) } }" dir="auto">{{ $t("On: {post}", { post: c.caption_preview || $t("your post") }) }}</RouterLink>
          <a v-if="c.post_url" :href="c.post_url" target="_blank" rel="noopener" class="small">↗</a>
        </div>
        <p class="text"><b><bdi>{{ c.author_name || $t("Someone") }}</bdi></b> <bdi dir="auto">{{ c.text }}</bdi></p>
        <div v-for="(r, i) in c.replies" :key="i" class="mine" dir="auto">
          <span class="muted small">{{ $t("Your reply") }}<template v-if="r.by"> · {{ r.by }}</template></span>
          <p>{{ r.text }}</p>
        </div>
        <p v-if="c.state === 'done' && c.handled_by_name" class="muted small">{{ $t("Marked done by {name}", { name: c.handled_by_name }) }}</p>
        <form v-if="c.state === 'open'" class="reply" @submit.prevent="reply(c)">
          <textarea v-model="drafts[c.id]" class="input" rows="2" maxlength="2000" dir="auto" :placeholder="$t('Write a reply…')" :aria-label="$t('Reply to {name}', { name: c.author_name })" />
          <div class="row">
            <button class="btn primary sm" type="submit" :disabled="busy === c.id || !(drafts[c.id] ?? '').trim()">{{ $t("Reply") }}</button>
            <button class="btn ghost sm" type="button" :disabled="busy === c.id" @click="mark(c, 'done')">{{ $t("Mark done") }}</button>
          </div>
        </form>
        <div v-else-if="c.state === 'done'" class="row">
          <button class="btn ghost sm" :disabled="busy === c.id" @click="mark(c, 'open')">{{ $t("Move back to answer") }}</button>
        </div>
      </li>
    </ul>
    <div v-if="next" class="more"><button class="btn" :disabled="loading" @click="load(true)">{{ $t("Load more") }}</button></div>
  </main>
</template>

<style scoped>
.filters { margin-bottom: 12px; gap: 12px; flex-wrap: wrap; align-items: center; }
.filters select { width: auto; min-width: 160px; }
.tabs { display: flex; gap: 4px; background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 3px; }
.tabs button { border: 0; background: transparent; padding: 6px 12px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.tabs button.on { background: var(--primary-soft); color: var(--primary); }
.reply textarea { min-height: 0; height: auto; resize: vertical; }
.list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.item { padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; }
.head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.head a { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.text { margin: 0; white-space: pre-wrap; }
.text b { margin-inline-end: 6px; }
.mine { border-inline-start: 3px solid var(--primary); padding-inline-start: 10px; }
.mine p { margin: 2px 0 0; white-space: pre-wrap; }
.reply { display: flex; flex-direction: column; gap: 6px; }
.more { display: flex; justify-content: center; margin-top: 12px; }
.small { font-size: 12.5px; }
</style>
