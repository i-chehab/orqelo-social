<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { api, ApiError, type MediaAsset, type Platform, type PostFormat, type SocialAccount } from "../api";
import PlatformLabel from "../components/PlatformLabel.vue";
import { buildPostInput, defaultOptions, optionsFromTargets, type PlatformOptions } from "../lib/compose";
import { fromLocalInput, toLocalInput } from "../lib/dates";
import { ACCEPT, checkFile, fmtDuration, readMeta } from "../lib/media";
import { checkPlatform, FORMAT_LABELS, PLATFORMS } from "../lib/platforms";
import { toast } from "../lib/toast";

const props = defineProps<{ id?: string }>();
const router = useRouter();
const createdId = ref<number | null>(null); // set if "Publish now" created a post but then failed
const editingId = computed(() => (props.id ? Number(props.id) : createdId.value));

interface Item {
  key: number;
  kind: "image" | "video";
  preview: string;
  name: string;
  asset?: MediaAsset;
  uploading: boolean;
  error?: string;
  duration?: number | null;
}

const accounts = ref<SocialAccount[]>([]);
const selected = ref<number[]>([]);
const format = ref<PostFormat>("feed");
const caption = ref("");
const items = ref<Item[]>([]);
const options = reactive<PlatformOptions>(defaultOptions());
const when = ref(""); // datetime-local
const busy = ref(false);
const formError = ref("");
const targetErrors = ref<Record<string, string>>({});
const locked = ref(false); // editing a post that already went out
const dragging = ref(false);
let nextKey = 1;
const objectUrls: string[] = [];

const FORMATS: PostFormat[] = ["feed", "carousel", "reel", "story"];

const usable = computed(() => accounts.value.filter((a) => a.status === "active"));
const chosen = computed(() => accounts.value.filter((a) => selected.value.includes(a.id)));
const platforms = computed(() => [...new Set(chosen.value.map((a) => a.platform))] as Platform[]);
const mediaKinds = computed(() => items.value.map((i) => ({ kind: i.kind })));

const issues = computed(() =>
  chosen.value.map((a) => ({
    account: a,
    problem: targetErrors.value[String(a.id)] ?? checkPlatform(a.platform, format.value, mediaKinds.value, caption.value),
  })),
);
const blocking = computed(() => issues.value.filter((i) => i.problem));
const uploading = computed(() => items.value.some((i) => i.uploading));
const failedUploads = computed(() => items.value.some((i) => i.error));

const captionLimit = computed(() => {
  const limits = platforms.value.map((p) => PLATFORMS[p].captionLimit);
  return limits.length ? Math.min(...limits) : null;
});

const canSend = computed(
  () => chosen.value.length > 0 && !blocking.value.length && !uploading.value && !failedUploads.value && !busy.value && !locked.value,
);
const canDraft = computed(() => chosen.value.length > 0 && !uploading.value && !busy.value && !locked.value);

watch([format, caption, items, selected], () => {
  targetErrors.value = {};
  formError.value = "";
}, { deep: true });

function toggle(id: number) {
  selected.value = selected.value.includes(id) ? selected.value.filter((x) => x !== id) : [...selected.value, id];
}

// ------------------------------------------------------------------ media
function addFiles(files: FileList | File[]) {
  for (const file of Array.from(files)) {
    const problem = checkFile(file);
    if (problem) {
      toast(`${file.name}: ${problem}`, "bad");
      continue;
    }
    const preview = URL.createObjectURL(file);
    objectUrls.push(preview);
    const item = reactive<Item>({
      key: nextKey++, kind: file.type.startsWith("video/") ? "video" : "image",
      preview, name: file.name, uploading: true,
    });
    items.value.push(item);
    upload(item, file);
  }
}

async function upload(item: Item, file: File) {
  try {
    const meta = await readMeta(file, item.preview);
    item.duration = meta.duration_seconds ?? null;
    item.asset = await api.media.upload(file, meta);
  } catch (e) {
    item.error = (e as Error).message;
  } finally {
    item.uploading = false;
  }
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  if (e.dataTransfer?.files.length) addFiles(e.dataTransfer.files);
}

function onPick(e: Event) {
  const input = e.target as HTMLInputElement;
  if (input.files) addFiles(input.files);
  input.value = "";
}

function move(i: number, d: -1 | 1) {
  const j = i + d;
  if (j < 0 || j >= items.value.length) return;
  const list = [...items.value];
  [list[i], list[j]] = [list[j], list[i]];
  items.value = list;
}

function removeItem(i: number) {
  items.value = items.value.filter((_, k) => k !== i);
}

