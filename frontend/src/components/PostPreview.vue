<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { PostFormat, SocialAccount } from "../api";
import { PLATFORMS } from "../lib/platforms";

/** A rough, brand-neutral preview: how the media is framed and how much of
 *  the caption shows before it's cut. Not a pixel copy of any app. */
const props = defineProps<{
  accounts: SocialAccount[];
  format: PostFormat;
  caption: string;
  captions: Record<number, string>;
  media: { kind: "image" | "video"; preview: string }[];
}>();

const active = ref<number | null>(null);
watch(
  () => props.accounts.map((a) => a.id),
  (ids) => {
    if (active.value === null || !ids.includes(active.value)) active.value = ids[0] ?? null;
  },
  { immediate: true },
);

const account = computed(() => props.accounts.find((a) => a.id === active.value) ?? null);
const text = computed(() => {
  if (!account.value) return "";
  const own = props.captions[account.value.id];
  return own && own.trim() ? own : props.caption;
});
const vertical = computed(() => props.format === "reel" || props.format === "story");
const first = computed(() => props.media[0] ?? null);
const expanded = ref(false);
watch([active, text], () => (expanded.value = false));
</script>

<template>
  <section v-if="accounts.length" class="card block">
    <div class="head">
      <h2>{{ $t("Preview") }}</h2>
      <span class="hint">{{ $t("approximate") }}</span>
    </div>
    <div class="tabs">
      <button
        v-for="a in accounts" :key="a.id" type="button"
        :class="{ on: a.id === active }" :title="a.display_name"
        @click="active = a.id"
      >
        <span class="dot" :style="{ background: PLATFORMS[a.platform].color }" />
        {{ $t(PLATFORMS[a.platform].label) }}
      </button>
    </div>

    <div v-if="account" class="frame" :class="{ vertical }">
      <div class="who">
        <span class="avatar">{{ (account.display_name || "?").replace(/^@/, "").slice(0, 1).toUpperCase() }}</span>
        <b><bdi>{{ account.display_name || account.external_id }}</bdi></b>
      </div>
      <div v-if="first" class="media" :class="{ vertical, many: media.length > 1 }">
        <video v-if="first.kind === 'video'" :src="first.preview" muted preload="metadata" />
        <img v-else :src="first.preview" alt="" />
        <span v-if="media.length > 1" class="count">1/{{ media.length }}</span>
      </div>
      <p v-if="text && format !== 'story'" class="text" :class="{ clamp: !expanded }" dir="auto">{{ text }}</p>
      <button v-if="text && format !== 'story' && text.length > 140" type="button" class="more" @click="expanded = !expanded">
        {{ expanded ? $t("less") : $t("…more") }}
      </button>
      <p v-if="!first && !text" class="hint">{{ $t("Add a caption or media to see it here.") }}</p>
    </div>
  </section>
</template>

<style scoped>
.block { padding: 18px; display: flex; flex-direction: column; gap: 10px; }
.head { display: flex; align-items: baseline; justify-content: space-between; }
.tabs { display: flex; gap: 4px; flex-wrap: wrap; }
.tabs button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: #fff; border-radius: 999px; padding: 3px 10px; font: inherit; font-size: 12px; cursor: pointer; }
.tabs button.on { border-color: var(--primary); background: var(--primary-soft); }
.frame { border: 1px solid var(--line); border-radius: 10px; padding: 10px; display: flex; flex-direction: column; gap: 8px; background: #fff; }
.who { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.avatar { width: 26px; height: 26px; border-radius: 50%; background: var(--primary-soft); color: var(--primary); display: grid; place-items: center; font-weight: 700; font-size: 12px; }
.media { position: relative; border-radius: 6px; overflow: hidden; background: #e5e7eb; aspect-ratio: 1 / 1; }
.media.vertical { aspect-ratio: 9 / 16; max-height: 360px; margin: 0 auto; width: 100%; max-width: 202px; }
.media img, .media video { width: 100%; height: 100%; object-fit: cover; display: block; }
.count { position: absolute; top: 6px; inset-inline-end: 6px; background: rgb(0 0 0 / 60%); color: #fff; font-size: 11px; padding: 1px 6px; border-radius: 999px; }
.text { font-size: 13px; white-space: pre-wrap; word-break: break-word; }
.text.clamp { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.more { align-self: flex-start; border: 0; background: none; padding: 0; color: var(--muted); font: inherit; font-size: 12px; cursor: pointer; }
</style>
