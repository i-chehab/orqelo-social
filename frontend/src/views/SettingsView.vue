<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { byWeekday, toSlots, WEEKDAYS, weekdayName } from "../lib/slots";
import { toast } from "../lib/toast";

const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
const grid = ref<Record<number, string[]>>(byWeekday([]));
const timezone = ref(browserTz);
const adding = ref<Record<number, string>>({});
const loading = ref(true);
const saving = ref(false);
const dirty = ref(false);

const total = computed(() => WEEKDAYS.reduce((n, d) => n + grid.value[d].length, 0));

onMounted(async () => {
  try {
    const slots = await api.queue.slots();
    grid.value = byWeekday(slots);
    if (slots[0]) timezone.value = slots[0].timezone;
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    loading.value = false;
  }
});

function add(day: number) {
  const t = adding.value[day];
  if (!t) return;
  grid.value[day] = [...new Set([...grid.value[day], t])].sort();
  adding.value[day] = "";
  dirty.value = true;
}

function remove(day: number, t: string) {
  grid.value[day] = grid.value[day].filter((x) => x !== t);
  dirty.value = true;
}

function copyToWeekdays(day: number) {
  for (const d of [0, 1, 2, 3, 4]) grid.value[d] = [...grid.value[day]];
  dirty.value = true;
}

async function save() {
  saving.value = true;
  try {
    grid.value = byWeekday(await api.queue.saveSlots(toSlots(grid.value, timezone.value)));
    dirty.value = false;
    toast("Posting times saved.", "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>Settings</h1>
        <p>Workspace preferences for posting.</p>
      </div>
    </div>

    <section class="card block stack">
      <div class="row">
        <div>
          <h2>Posting times</h2>
          <p class="muted small">
            "Add to queue" in the composer picks the next of these times that the post's accounts aren't already using.
          </p>
        </div>
        <span class="spacer" />
        <button class="btn primary" :disabled="!dirty || saving" @click="save">{{ saving ? "Saving…" : "Save" }}</button>
      </div>
      <p class="hint">
        Times are in <b>{{ timezone }}</b>.
        <button v-if="timezone !== browserTz" class="linkish" @click="timezone = browserTz; dirty = true">Use my time zone ({{ browserTz }})</button>
      </p>

      <p v-if="loading" class="muted">Loading…</p>
      <div v-else class="days">
        <div v-for="d in WEEKDAYS" :key="d" class="day">
          <div class="dname">{{ weekdayName(d) }}</div>
          <div class="times">
            <span v-for="t in grid[d]" :key="t" class="time">
              {{ t }}
              <button :aria-label="`Remove ${t}`" @click="remove(d, t)">✕</button>
            </span>
            <span v-if="!grid[d].length" class="none">—</span>
          </div>
          <div class="add">
            <input v-model="adding[d]" type="time" class="input" :aria-label="`Add a time on ${weekdayName(d)}`" @keydown.enter="add(d)" />
            <button class="btn sm" :disabled="!adding[d]" @click="add(d)">Add</button>
            <button v-if="d === 0 && grid[0].length" class="btn ghost sm" title="Copy Monday's times to Tuesday–Friday" @click="copyToWeekdays(0)">Copy to weekdays</button>
          </div>
        </div>
      </div>
      <p class="hint">{{ total }} posting time{{ total === 1 ? "" : "s" }} per week.</p>
    </section>
  </main>
</template>

<style scoped>
.block { padding: 18px; }
.small { font-size: 13px; margin-top: 2px; }
.days { display: flex; flex-direction: column; }
.day { display: grid; grid-template-columns: 120px 1fr auto; gap: 12px; align-items: center; padding: 10px 0; border-top: 1px solid var(--line); }
.dname { font-weight: 600; }
.times { display: flex; flex-wrap: wrap; gap: 6px; }
.time { display: inline-flex; align-items: center; gap: 4px; padding: 3px 4px 3px 10px; background: var(--primary-soft); color: var(--primary); border-radius: 999px; font-weight: 600; font-size: 13px; }
.time button { border: 0; background: transparent; color: inherit; cursor: pointer; font-size: 11px; width: 18px; height: 18px; border-radius: 50%; }
.time button:hover { background: rgb(15 118 110 / 15%); }
.none { color: var(--muted); }
.add { display: flex; gap: 6px; align-items: center; }
.add .input { width: 120px; min-height: 30px; padding: 3px 8px; }
.linkish { border: 0; background: none; color: var(--primary); text-decoration: underline; cursor: pointer; font: inherit; padding: 0; }
@media (max-width: 700px) {
  .day { grid-template-columns: 1fr; gap: 6px; }
}
</style>