// ----------------------------------------------------------------- submit
function input(scheduledAt: string | null) {
  return buildPostInput({
    format: format.value,
    caption: caption.value,
    scheduledAt,
    accounts: chosen.value,
    mediaIds: items.value.filter((i) => i.asset).map((i) => i.asset!.id),
    options,
  });
}

async function save(mode: "draft" | "schedule" | "now") {
  formError.value = "";
  targetErrors.value = {};
  let scheduledAt: string | null = null;
  if (mode === "schedule") {
    scheduledAt = fromLocalInput(when.value);
    if (!scheduledAt) return (formError.value = "Pick a date and time.");
    if (new Date(scheduledAt).getTime() < Date.now()) return (formError.value = "That time is in the past.");
  }
  busy.value = true;
  try {
    const data = input(scheduledAt);
    let post = editingId.value
      ? await api.posts.update(editingId.value, data)
      : await api.posts.create(data);
    if (!props.id) createdId.value = post.id; // retries update this post instead of creating another
    if (mode === "now") post = await api.posts.publishNow(post.id);
    toast(
      mode === "now" ? "Publishing now." : mode === "schedule" ? "Scheduled." : "Draft saved.",
      "good",
    );
    router.push({ name: "posts", query: { open: String(post.id) } });
  } catch (e) {
    if (e instanceof ApiError) {
      targetErrors.value = e.targetErrors;
      const rest = ApiError.summarize(e.status, e.fields);
      if (rest && !(Object.keys(e.targetErrors).length && rest.startsWith("Request failed"))) formError.value = rest;
    } else {
      formError.value = (e as Error).message;
    }
  } finally {
    busy.value = false;
  }
}

// ------------------------------------------------------------------- load
onMounted(async () => {
  try {
    accounts.value = (await api.accounts.list()).results;
    if (editingId.value) {
      const post = await api.posts.get(editingId.value);
      format.value = post.format;
      caption.value = post.caption;
      selected.value = post.targets.map((t) => t.account);
      when.value = toLocalInput(post.scheduled_at);
      Object.assign(options, optionsFromTargets(post.targets));
      items.value = post.media.map((m) => ({
        key: nextKey++, kind: m.kind, preview: m.public_url, name: "", asset: m,
        uploading: false, duration: m.duration_seconds,
      }));
      const editable = ["draft", "scheduled", "failed", "cancelled"];
      locked.value = post.targets.some((t) => !editable.includes(t.status));
    } else if (usable.value.length === 1) {
      selected.value = [usable.value[0].id];
    }
  } catch (e) {
    formError.value = (e as Error).message;
  }
});

onBeforeUnmount(() => objectUrls.forEach((u) => URL.revokeObjectURL(u)));

