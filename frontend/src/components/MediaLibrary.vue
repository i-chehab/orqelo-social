<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { api, type MediaAsset } from "../api";
import { fmtDateTime } from "../lib/dates";
import { fmtDuration } from "../lib/media";
import { t, tn } from "../i18n";
import { toast } from "../lib/toast";

/** Grid of uploaded files. "manage" mode deletes; "pick" mode selects. */
const props = defineProps<{ mode: "manage" | "pick"; exclude?: number[] }>();
const emit = defineEmits<{ pick: [assets: MediaAsset[]]; schedule: [assets: MediaAsset[]] }>();

const PAGE = 48;
const assets = ref<MediaAsset[]>([]);
const kind = ref<"" | "image" | "video">("");
const unused = ref(false);
const page = ref(1);
const hasMore = ref(false);
const loading = ref(false);
const picked = ref<number[]>([]);
const q = ref("");
const tag = ref("");
const allTags = ref<{ tag: string; count: number }[]>([]);
// manage mode: edit one file, or tag several
const editing = ref<number | null>(null);
const draft = ref({ name: "", tags: "" });
const chosen = ref<number[]>([]);
const bulkTagText = ref("");

const splitTags = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

async function loadTags() {
  try {
    allTags.value = await api.media.tags();
  } catch {
    /* tags are a convenience */
  }
}

function startEdit(a: MediaAsset) {
  editing.value = a.id;
  draft.value = { name: a.original_name ?? "", tags: a.tags.join(", ") };
}

async function saveEdit(a: MediaAsset) {
  try {
    const updated = await api.media.update(a.id, { original_name: draft.value.name.trim(), tags: splitTags(draft.value.tags) });
    Object.assign(a, updated);
    editing.value = null;
    loadTags();
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  }
}

async function bulkTag() {
  const add = splitTags(bulkTagText.value);
  if (!add.length || !chosen.value.length) return;
  try {
    const r = await api.media.bulkTag(chosen.value, add);
    toast(tn(r.updated, "Tagged {n} file.", "Tagged {n} files."), "good");
    bulkTagText.value = "";
    chosen.value = [];
    await Promise.all([load(), loadTags()]);
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  }
}

async function load(reset = true) {
  loading.value = true;
  try {
    if (reset) page.value = 1;
    const res = await api.media.list({
      kind: kind.value || undefined, unused: unused.value || undefined, page: page.value, page_size: PAGE,
      q: q.value.trim() || undefined, tag: tag.value || undefined,
    });
    assets.value = reset ? res.results : [...assets.value, ...res.results];
    hasMore.value = !!res.next;
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    loading.value = false;
  }
}

function more() {
  page.value += 1;
  load(false);
}

function toggle(a: MediaAsset) {
  if (props.exclude?.includes(a.id)) return;
  picked.value = picked.value.includes(a.id) ? picked.value.filter((x) => x !== a.id) : [...picked.value, a.id];
}

function confirmPick() {
  // keep the order the user clicked in
  emit("pick", picked.value.map((id) => assets.value.find((a) => a.id === id)!).filter(Boolean));
}

