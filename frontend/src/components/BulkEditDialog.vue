<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { api, type BulkEdit, type Post, type SocialAccount } from "../api";
import { t, tn } from "../i18n";
import { vDialog } from "../lib/dialog";
import { PLATFORMS } from "../lib/platforms";
import { toast } from "../lib/toast";

const props = defineProps<{ ids: number[]; posts: Post[]; accounts: SocialAccount[] }>();
const emit = defineEmits<{ close: []; done: [] }>();

const amount = ref(0);
const unit = ref<"hours" | "days">("days");
const direction = ref<1 | -1>(1);
const text = ref("");
const add = ref<number[]>([]);
const remove = ref<number[]>([]);
const busy = ref(false);
const preview = ref<{ done: number[]; skipped: Record<string, string> } | null>(null);

const change = computed<BulkEdit>(() => {
  const c: BulkEdit = {};
  if (amount.value > 0) c.shift_minutes = direction.value * amount.value * (unit.value === "days" ? 1440 : 60);
  if (text.value.trim()) c.add_text = text.value.trim();
  if (add.value.length) c.add_account_ids = add.value;
  if (remove.value.length) c.remove_account_ids = remove.value;
  return c;
});
const empty = computed(() => !Object.keys(change.value).length);
watch(change, () => (preview.value = null), { deep: true });

/** The server's skip reasons, translated when we know them. */
function reason(why: string): string {
  switch (why) {
    case "Not found.": return t("Not found.");
    case "Not scheduled (a draft): no time to move.": return t("Not scheduled (a draft): no time to move.");
    case "Already has that text.": return t("Already has that text.");
    case "That would leave the post with no accounts.": return t("That would leave the post with no accounts.");
    case "Accounts already as asked.": return t("Accounts already as asked.");
    case "Post is publishing or published; it can't be edited.": return t("Post is publishing or published; it can't be edited.");
    case "scheduled_at is in the past.": return t("The new time would be in the past.");
    default: return why;
  }
}

const captionOf = (id: string) => props.posts.find((p) => p.id === Number(id))?.caption?.slice(0, 60) || `#${id}`;

function toggle(which: "add" | "remove", id: number) {
  const [list, other] = which === "add" ? [add, remove] : [remove, add];
  list.value = list.value.includes(id) ? list.value.filter((x) => x !== id) : [...list.value, id];
  other.value = other.value.filter((x) => x !== id);
}

async function run(dry: boolean) {
  busy.value = true;
  try {
    const r = await api.posts.bulkEdit({ ids: props.ids, dry_run: dry, ...change.value });
    if (dry) {
      preview.value = r;
      return;
    }
    toast(tn(r.done.length, "Changed {n} post.", "Changed {n} posts."), "good");
    const n = Object.keys(r.skipped).length;
    if (n) toast(tn(n, "{n} post was left as it was (see why in the preview).", "{n} posts were left as they were (see why in the preview)."), "info", 7000);
    emit("done");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <form v-dialog="() => emit('close')" class="card dlg stack" role="dialog" :aria-label="$t('Edit posts')" @submit.prevent="run(false)">
      <h2>{{ tn(ids.length, "Edit {n} post", "Edit {n} posts") }}</h2>
      <p class="hint">{{ $t("Each post is checked like a normal edit. Posts that are publishing or sent are left alone.") }}</p>

      <fieldset class="group">
        <legend>{{ $t("Move the time") }}</legend>
        <div class="row">
          <select v-model.number="direction" class="input" :aria-label="$t('Direction')">
            <option :value="1">{{ $t("Later by") }}</option>
            <option :value="-1">{{ $t("Earlier by") }}</option>
          </select>
          <input v-model.number="amount" class="input num" type="number" min="0" max="365" :aria-label="$t('Amount')" />
          <select v-model="unit" class="input" :aria-label="$t('Unit')">
            <option value="hours">{{ $t("hours") }}</option>
            <option value="days">{{ $t("days") }}</option>
          </select>
        </div>
      </fieldset>

      <label class="field">
        <span>{{ $t("Add to the end of the caption") }}</span>
        <input v-model="text" class="input" maxlength="500" dir="auto" :placeholder="$t('e.g. #EidSale')" />
      </label>

      <fieldset class="group">
        <legend>{{ $t("Accounts") }}</legend>
        <div class="accs">
          <div v-for="a in accounts" :key="a.id" class="acc">
            <span class="name"><bdi>{{ a.display_name || a.external_id }}</bdi> <small class="muted">{{ $t(PLATFORMS[a.platform].label) }}</small></span>
            <button type="button" class="btn sm" :class="{ on: add.includes(a.id) }" :aria-pressed="add.includes(a.id)" @click="toggle('add', a.id)">{{ $t("Add") }}</button>
            <button type="button" class="btn sm" :class="{ on: remove.includes(a.id), off: true }" :aria-pressed="remove.includes(a.id)" @click="toggle('remove', a.id)">{{ $t("Remove") }}</button>
          </div>
        </div>
      </fieldset>

      <div v-if="preview" class="preview" aria-live="polite">
        <p><b>{{ tn(preview.done.length, "{n} post will change.", "{n} posts will change.") }}</b></p>
        <ul v-if="Object.keys(preview.skipped).length" class="skips">
          <li v-for="(why, id) in preview.skipped" :key="id"><bdi dir="auto">{{ captionOf(String(id)) }}</bdi>: <span class="muted">{{ reason(why) }}</span></li>
        </ul>
      </div>

      <div class="row end">
        <button type="button" class="btn ghost" @click="emit('close')">{{ $t("Cancel") }}</button>
        <button type="button" class="btn" :disabled="empty || busy" @click="run(true)">{{ $t("Preview") }}</button>
        <button type="submit" class="btn primary" :disabled="empty || busy">{{ busy ? $t("Saving…") : $t("Apply") }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(560px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 20px; }
.dlg h2 { margin: 0; font-size: 17px; }
.group { border: 0; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 6px; }
.group legend { font-size: 13px; color: var(--ink-2); margin-bottom: 6px; padding: 0; }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.row.end { justify-content: flex-end; }
.row .input { width: auto; flex: 1 1 140px; }
.row .input.num { flex: 0 0 80px; width: 80px; }
.accs { display: flex; flex-direction: column; gap: 4px; max-height: 220px; overflow: auto; }
.acc { display: flex; align-items: center; gap: 6px; }
.acc .name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.btn.on { background: var(--primary-soft); border-color: var(--primary); color: var(--primary); }
.btn.on.off { background: var(--bad-soft); border-color: var(--bad); color: var(--bad); }
.preview { background: #f8fafc; border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; font-size: 13px; }
.preview p { margin: 0; }
.skips { margin: 6px 0 0; padding-inline-start: 18px; }
</style>