const minWhen = toLocalInput(new Date().toISOString());
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ editingId ? "Edit post" : "New post" }}</h1>
        <p>Write once, send to every account you pick.</p>
      </div>
    </div>

    <p v-if="locked" class="banner">This post is already publishing or published, so it can't be edited.</p>

    <div class="layout">
      <div class="stack main">
        <!-- accounts -->
        <section class="card block">
          <div class="block-head">
            <h2>Post to</h2>
            <RouterLink class="btn ghost sm" to="/accounts">Manage accounts</RouterLink>
          </div>
          <p v-if="!accounts.length" class="muted">
            No accounts yet. <RouterLink to="/accounts">Connect one</RouterLink> to start.
          </p>
          <div class="chips">
            <button
              v-for="a in accounts"
              :key="a.id"
              type="button"
              class="chip"
              :class="{ on: selected.includes(a.id) }"
              :disabled="a.status !== 'active' || locked"
              :title="a.status !== 'active' ? 'Reconnect this account first' : ''"
              @click="toggle(a.id)"
            >
              <PlatformLabel :platform="a.platform" :name="a.display_name || a.external_id" />
              <span v-if="a.status !== 'active'" class="chip-note">reconnect</span>
            </button>
          </div>
        </section>

        <!-- format + caption + media -->
        <section class="card block stack">
          <div class="tabs" role="tablist">
            <button
              v-for="f in FORMATS" :key="f" role="tab" type="button"
              :aria-selected="format === f" :class="{ on: format === f }" :disabled="locked"
              @click="format = f"
            >{{ FORMAT_LABELS[f] }}</button>
          </div>

          <label class="field">
            <span>Caption</span>
            <textarea v-model="caption" class="input" :disabled="locked" placeholder="What do you want to say?" />
            <span class="hint row">
              <span v-if="format === 'story'">Stories don't show a caption on Instagram.</span>
              <span class="spacer" />
              <span :class="{ over: captionLimit && caption.length > captionLimit }">
                {{ caption.length }}<template v-if="captionLimit"> / {{ captionLimit.toLocaleString() }}</template>
              </span>
            </span>
          </label>

          <div class="field">
            <span>Media</span>
            <div
              class="drop" :class="{ over: dragging }"
              @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="onDrop"
            >
              <div v-if="items.length" class="thumbs">
                <figure v-for="(it, i) in items" :key="it.key" class="thumb" :class="{ bad: it.error }">
                  <video v-if="it.kind === 'video'" :src="it.preview" muted preload="metadata" />
                  <img v-else :src="it.preview" alt="" />
                  <span v-if="it.kind === 'video' && it.duration" class="dur">{{ fmtDuration(it.duration) }}</span>
                  <span v-if="it.uploading" class="state">Uploading…</span>
                  <span v-else-if="it.error" class="state err" :title="it.error">Upload failed</span>
                  <div v-if="!locked" class="thumb-actions">
                    <button type="button" title="Move left" :disabled="i === 0" @click="move(i, -1)">‹</button>
                    <button type="button" title="Remove" @click="removeItem(i)">✕</button>
                    <button type="button" title="Move right" :disabled="i === items.length - 1" @click="move(i, 1)">›</button>
                  </div>
                </figure>
              </div>
              <label v-if="!locked" class="pick">
                <input type="file" :accept="ACCEPT" multiple hidden @change="onPick" />
                <span class="btn sm">Add images or video</span>
                <span class="hint">or drop files here · JPEG, PNG, MP4, MOV</span>
              </label>
            </div>
          </div>
        </section>

        <!-- per-platform options -->
        <section v-if="platforms.some((p) => p !== 'linkedin')" class="card block stack">
          <h2>Platform options</h2>
          <div v-if="platforms.includes('facebook') && format === 'feed'" class="opt">
            <h3>Facebook</h3>
            <label class="field">
              <span>Link (optional)</span>
              <input v-model="options.facebook.link" class="input" type="url" placeholder="https://" :disabled="locked" />
            </label>
          </div>
          <div v-if="platforms.includes('instagram') && format === 'reel'" class="opt">
            <h3>Instagram</h3>
            <label class="check">
              <input v-model="options.instagram.share_to_feed" type="checkbox" :disabled="locked" />
              Also show the reel in the profile grid
            </label>
          </div>
          <div v-if="platforms.includes('youtube')" class="opt">
            <h3>YouTube</h3>
            <div class="two">
              <label class="field">
                <span>Title</span>
                <input v-model="options.youtube.title" class="input" maxlength="100" :placeholder="caption.split('\n')[0] || 'Defaults to the caption\'s first line'" :disabled="locked" />
              </label>
              <label class="field">
                <span>Visibility</span>
                <select v-model="options.youtube.privacy" class="input" :disabled="locked">
                  <option value="public">Public</option>
                  <option value="unlisted">Unlisted</option>
                  <option value="private">Private</option>
                </select>
              </label>
            </div>
            <label class="check">
              <input v-model="options.youtube.made_for_kids" type="checkbox" :disabled="locked" />
              Made for kids
            </label>
          </div>
          <div v-if="platforms.includes('tiktok')" class="opt">
            <h3>TikTok</h3>
            <p class="hint">
              Until your TikTok app passes its audit, the video arrives in the creator's TikTok inbox as a draft
              and they tap Post in the app.
            </p>
            <label class="field narrow">
              <span>Who can view (direct posting only)</span>
              <select v-model="options.tiktok.privacy_level" class="input" :disabled="locked">
                <option value="SELF_ONLY">Only me</option>
                <option value="MUTUAL_FOLLOW_FRIENDS">Friends</option>
                <option value="FOLLOWER_OF_CREATOR">Followers</option>
                <option value="PUBLIC_TO_EVERYONE">Everyone</option>
              </select>
            </label>
          </div>
          <p v-if="platforms.length === 1 && platforms[0] === 'instagram' && format !== 'reel'" class="hint">
            No extra options for this format.
          </p>
        </section>
      </div>

      <!-- sidebar -->
      <aside class="side">
        <section class="card block stack">
          <h2>Checks</h2>
          <p v-if="!chosen.length" class="muted">Pick at least one account.</p>
          <ul class="checks">
            <li v-for="c in issues" :key="c.account.id" :class="{ bad: c.problem }">
              <span class="mark">{{ c.problem ? "!" : "✓" }}</span>
              <div>
                <PlatformLabel :platform="c.account.platform" :name="c.account.display_name" />
                <p v-if="c.problem" class="why">{{ c.problem }}</p>
              </div>
            </li>
          </ul>
        </section>

        <section class="card block stack">
          <label class="field">
            <span>Schedule for</span>
            <input v-model="when" class="input" type="datetime-local" :min="minWhen" :disabled="locked" />
            <span class="hint">Your local time ({{ Intl.DateTimeFormat().resolvedOptions().timeZone }})</span>
          </label>
          <p v-if="formError" class="error-text">{{ formError }}</p>
          <button class="btn primary" :disabled="!canSend || !when" @click="save('schedule')">
            {{ busy ? "Saving…" : "Schedule" }}
          </button>
          <div class="row">
            <button class="btn grow" :disabled="!canSend" @click="save('now')">Publish now</button>
            <button class="btn grow" :disabled="!canDraft" @click="save('draft')">Save draft</button>
          </div>
          <p v-if="uploading" class="hint">Waiting for uploads to finish…</p>
        </section>
      </aside>
    </div>
  </main>
