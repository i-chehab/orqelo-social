<script setup lang="ts">
import { ref } from "vue";
import { api, type CalendarNote, type NoteColor } from "../api";
import { t } from "../i18n";
import { vDialog } from "../lib/dialog";
import { toast } from "../lib/toast";

const props = defineProps<{ note: CalendarNote | null; day: string }>();
const emit = defineEmits<{ close: []; saved: [] }>();

const COLORS: NoteColor[] = ["blue", "green", "amber", "red", "purple", "gray"];
const COLOR_LABELS: Record<NoteColor, string> = {
  blue: "Blue", green: "Green", amber: "Amber", red: "Red", purple: "Purple", gray: "Gray",
};
const title = ref(props.note?.title ?? "");
const start = ref(props.note?.start_date ?? props.day);
const end = ref(props.note?.end_date ?? props.day);
const color = ref<NoteColor>(props.note?.color ?? "blue");
const busy = ref(false);
const error = ref("");

async function save() {
  busy.value = true;
  error.value = "";
  try {
    const body = { title: title.value, start_date: start.value, end_date: end.value < start.value ? start.value : end.value, color: color.value };
    if (props.note) await api.notes.update(props.note.id, body);
    else await api.notes.create(body);
    emit("saved");
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}

async function remove() {
  if (!props.note) return;
  busy.value = true;
  try {
    await api.notes.remove(props.note.id);
    toast(t("Note deleted."), "good");
    emit("saved");
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <form v-dialog="() => emit('close')" class="card dlg stack" role="dialog"
          :aria-label="note ? $t('Edit note') : $t('Add a note')" @submit.prevent="save">
      <h2>{{ note ? $t("Edit note") : $t("Add a note") }}</h2>
      <p class="hint">{{ $t("Mark holidays, campaigns or launches on the calendar. Notes aren't posted anywhere.") }}</p>
      <label class="field">
        <span>{{ $t("Title") }}</span>
        <input v-model="title" class="input" maxlength="80" dir="auto" required :placeholder="$t('e.g. Ramadan, Summer sale')" />
      </label>
      <div class="two">
        <label class="field"><span>{{ $t("From") }}</span><input v-model="start" class="input" type="date" required /></label>
        <label class="field"><span>{{ $t("To") }}</span><input v-model="end" class="input" type="date" :min="start" /></label>
      </div>
      <fieldset class="colors">
        <legend>{{ $t("Color") }}</legend>
        <label v-for="c in COLORS" :key="c" class="sw" :class="['n-' + c, { on: color === c }]" :title="$t(COLOR_LABELS[c])">
          <input v-model="color" type="radio" name="note-color" :value="c" :aria-label="$t(COLOR_LABELS[c])" />
        </label>
      </fieldset>
      <p v-if="error" class="error-text">{{ error }}</p>
      <div class="row">
        <button class="btn primary" type="submit" :disabled="busy || !title.trim()">{{ $t("Save") }}</button>
        <button class="btn ghost" type="button" @click="emit('close')">{{ $t("Cancel") }}</button>
        <span class="spacer" />
        <button v-if="note" class="btn ghost danger" type="button" :disabled="busy" @click="remove">{{ $t("Delete") }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.35); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(440px, 100%); padding: 20px; }
.dlg h2 { margin: 0; font-size: 17px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.colors { border: 0; padding: 0; margin: 0; display: flex; gap: 8px; align-items: center; }
.colors legend { font-size: 13px; color: var(--ink-2); margin-bottom: 6px; padding: 0; }
.sw { width: 26px; height: 26px; border-radius: 50%; cursor: pointer; display: grid; place-items: center; outline-offset: 2px; }
.sw input { opacity: 0; width: 100%; height: 100%; margin: 0; cursor: pointer; }
.sw.on { outline: 2px solid var(--ink); }
.sw:has(input:focus-visible) { outline: 2px solid var(--primary); }
</style>
