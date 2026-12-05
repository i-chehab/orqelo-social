<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { api, currentUserId, type Post, type PostActivity } from "../api";
import { actorLabel, describe } from "../lib/activity";
import { fmtDateTime } from "../lib/dates";
import { fmtNum } from "../lib/numbers";
import { FORMAT_LABELS } from "../lib/platforms";
import { locale, t } from "../i18n";
import { toast } from "../lib/toast";
import PlatformLabel from "./PlatformLabel.vue";
import StatusBadge from "./StatusBadge.vue";
import { vDialog } from "../lib/dialog";
import { isApprover, needsApproval } from "../lib/config";

const props = defineProps<{ post: Post }>();
const emit = defineEmits<{ close: []; changed: [post: Post | null] }>();
const router = useRouter();
const busy = ref(false);
const me = currentUserId();

const history = ref<PostActivity[] | null>(null);
const historyError = ref("");
async function loadHistory() {
  historyError.value = "";
  try {
    history.value = await api.posts.activity(props.post.id);
  } catch (e) {
    historyError.value = (e as Error).message;
  }
}
// Reload when the drawer switches post or the post changes (edit, cancel, publish).
watch(() => [props.post.id, props.post.updated_at, props.post.targets.map((t) => t.status).join()],
  loadHistory, { immediate: true });

