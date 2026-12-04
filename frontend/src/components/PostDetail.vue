<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { api, type Post } from "../api";
import { fmtDateTime } from "../lib/dates";
import { fmtNum } from "../lib/numbers";
import { FORMAT_LABELS } from "../lib/platforms";
import { t } from "../i18n";
import { toast } from "../lib/toast";
import PlatformLabel from "./PlatformLabel.vue";
import StatusBadge from "./StatusBadge.vue";

const props = defineProps<{ post: Post }>();
const emit = defineEmits<{ close: []; changed: [post: Post | null] }>();
const router = useRouter();
const busy = ref(false);

const EDITABLE = ["draft", "scheduled", "failed", "cancelled"];
const editable = computed(() => props.post.targets.every((t) => EDITABLE.includes(t.status)));
const cancellable = computed(() => props.post.targets.some((t) => ["draft", "scheduled", "queued"].includes(t.status)));
const retryable = computed(() => editable.value && props.post.targets.some((t) => t.status === "failed"));

async function run(fn: () => Promise<Post | void>, done: string) {
  busy.value = true;
  try {
    const result = await fn();
    toast(done, "good");
    emit("changed", result ?? null);
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

const publishNow = () => run(() => api.posts.publishNow(props.post.id), t("Publishing now."));
const cancel = () => run(() => api.posts.cancel(props.post.id), t("Cancelled."));
function remove() {
  if (!window.confirm(t("Delete this post? This can't be undone."))) return;
  run(() => api.posts.remove(props.post.id), t("Deleted."));
}
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <aside class="drawer card" role="dialog" :aria-label="$t('Post details')">
      <header class="head">
        <div>
          <h2>{{ $t(FORMAT_LABELS[post.format]) }}</h2>
          <p class="muted">
            {{ post.scheduled_at ? $t("Scheduled for {when}", { when: fmtDateTime(post.scheduled_at) }) : $t("Not scheduled") }}
          </p>
        </div>
        <button class="btn ghost sm" :aria-label="$t('Close')" @click="emit('close')">✕</button>
      </header>

      <div class="body stack">
        <div v-if="post.media.length" class="media">
          <template v-for="m in post.media" :key="m.id">
            <video v-if="m.kind === 'video'" :src="m.public_url" muted preload="metadata" />
            <img v-else :src="m.public_url" alt="" />
          </template>
        </div>
        <p v-if="post.caption" class="caption" dir="auto">{{ post.caption }}</p>
        <p v-else class="muted">{{ $t("No caption.") }}</p>

        <h3>{{ $t("Accounts") }}</h3>
        <ul class="targets">
          <li v-for="t in post.targets" :key="t.id">
            <div class="row">
              <PlatformLabel :platform="t.platform" :name="t.account_name" />
              <span class="spacer" />
              <StatusBadge :status="t.status" />
            </div>
            <p v-if="t.caption_override" class="override" dir="auto">{{ t.caption_override }}</p>
            <p v-if="t.status === 'in_inbox'" class="note">
              {{ $t("Sent to the TikTok app as a draft. Open TikTok's inbox to finish posting.") }}
            </p>
            <p v-if="t.last_error" class="err">{{ t.last_error }}</p>
            <p v-if="t.published_at || t.external_url" class="meta">
              <span v-if="t.published_at">{{ $t("Sent {when}", { when: fmtDateTime(t.published_at) }) }}</span>
              <a v-if="t.external_url" :href="t.external_url" target="_blank" rel="noopener">{{ $t("View post") }} ↗</a>
            </p>
            <p v-if="t.attempts > 1" class="meta">{{ $t("{n} attempts", { n: t.attempts }) }}</p>
            <p v-if="t.metrics" class="stats">
              <span v-if="t.metrics.views !== undefined">{{ $t("{n} views", { n: fmtNum(t.metrics.views) }) }}</span>
              <span v-if="t.metrics.likes !== undefined">{{ $t("{n} likes", { n: fmtNum(t.metrics.likes) }) }}</span>
              <span v-if="t.metrics.comments !== undefined">{{ $t("{n} comments", { n: fmtNum(t.metrics.comments) }) }}</span>
              <span v-if="t.metrics.shares !== undefined">{{ $t("{n} shares", { n: fmtNum(t.metrics.shares) }) }}</span>
              <span class="muted">· {{ t.metrics.kind === "d7" ? $t("after 7 days") : $t("after 1 day") }}</span>
            </p>
          </li>
        </ul>
      </div>

      <footer class="foot">
        <button v-if="editable" class="btn" :disabled="busy" @click="router.push({ name: 'edit', params: { id: String(post.id) } })">{{ $t("Edit") }}</button>
        <button v-if="editable" class="btn" :disabled="busy" @click="publishNow">{{ retryable ? $t("Retry now") : $t("Publish now") }}</button>
        <button v-if="cancellable" class="btn" :disabled="busy" @click="cancel">{{ $t("Cancel") }}</button>
        <button class="btn" :disabled="busy" @click="router.push({ name: 'compose', query: { from: String(post.id) } })">{{ $t("Duplicate") }}</button>
        <span class="spacer" />
        <button v-if="editable" class="btn danger" :disabled="busy" @click="remove">{{ $t("Delete") }}</button>
      </footer>
    </aside>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgb(17 24 39 / 30%); z-index: 50; display: flex; justify-content: flex-end; }
.drawer { width: min(460px, 100%); height: 100%; border-radius: 0; display: flex; flex-direction: column; box-shadow: var(--shadow-lg); }
.head { display: flex; align-items: flex-start; justify-content: space-between; padding: 18px 20px; border-bottom: 1px solid var(--line); }
.head p { font-size: 13px; margin-top: 2px; }
.body { padding: 18px 20px; overflow-y: auto; flex: 1; }
.media { display: flex; gap: 8px; overflow-x: auto; }
.media img, .media video { width: 120px; height: 120px; object-fit: cover; border-radius: 8px; background: #e5e7eb; flex: none; }
.caption { white-space: pre-wrap; }
.targets { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.targets li { padding: 12px 0; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 6px; }
.override { font-size: 13px; white-space: pre-wrap; color: var(--ink-2); background: #fafbfc; border-inline-start: 3px solid var(--line-2); padding: 6px 10px; border-radius: 4px; }
.err { font-size: 13px; color: var(--bad); background: var(--bad-soft); padding: 6px 10px; border-radius: 6px; word-break: break-word; }
.note { font-size: 13px; color: var(--warn); }
.meta { font-size: 12px; color: var(--muted); display: flex; gap: 12px; }
.stats { font-size: 13px; display: flex; gap: 10px; flex-wrap: wrap; font-weight: 550; }
.foot { display: flex; gap: 8px; padding: 14px 20px; border-top: 1px solid var(--line); flex-wrap: wrap; }
</style>
