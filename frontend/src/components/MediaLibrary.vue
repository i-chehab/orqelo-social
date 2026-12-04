<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { api, type MediaAsset } from "../api";
import { fmtDateTime } from "../lib/dates";
import { fmtDuration } from "../lib/media";
import { t } from "../i18n";
import { toast } from "../lib/toast";

/** Grid of uploaded files. "manage" mode deletes; "pick" mode selects. */
const props = defineProps<{ mode: "manage" | "pick"; exclude?: number[] }>();
const emit = defineEmits<{ pick: [assets: MediaAsset[]] }>();

const PAGE = 48;
const assets = ref<MediaAsset[]>([]);
const kind = ref<"" | "image" | "video">("");
const unused = ref(false);
const page = ref(1);
const hasMore = ref(false);
const loading = ref(false);
const picked = ref<number[]>([]);

async function load(reset = true) {
  loading.value = true;
  try {
    if (reset) page.value = 1;
    const res = await api.media.list({
      kind: kind.value || undefined, unused: unused.value || undefined, page: page.value, page_size: PAGE,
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

watch([kind, unused], () => load());
onMounted(() => load());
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
      <span class="spacer" />
      <template v-if="mode === 'pick'">
        <span class="hint">{{ $t("{n} selected", { n: picked.length }) }}</span>
        <button class="btn primary sm" :disabled="!picked.length" @click="confirmPick">{{ $t("Add to post") }}</button>
      </template>
    </div>

    <p v-if="!loading && !assets.length" class="empty">{{ $t("No files yet. Uploads from the composer show up here.") }}</p>
    <div class="grid">
      <figure
        v-for="a in assets" :key="a.id" class="item"
        :class="{ picked: picked.includes(a.id), disabled: exclude?.includes(a.id), pickable: mode === 'pick' }"
        @click="mode === 'pick' && toggle(a)"
      >
        <div class="thumb">
          <video v-if="a.kind === 'video'" :src="a.public_url" muted preload="metadata" />
          <img v-else :src="a.public_url" alt="" loading="lazy" />
          <span v-if="a.kind === 'video' && a.duration_seconds" class="dur">{{ fmtDuration(a.duration_seconds) }}</span>
          <span v-if="mode === 'pick' && picked.includes(a.id)" class="order">{{ picked.indexOf(a.id) + 1 }}</span>
          <span v-if="exclude?.includes(a.id)" class="in">{{ $t("In post") }}</span>
        </div>
        <figcaption>
          <span>{{ a.width && a.height ? `${a.width}×${a.height}` : $t(a.kind === "video" ? "Video" : "Image") }} · {{ mb(a.size_bytes) }}</span>
          <span class="muted">{{ fmtDateTime(a.created_at) }}</span>
          <span class="row">
            <span :class="a.used_in ? 'used' : 'muted'">{{ a.used_in ? $tn(a.used_in, "In {n} post", "In {n} posts") : $t("Not used") }}</span>
            <span class="spacer" />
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
</style>