const EDITABLE = ["draft", "scheduled", "failed", "cancelled"];
const editable = computed(() => props.post.targets.every((t) => EDITABLE.includes(t.status)));
const cancellable = computed(() => props.post.targets.some((t) => ["draft", "scheduled", "queued"].includes(t.status)));
const failed = computed(() => props.post.targets.filter((t) => t.status === "failed"));
// Publish now re-sends every account, so only offer it when nothing failed
// (failed accounts get their own retry, which leaves the others alone).
const canPublishNow = computed(() => editable.value && !failed.value.length && !needsApproval.value);
const rejecting = ref(false);
const note = ref("");
const approve = () => run(() => api.posts.approve(props.post.id), t("Approved."));
async function reject() {
  if (!note.value.trim()) return;
  await run(() => api.posts.reject(props.post.id, note.value.trim()), t("Sent back to the author."));
  rejecting.value = false;
  note.value = "";
}
// The worker stopped mid-call: the platform may have posted it already.
const MAYBE_SENT = "Worker stopped mid-publish";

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
function retry(targets: Post["targets"]) {
  if (targets.some((x) => x.last_error.startsWith(MAYBE_SENT))
      && !window.confirm(t("This may already be on the platform: the upload stopped halfway. Check the account first. Send it again anyway?"))) return;
  const ids = targets.length === failed.value.length ? undefined : targets.map((x) => x.id);
  run(() => api.posts.retry(props.post.id, ids), t("Sending again."));
}
const cancel = () => run(() => api.posts.cancel(props.post.id), t("Cancelled."));
const stopRepeat = () => run(() => api.posts.stopRepeat(props.post.id), t("It won't repeat any more."));
/** "2027-04-03" -> a local date label, without time-zone shifting. */
function fmtDay(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(locale.value === "ar" ? "ar" : undefined, { dateStyle: "medium" });
}
function remove() {
  if (!window.confirm(t("Delete this post? This can't be undone."))) return;
  run(() => api.posts.remove(props.post.id), t("Deleted."));
}
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <aside v-dialog="() => emit('close')" class="drawer card" role="dialog" :aria-label="$t('Post details')">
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
        <div v-if="post.approval === 'pending'" class="approval warn" role="status">
          <p>
            <b>{{ $t("Waiting for approval") }}</b>
            <span v-if="post.created_by_name"> · {{ $t("from {name}", { name: post.created_by_name }) }}</span>
          </p>
          <p class="muted">{{ $t("It won't go out until someone who can approve posts approves it.") }}</p>
          <div v-if="isApprover" class="row">
            <button class="btn primary sm" :disabled="busy" @click="approve">{{ $t("Approve") }}</button>
            <button class="btn sm" :disabled="busy" @click="rejecting = !rejecting">{{ $t("Send back") }}</button>
          </div>
          <div v-if="rejecting" class="stack">
            <label class="field">
              <span>{{ $t("What should change?") }}</span>
              <textarea v-model="note" class="input" rows="2" maxlength="1000" dir="auto" />
            </label>
            <div class="row">
              <button class="btn sm danger" :disabled="busy || !note.trim()" @click="reject">{{ $t("Send back") }}</button>
              <button class="btn ghost sm" @click="rejecting = false">{{ $t("Cancel") }}</button>
            </div>
          </div>
        </div>
        <div v-else-if="post.approval === 'rejected'" class="approval bad" role="status">
          <p><b>{{ $t("Sent back") }}</b><span v-if="post.approval_by_name"> · {{ post.approval_by_name }}</span></p>
          <p dir="auto">{{ post.approval_note }}</p>
          <p class="muted">{{ $t("Edit the post and save it to send it for approval again.") }}</p>
          <div v-if="isApprover" class="row">
            <button class="btn sm" :disabled="busy" @click="approve">{{ $t("Approve anyway") }}</button>
          </div>
        </div>
        <p v-else-if="post.approval === 'approved' && post.approval_by_name" class="muted small">
          {{ $t("Approved by {name}", { name: post.approval_by_name }) }}
        </p>
        <div v-if="post.repeat_weeks || post.repeated_from" class="repeat-line">
          <span v-if="post.repeat_weeks">↻ {{ $tn(post.repeat_weeks, "Repeats every week", "Repeats every {n} weeks") }}<template v-if="post.repeat_until">{{ " " + $t("until {day}", { day: fmtDay(post.repeat_until) }) }}</template></span>
          <RouterLink v-if="post.repeated_from" :to="{ name: 'posts', query: { ...$route.query, open: String(post.repeated_from) } }">{{ $t("Earlier copy") }}</RouterLink>
          <span class="spacer" />
          <button v-if="post.repeat_weeks" class="btn ghost sm" :disabled="busy" @click="stopRepeat">{{ $t("Stop repeating") }}</button>
        </div>
        <div v-if="post.media.length" class="media">
          <template v-for="m in post.media" :key="m.id">
            <video v-if="m.kind === 'video'" :src="m.public_url" :poster="m.thumbnail_url || undefined" muted preload="none" controls />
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
            <p v-if="t.status === 'failed' && failed.length > 1" class="meta">
              <button class="btn ghost sm" :disabled="busy" @click="retry([t])">{{ $t("Retry this account") }}</button>
            </p>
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

        <h3>{{ $t("Activity") }}</h3>
        <p v-if="historyError" class="err">{{ historyError }}</p>
        <p v-else-if="!history" class="muted small">{{ $t("Loading…") }}</p>
        <p v-else-if="!history.length" class="muted small">{{ $t("No activity recorded yet.") }}</p>
        <ol v-else class="timeline">
          <li v-for="a in history" :key="a.id" :class="['ev', a.action]">
            <span class="dot" aria-hidden="true" />
            <div class="ev-body">
              <p v-for="(line, i) in describe(a)" :key="i" :class="{ main: i === 0 }" dir="auto">{{ line }}</p>
              <p v-if="a.detail.error" class="ev-err" dir="auto">{{ a.detail.error }}</p>
              <p class="ev-meta">
                <span>{{ actorLabel(a, me) }}</span>
                <span>·</span>
                <time :datetime="a.at">{{ fmtDateTime(a.at) }}</time>
                <a v-if="a.detail.url" :href="a.detail.url" target="_blank" rel="noopener">{{ $t("View post") }} ↗</a>
              </p>
            </div>
          </li>
        </ol>
      </div>

      <footer class="foot">
        <button v-if="editable" class="btn" :disabled="busy" @click="router.push({ name: 'edit', params: { id: String(post.id) } })">{{ $t("Edit") }}</button>
        <button v-if="failed.length" class="btn primary" :disabled="busy" @click="retry(failed)">
          {{ $tn(failed.length, "Retry the failed account", "Retry the {n} failed accounts") }}
        </button>
        <button v-if="canPublishNow" class="btn" :disabled="busy" @click="publishNow">{{ $t("Publish now") }}</button>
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
.small { font-size: 13px; }
.timeline { list-style: none; margin: 0; padding: 0; position: relative; }
.timeline::before { content: ""; position: absolute; inset-block: 8px; inset-inline-start: 5px; width: 2px; background: var(--line); }
.ev { position: relative; display: flex; gap: 12px; padding-block: 6px; }
.dot { flex: none; width: 12px; height: 12px; margin-top: 4px; border-radius: 50%; background: var(--surface); border: 2px solid var(--line-2); position: relative; }
.ev.published .dot, .ev.in_inbox .dot { border-color: var(--good); background: var(--good); }
.ev.failed .dot { border-color: var(--bad); background: var(--bad); }
.ev.created .dot { border-color: var(--primary); }
.ev-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; font-size: 13px; }
.ev-body .main { font-weight: 550; color: var(--ink); }
.ev-body p:not(.main):not(.ev-meta):not(.ev-err) { color: var(--ink-2); }
.ev-err { color: var(--bad); word-break: break-word; }
.ev-meta { font-size: 12px; color: var(--muted); display: flex; gap: 6px; flex-wrap: wrap; }
.foot { display: flex; gap: 8px; padding: 14px 20px; border-top: 1px solid var(--line); flex-wrap: wrap; }
.approval { border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }
.approval p { margin: 0; }
.approval.warn { background: var(--warn-soft); }
.approval.bad { background: var(--bad-soft); }
.small { font-size: 12.5px; }
.repeat-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 13px; color: var(--ink-2); }
</style>
