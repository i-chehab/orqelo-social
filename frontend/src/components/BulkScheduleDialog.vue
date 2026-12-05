<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { api, ApiError, type MediaAsset, type PostFormat, type SocialAccount } from "../api";
import { tn } from "../i18n";
import { fmtDateTime, fromLocalInput, toLocalInput } from "../lib/dates";
import { vDialog } from "../lib/dialog";
import { FORMAT_LABELS } from "../lib/platforms";
import { toast } from "../lib/toast";
import PlatformLabel from "./PlatformLabel.vue";

const props = defineProps<{ assets: MediaAsset[] }>();
const emit = defineEmits<{ close: [] }>();
const router = useRouter();

const accounts = ref<SocialAccount[]>([]);
const selected = ref<number[]>([]);
const format = ref<PostFormat>("feed");
const shared = ref("");
const captions = reactive<Record<number, string>>({});
const mode = ref<"queue" | "interval" | "draft">("queue");
const start = ref(toLocalInput(new Date(Date.now() + 86_400_000).toISOString()));
const every = ref(24);
const times = ref<(string | null)[] | null>(null);
const errors = ref<Record<string, unknown> | null>(null);
const message = ref("");
const busy = ref(false);

const FORMATS: PostFormat[] = ["feed", "reel", "story"];
const usable = computed(() => accounts.value.filter((a) => a.status === "active"));

function body(dryRun: boolean) {
  return {
    account_ids: selected.value, format: format.value, mode: mode.value, dry_run: dryRun,
    items: props.assets.map((a) => ({ media_ids: [a.id], caption: (captions[a.id] ?? "").trim() || shared.value })),
    ...(mode.value === "interval" ? { start: fromLocalInput(start.value) ?? "", every_hours: every.value } : {}),
  };
}

function showError(e: unknown) {
  errors.value = null;
  message.value = "";
  if (e instanceof ApiError) {
    const d = e.fields;
    if (d.items && typeof d.items === "object" && !Array.isArray(d.items)) errors.value = d.items as Record<string, unknown>;
    else message.value = e.message;
  } else message.value = (e as Error).message;
}

async function preview() {
  times.value = null;
  if (!selected.value.length || mode.value === "draft") return;
  try {
    times.value = (await api.posts.bulkCreate(body(true))).times;
    message.value = "";
  } catch (e) {
    showError(e);
  }
}

async function create() {
  busy.value = true;
  try {
    const r = await api.posts.bulkCreate(body(false));
    toast(tn(r.created.length, "1 post created.", "{n} posts created."), "good");
    emit("close");
    router.push({ name: "posts", query: { view: mode.value === "draft" ? "list" : "calendar", ...(mode.value === "draft" ? { tab: "drafts" } : {}) } });
  } catch (e) {
    showError(e);
  } finally {
    busy.value = false;
  }
}

function itemError(i: number): string {
  const e = errors.value?.[String(i)];
  if (!e) return "";
  const flat = (v: unknown): string[] => typeof v === "string" ? [v] : Array.isArray(v) ? v.flatMap(flat)
    : v && typeof v === "object" ? Object.values(v).flatMap(flat) : [];
  return flat(e).join(" ");
}

watch([selected, mode, start, every], () => preview(), { deep: true });
onMounted(async () => {
  accounts.value = (await api.accounts.list()).results;
  if (usable.value.length === 1) selected.value = [usable.value[0].id];
});
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <section v-dialog="() => emit('close')" class="card dlg stack" role="dialog" :aria-label="$t('Schedule several posts')">
      <h2>{{ $tn(assets.length, "Schedule 1 file as a post", "Schedule {n} files as {n} posts") }}</h2>
      <div class="field">
        <span>{{ $t("Post to") }}</span>
        <div class="chips">
          <button v-for="a in usable" :key="a.id" type="button" class="chip" :class="{ on: selected.includes(a.id) }" :aria-pressed="selected.includes(a.id)"
                  @click="selected = selected.includes(a.id) ? selected.filter((x) => x !== a.id) : [...selected, a.id]">
            <PlatformLabel :platform="a.platform" :name="a.display_name || a.external_id" />
          </button>
        </div>
      </div>
      <div class="two">
        <label class="field"><span>{{ $t("Format") }}</span>
          <select v-model="format" class="input"><option v-for="f in FORMATS" :key="f" :value="f">{{ $t(FORMAT_LABELS[f]) }}</option></select>
        </label>
        <label class="field"><span>{{ $t("When") }}</span>
          <select v-model="mode" class="input">
            <option value="queue">{{ $t("Next free times in my queue") }}</option>
            <option value="interval">{{ $t("Start at a time, then every few hours") }}</option>
            <option value="draft">{{ $t("Save as drafts") }}</option>
          </select>
        </label>
      </div>
      <div v-if="mode === 'interval'" class="two">
        <label class="field"><span>{{ $t("First post") }}</span><input v-model="start" type="datetime-local" class="input" /></label>
        <label class="field"><span>{{ $t("Then every (hours)") }}</span><input v-model.number="every" type="number" min="1" max="720" class="input" /></label>
      </div>
      <label class="field">
        <span>{{ $t("Caption for all (optional)") }}</span>
        <textarea v-model="shared" class="input" rows="2" dir="auto" />
      </label>
      <ol class="items">
        <li v-for="(a, i) in assets" :key="a.id" :class="{ bad: itemError(i) }">
          <img v-if="a.kind === 'image'" :src="a.public_url" alt="" />
          <span v-else class="vid">▶</span>
          <div class="grow">
            <input v-model="captions[a.id]" class="input" dir="auto" :placeholder="shared || $t('Own caption (optional)')" :aria-label="$t('Caption for file {n}', { n: i + 1 })" />
            <small v-if="itemError(i)" class="error-text">{{ itemError(i) }}</small>
            <small v-else-if="times?.[i]" class="muted">{{ fmtDateTime(times[i]!) }}</small>
          </div>
        </li>
      </ol>
      <p v-if="message" class="error-text">{{ message }}</p>
      <div class="row">
        <button class="btn primary" :disabled="busy || !selected.length" @click="create">{{ mode === "draft" ? $t("Save drafts") : $t("Schedule") }}</button>
        <button class="btn ghost" @click="emit('close')">{{ $t("Cancel") }}</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(640px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 20px; }
.dlg h2 { margin: 0; font-size: 17px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-flex; align-items: center; padding: 6px 10px; border: 1px solid var(--line-2); border-radius: 999px; background: #fff; font: inherit; cursor: pointer; }
.chip.on { border-color: var(--primary); background: var(--primary-soft); box-shadow: inset 0 0 0 1px var(--primary); }
.items { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.items li { display: flex; gap: 10px; align-items: center; }
.items li.bad img, .items li.bad .vid { outline: 2px solid var(--bad); }
.items img, .vid { width: 48px; height: 48px; object-fit: cover; border-radius: 6px; background: #111; color: #fff; display: grid; place-items: center; flex: none; }
.grow { flex: 1; display: flex; flex-direction: column; gap: 2px; }
</style>