</template>

<style scoped>
.layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 20px; align-items: start; }
@media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
.side { position: sticky; top: 76px; display: flex; flex-direction: column; gap: 16px; }
.block { padding: 18px; }
.block-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.banner { background: var(--warn-soft); color: var(--warn); border-radius: var(--radius-sm); padding: 10px 14px; margin-bottom: 16px; font-weight: 550; }

.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip {
  display: inline-flex; align-items: center; gap: 8px; padding: 7px 12px 7px 10px;
  border: 1px solid var(--line-2); border-radius: 999px; background: #fff;
  font: inherit; cursor: pointer; max-width: 260px;
}
.chip:hover:not(:disabled) { border-color: var(--primary); }
.chip.on { border-color: var(--primary); background: var(--primary-soft); box-shadow: inset 0 0 0 1px var(--primary); }
.chip:disabled { opacity: .55; cursor: not-allowed; }
.chip-note { font-size: 11px; color: var(--bad); font-weight: 600; }

.tabs { display: inline-flex; gap: 2px; padding: 3px; background: #f1f2f4; border-radius: 8px; align-self: flex-start; flex-wrap: wrap; }
.tabs button { border: 0; background: transparent; padding: 6px 14px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.tabs button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }
.tabs button:disabled { cursor: not-allowed; }
.over { color: var(--bad); font-weight: 600; }

.drop { border: 1.5px dashed var(--line-2); border-radius: var(--radius); padding: 14px; display: flex; flex-direction: column; gap: 12px; }
.drop.over { border-color: var(--primary); background: var(--primary-soft); }
.pick { display: flex; align-items: center; gap: 10px; cursor: pointer; }
.thumbs { display: flex; flex-wrap: wrap; gap: 10px; }
.thumb { position: relative; width: 120px; height: 120px; margin: 0; border-radius: 8px; overflow: hidden; background: #e5e7eb; }
.thumb.bad { outline: 2px solid var(--bad); }
.thumb img, .thumb video { width: 100%; height: 100%; object-fit: cover; display: block; }
.dur { position: absolute; left: 6px; bottom: 6px; background: rgb(0 0 0 / 65%); color: #fff; font-size: 11px; padding: 1px 5px; border-radius: 4px; }
.state { position: absolute; inset: 0; display: grid; place-items: center; background: rgb(255 255 255 / 70%); font-size: 12px; font-weight: 600; }
.state.err { color: var(--bad); }
.thumb-actions { position: absolute; top: 4px; right: 4px; display: none; gap: 2px; }
.thumb:hover .thumb-actions, .thumb:focus-within .thumb-actions { display: flex; }
.thumb-actions button { width: 24px; height: 24px; border: 0; border-radius: 4px; background: rgb(17 24 39 / 75%); color: #fff; cursor: pointer; font-size: 13px; }
.thumb-actions button:disabled { opacity: .35; }

.opt { border-top: 1px solid var(--line); padding-top: 14px; display: flex; flex-direction: column; gap: 10px; }
.opt:first-of-type { border-top: 0; padding-top: 0; }
.two { display: grid; grid-template-columns: 1fr 160px; gap: 10px; }
.narrow { max-width: 260px; }

.checks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.checks li { display: flex; gap: 10px; align-items: flex-start; }
.checks .mark { flex: none; width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 700; background: var(--good-soft); color: var(--good); margin-top: 6px; }
.checks li.bad .mark { background: var(--bad-soft); color: var(--bad); }
.why { font-size: 12px; color: var(--bad); margin-top: 2px; }
.grow { flex: 1; }
</style>