async function remove(a: MediaAsset) {
  if (!window.confirm(t("Delete this file? This can't be undone."))) return;
  try {
    await api.media.remove(a.id);
    assets.value = assets.value.filter((x) => x.id !== a.id);
    toast(t("File deleted."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  }
}

const mb = (n: number) =>
  n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0)} MB`;

let searchTimer: number | undefined;
watch([kind, unused, tag], () => load());
watch(q, () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => load(), 250);
});
onMounted(() => {
  load();
  loadTags();
});
</script>

<template>
  <div class="lib">
    <div class="filters">
      <div class="seg">
        <button :class="{ on: kind === '' }" @click="kind = ''">{{ $t("All") }}</button>
        <button :class="{ on: kind === 'image' }" @click="kind = 'image'">{{ $t("Images") }}</button>
        <button :class="{ on: kind === 'video' }" @click="kind = 'video'">{{ $t("Videos") }}</button>
      </div>
      <label class="check"><input v-model="unused" type="checkbox" /> {{ $t("Not used yet") }}</label>
      <input v-model="q" type="search" class="input search" dir="auto" :placeholder="$t('Search names and tags')" :aria-label="$t('Search names and tags')" />
      <span class="spacer" />
      <template v-if="mode === 'pick'">
        <span class="hint">{{ $t("{n} selected", { n: picked.length }) }}</span>
        <button class="btn primary sm" :disabled="!picked.length" @click="confirmPick">{{ $t("Add to post") }}</button>
      </template>
    </div>

    <div v-if="allTags.length" class="tagbar" role="group" :aria-label="$t('Tags')">
      <button v-for="x in allTags.slice(0, 30)" :key="x.tag" class="tag" :class="{ on: tag === x.tag }" :aria-pressed="tag === x.tag"
              dir="auto" @click="tag = tag === x.tag ? '' : x.tag">#{{ x.tag }} <span class="n">{{ x.count }}</span></button>
    </div>
    <div v-if="mode === 'manage' && chosen.length" class="bulk">
      <span>{{ $tn(chosen.length, "{n} selected", "{n} selected") }}</span>
      <input v-model="bulkTagText" class="input" dir="auto" :placeholder="$t('Tags to add, separated by commas')" :aria-label="$t('Tags to add')" @keydown.enter="bulkTag" />
      <button class="btn sm primary" :disabled="!bulkTagText.trim()" @click="bulkTag">{{ $t("Add tags") }}</button>
      <button class="btn ghost sm" @click="chosen = []">{{ $t("Clear") }}</button>
      <span class="spacer" />
      <button class="btn sm primary" @click="emit('schedule', chosen.map((id) => assets.find((a) => a.id === id)!).filter(Boolean))">
        {{ $tn(chosen.length, "Schedule as 1 post", "Schedule as {n} posts") }}
      </button>
    </div>
    <p v-if="!loading && !assets.length && (q || tag)" class="empty">{{ $t("No files match.") }}</p>
    <p v-else-if="!loading && !assets.length" class="empty">{{ $t("No files yet. Uploads from the composer show up here.") }}</p>
    <div class="grid">
      <figure
        v-for="a in assets" :key="a.id" class="item"
        :class="{ picked: picked.includes(a.id), disabled: exclude?.includes(a.id), pickable: mode === 'pick' }"
        @click="mode === 'pick' && toggle(a)"
      >
        <div class="thumb">
          <input v-if="mode === 'manage'" v-model="chosen" type="checkbox" class="choose" :value="a.id" :aria-label="$t('Select')" @click.stop />
          <img v-if="a.kind === 'video' && a.thumbnail_url" :src="a.thumbnail_url" alt="" loading="lazy" />
          <video v-else-if="a.kind === 'video'" :src="a.public_url" muted preload="metadata" />
          <img v-else :src="a.public_url" alt="" loading="lazy" />
          <span v-if="a.kind === 'video' && a.duration_seconds" class="dur">{{ fmtDuration(a.duration_seconds) }}</span>
          <span v-if="mode === 'pick' && picked.includes(a.id)" class="order">{{ picked.indexOf(a.id) + 1 }}</span>
          <span v-if="exclude?.includes(a.id)" class="in">{{ $t("In post") }}</span>
        </div>
        <figcaption>
          <template v-if="editing === a.id">
            <input v-model="draft.name" class="input sm" dir="auto" :aria-label="$t('Name')" :placeholder="$t('Name')" />
            <input v-model="draft.tags" class="input sm" dir="auto" :aria-label="$t('Tags')" :placeholder="$t('Tags, separated by commas')" @keydown.enter="saveEdit(a)" />
            <span class="row">
              <button class="btn sm primary" @click.stop="saveEdit(a)">{{ $t("Save") }}</button>
              <button class="btn ghost sm" @click.stop="editing = null">{{ $t("Cancel") }}</button>
            </span>
          </template>
          <span v-else-if="a.original_name" class="name" dir="auto" :title="a.original_name">{{ a.original_name }}</span>
          <span v-if="a.tags.length && editing !== a.id" class="tags" dir="auto">{{ a.tags.map((x) => "#" + x).join(" ") }}</span>
          <span>{{ a.width && a.height ? `${a.width}×${a.height}` : $t(a.kind === "video" ? "Video" : "Image") }} · {{ mb(a.size_bytes) }}</span>
          <span class="muted">{{ fmtDateTime(a.created_at) }}</span>
          <span class="row">
            <span :class="a.used_in ? 'used' : 'muted'">{{ a.used_in ? $tn(a.used_in, "In {n} post", "In {n} posts") : $t("Not used") }}</span>
            <span class="spacer" />
            <button v-if="mode === 'manage' && editing !== a.id" class="btn ghost sm" @click.stop="startEdit(a)">{{ $t("Edit") }}</button>
            <button v-if="mode === 'manage' && !a.used_in" class="btn ghost sm danger" @click.stop="remove(a)">{{ $t("Delete") }}</button>
          </span>
        </figcaption>
      </figure>
    </div>
    <div v-if="hasMore" class="moreRow"><button class="btn" :disabled="loading" @click="more">{{ $t("Load more") }}</button></div>
  </div>
</template>

<style scoped>
.lib { display: flex; flex-direction: column; gap: 14px; }
.filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.seg { display: inline-flex; padding: 3px; background: #eceef1; border-radius: 8px; }
.seg button { border: 0; background: transparent; padding: 5px 12px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.seg button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 12px; align-items: start; }
.item { margin: 0; background: #fff; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; }
.item.pickable { cursor: pointer; }
.item.picked { border-color: var(--primary); box-shadow: 0 0 0 2px var(--primary); }
.item.disabled { opacity: .5; cursor: not-allowed; }
.thumb { position: relative; aspect-ratio: 1 / 1; background: #e5e7eb; overflow: hidden; }
.thumb img, .thumb video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
.dur { position: absolute; inset-inline-start: 6px; bottom: 6px; background: rgb(0 0 0 / 65%); color: #fff; font-size: 11px; padding: 1px 5px; border-radius: 4px; }
.order { position: absolute; top: 6px; inset-inline-end: 6px; width: 24px; height: 24px; border-radius: 50%; background: var(--primary); color: #fff; display: grid; place-items: center; font-weight: 700; font-size: 12px; }
.in { position: absolute; top: 6px; inset-inline-start: 6px; background: rgb(17 24 39 / 75%); color: #fff; font-size: 11px; padding: 1px 6px; border-radius: 4px; }
figcaption { padding: 8px 10px; display: flex; flex-direction: column; gap: 2px; font-size: 12px; }
.used { color: var(--primary); font-weight: 600; }
.moreRow { display: flex; justify-content: center; }
.search { width: 220px; }
.tagbar { display: flex; flex-wrap: wrap; gap: 6px; }
.tag { border: 1px solid var(--line); background: #fff; border-radius: 999px; padding: 3px 10px; font: inherit; font-size: 12.5px; cursor: pointer; color: var(--ink-2); }
.tag.on { background: var(--primary-soft); border-color: var(--primary); color: var(--primary); }
.tag .n { color: var(--ink-3, #9ca3af); margin-inline-start: 2px; }
.bulk { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: var(--primary-soft); padding: 8px 10px; border-radius: 8px; }
.bulk .input { width: 260px; }
.choose { position: absolute; top: 6px; inset-inline-end: 6px; z-index: 1; width: 18px; height: 18px; }
.name { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tags { color: var(--primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.input.sm { height: 30px; font-size: 12.5px; }
</style>
