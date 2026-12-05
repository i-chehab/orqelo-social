<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, ApiError, type BioPage, type MediaAsset } from "../api";
import { t } from "../i18n";
import { toast } from "../lib/toast";
import { vDialog } from "../lib/dialog";
import MediaLibrary from "./MediaLibrary.vue";

const page = ref<BioPage | null>(null);
const busy = ref(false);
const errors = ref<Record<string, unknown>>({});
const picking = ref(false);
const postClicks = computed(() => Object.entries(page.value?.clicks ?? {})
  .filter(([k]) => k.startsWith("post:")).reduce((n, [, v]) => n + v, 0));

onMounted(async () => {
  try {
    page.value = await api.bio.get();
  } catch (e) {
    toast((e as Error).message, "bad");
  }
});

function addLink() {
  page.value!.links.push({ title: "", url: "https://" });
}
function move(i: number, d: -1 | 1) {
  const l = page.value!.links;
  const j = i + d;
  if (j < 0 || j >= l.length) return;
  [l[i], l[j]] = [l[j], l[i]];
}
function pickAvatar(a: MediaAsset[]) {
  if (a[0]) page.value!.avatar_url = a[0].public_url;
  picking.value = false;
}

async function save() {
  if (!page.value) return;
  busy.value = true;
  errors.value = {};
  try {
    const { public_url: _u, clicks: _c, ...body } = page.value;
    page.value = await api.bio.save({ ...body, links: body.links.filter((l) => l.title.trim() || l.url.trim() !== "https://") });
    toast(t("Saved."), "good");
  } catch (e) {
    if (e instanceof ApiError) errors.value = e.fields;
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}
const err = (k: string) => {
  const v = errors.value[k];
  return Array.isArray(v) && typeof v[0] === "string" ? v.join(" ") : v ? JSON.stringify(v) : "";
};
</script>

<template>
  <section id="bio" class="card block stack">
    <div>
      <h2>{{ $t("Link in bio") }}</h2>
      <p class="muted small">{{ $t("A simple public page with your links and latest posts, to put in your Instagram or TikTok bio. Links to your own sites get tracking tags; we only count clicks, nothing about visitors.") }}</p>
    </div>
    <p v-if="!page" class="muted">{{ $t("Loading…") }}</p>
    <form v-else class="stack" @submit.prevent="save">
      <label class="check"><input v-model="page.enabled" type="checkbox" /> {{ $t("Page is public") }}</label>
      <div class="two">
        <label class="field"><span>{{ $t("Address") }}</span>
          <div class="slug" dir="ltr"><span class="muted">/l/</span><input v-model="page.slug" class="input" maxlength="40" placeholder="acme-coffee" /></div>
          <small v-if="err('slug')" class="error-text">{{ err("slug") }}</small>
        </label>
        <label class="field"><span>{{ $t("Language") }}</span>
          <select v-model="page.language" class="input"><option value="en">English</option><option value="ar">العربية</option></select>
        </label>
      </div>
      <label class="field"><span>{{ $t("Title") }}</span><input v-model="page.title" class="input" maxlength="80" dir="auto" /></label>
      <label class="field"><span>{{ $t("Short bio") }}</span><textarea v-model="page.bio" class="input" rows="2" maxlength="300" dir="auto" /></label>
      <div class="row avatar">
        <img v-if="page.avatar_url" :src="page.avatar_url" alt="" />
        <button type="button" class="btn sm" @click="picking = true">{{ page.avatar_url ? $t("Change picture") : $t("Pick a picture") }}</button>
        <button v-if="page.avatar_url" type="button" class="btn ghost sm" @click="page.avatar_url = ''">{{ $t("Remove") }}</button>
      </div>
      <h3>{{ $t("Links") }}</h3>
      <ol class="links">
        <li v-for="(l, i) in page.links" :key="l.id ?? 'new' + i">
          <input v-model="l.title" class="input" maxlength="80" dir="auto" :placeholder="$t('Title')" :aria-label="$t('Link {n} title', { n: i + 1 })" />
          <input v-model="l.url" class="input" dir="ltr" maxlength="500" :aria-label="$t('Link {n} address', { n: i + 1 })" />
          <span v-if="l.id && page.clicks[l.id]" class="muted small nowrap">{{ $tn(page.clicks[l.id], "{n} click", "{n} clicks") }}</span>
          <button type="button" class="btn ghost sm" :aria-label="$t('Move up')" :disabled="i === 0" @click="move(i, -1)">↑</button>
          <button type="button" class="btn ghost sm" :aria-label="$t('Move down')" :disabled="i === page.links.length - 1" @click="move(i, 1)">↓</button>
          <button type="button" class="btn ghost sm danger" :aria-label="$t('Remove')" @click="page.links.splice(i, 1)">✕</button>
        </li>
      </ol>
      <small v-if="err('links')" class="error-text">{{ err("links") }}</small>
      <div class="row"><button type="button" class="btn sm" :disabled="page.links.length >= 20" @click="addLink">+ {{ $t("Add a link") }}</button></div>
      <label class="check"><input v-model="page.show_recent_posts" type="checkbox" /> {{ $t("Show my latest posts") }}
        <span v-if="postClicks" class="muted small">· {{ $tn(postClicks, "{n} click", "{n} clicks") }}</span></label>
      <div class="row">
        <button class="btn primary" type="submit" :disabled="busy">{{ $t("Save") }}</button>
        <a v-if="page.public_url && page.enabled" :href="page.public_url" target="_blank" rel="noopener" class="btn ghost">{{ $t("Open page") }} ↗</a>
        <span v-if="page.public_url" class="muted small" dir="ltr">{{ page.public_url }}</span>
      </div>
      <p class="hint">{{ $t("Clicks are for the last 30 days.") }}</p>
    </form>
    <div v-if="picking" class="scrim" @click.self="picking = false">
      <div v-dialog="() => (picking = false)" class="modal card" role="dialog" :aria-label="$t('Pick a picture')">
        <MediaLibrary mode="pick" @pick="pickAvatar" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.two { display: grid; grid-template-columns: 2fr 1fr; gap: 10px; }
.slug { display: flex; align-items: center; gap: 4px; }
.avatar img { width: 48px; height: 48px; border-radius: 50%; object-fit: cover; }
h3 { margin: 6px 0 0; font-size: 14px; }
.links { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.links li { display: grid; grid-template-columns: 1fr 1.4fr auto auto auto auto; gap: 6px; align-items: center; }
.nowrap { white-space: nowrap; }
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.modal { width: min(900px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 16px; }
</style>
