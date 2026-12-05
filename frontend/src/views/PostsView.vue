<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type CalendarNote, type Post, type SocialAccount, type TargetStatus } from "../api";
import PlatformLabel from "../components/PlatformLabel.vue";
import NoteDialog from "../components/NoteDialog.vue";
import PostDetail from "../components/PostDetail.vue";
import BulkEditDialog from "../components/BulkEditDialog.vue";
import GettingStarted from "../components/GettingStarted.vue";
import { notePart, notesByDay } from "../lib/notes";
import { seasonsBetween, seasonsByDay, type Season } from "../lib/seasons";
import StatusBadge from "../components/StatusBadge.vue";
import { addMonths, fmtDateTime, fmtMonth, fmtTime, monthGrid, sameDay, startOfMonth } from "../lib/dates";
import { calendarKey, dayKey, sameTimeOnDay, startOfDayIn, timeZone, todayIn } from "../lib/tz";
import { FORMAT_LABELS, PLATFORMS, STATUS_TONE } from "../lib/platforms";
import { weekdayName } from "../lib/slots";
import { toast } from "../lib/toast";
import { attention, refreshAttention } from "../lib/attention";
import { t, tn } from "../i18n";
import { serverConfig } from "../lib/config";

const route = useRoute();
const router = useRouter();

type View = "calendar" | "list";
type Tab = "upcoming" | "approval" | "returned" | "drafts" | "failed" | "published" | "inbox";
const ALL_TABS: { id: Tab; label: string; params: { status?: TargetStatus; unscheduled?: boolean; approval?: "pending" | "rejected" } }[] = [
  { id: "upcoming", label: "Scheduled", params: { status: "scheduled" } },
  { id: "approval", label: "Waiting for approval", params: { approval: "pending" } },
  { id: "returned", label: "Sent back", params: { approval: "rejected" } },
  { id: "drafts", label: "Drafts", params: { unscheduled: true } },
  { id: "failed", label: "Failed", params: { status: "failed" } },
  { id: "inbox", label: "In app inbox", params: { status: "in_inbox" } },
  { id: "published", label: "Published", params: { status: "published" } },
];
const WEEKDAYS = computed(() => Array.from({ length: 7 }, (_, i) => weekdayName(i, "short")));

const view = computed<View>(() => (route.query.view === "list" ? "list" : "calendar"));
// Approval tabs only where approval is in use (or something is still waiting).
const TABS = computed(() => ALL_TABS.filter((x) =>
  !["approval", "returned"].includes(x.id) || serverConfig.value?.require_approval
  || (x.id === "approval" ? !!attention.value?.approvals : !!attention.value?.rejected)));
const tab = computed<Tab>(() => (ALL_TABS.some((t) => t.id === route.query.tab) ? (route.query.tab as Tab) : "upcoming"));
const month = ref(startOfMonth(todayIn()));
const posts = ref<Post[]>([]);
const loading = ref(false);
const error = ref("");
const open = ref<Post | null>(null);
// Calendar days are days in the business time zone.
const today = computed(() => todayIn(timeZone.value));

const days = computed(() => monthGrid(month.value));
const byDay = computed(() => {
  const map = new Map<string, Post[]>();
  for (const p of posts.value) {
    if (!p.scheduled_at) continue;
    const key = dayKey(p.scheduled_at);
    if (!map.has(key)) map.set(key, []);
    map.get(key)!.push(p);
  }
  for (const list of map.values()) list.sort((a, b) => a.scheduled_at!.localeCompare(b.scheduled_at!));
  return map;
});

function setQuery(q: Record<string, string | undefined>) {
  router.replace({ query: { ...route.query, ...q } });
}

/** One status for the whole post: the "worst" target wins, so failures stand out. */
function overall(p: Post): TargetStatus {
  const order: TargetStatus[] = ["failed", "publishing", "processing", "queued", "in_inbox", "scheduled", "draft", "published", "cancelled"];
  return order.find((s) => p.targets.some((t) => t.status === s)) ?? "draft";
}

function approvalText(p: Post): string {
  return p.approval === "pending" ? t("Waiting for approval") : p.approval === "rejected" ? t("Sent back") : "";
}

const notes = ref<CalendarNote[]>([]);
const noteDays = computed(() => notesByDay(notes.value, days.value.map(calendarKey)));
// Holidays the workspace chose in Settings, worked out in the browser.
const seasonDays = computed(() => {
  const keys = days.value.map(calendarKey);
  const chosen = serverConfig.value?.calendar_seasons ?? [];
  return seasonsByDay(seasonsBetween(keys[0], keys[keys.length - 1], chosen), keys);
});
const seasonTitle = (s: Season) => (s.approx ? t("{name} (approximate date)", { name: t(s.title) }) : t(s.title));
const noteEdit = ref<{ note: CalendarNote | null; day: string } | null>(null);
// Phones: tapping a day lists its posts under the grid (the bars are too small to tap).
const pickedDay = ref(calendarKey(todayIn()));
const pickedPosts = computed(() => byDay.value.get(pickedDay.value) ?? []);
const pickedNotes = computed(() => noteDays.value.get(pickedDay.value) ?? []);
const pickedLabel = computed(() => {
  const [y, m, d] = pickedDay.value.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
});
function onNotesSaved() {
  noteEdit.value = null;
  load();
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    if (view.value === "calendar") {
      const grid = days.value;
      const from = startOfDayIn(grid[0]);
      const to = startOfDayIn(new Date(grid[41].getFullYear(), grid[41].getMonth(), grid[41].getDate() + 1));
      const [res, ns] = await Promise.all([
        api.posts.list({ from: from.toISOString(), to: to.toISOString(), page_size: 500 }),
        api.notes.list(calendarKey(grid[0]), calendarKey(grid[41])).catch(() => [] as CalendarNote[]),
      ]);
      posts.value = res.results;
      notes.value = ns;
    } else {
      const t = ALL_TABS.find((x) => x.id === tab.value)!;
      const filters = { q: search.value.trim() || undefined, account: accountFilter.value || undefined };
      posts.value = (await api.posts.list({ ...t.params, ...filters, page_size: 100 })).results;
      picked.value = picked.value.filter((id) => posts.value.some((p) => p.id === id));
      if (tab.value === "upcoming") posts.value.sort((a, b) => (a.scheduled_at ?? "").localeCompare(b.scheduled_at ?? ""));
    }
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

async function openPost(id: number) {
  if (!Number.isInteger(id) || id <= 0) return setQuery({ open: undefined });
  if (open.value?.id === id) return;
  const found = posts.value.find((p) => p.id === id);
  try {
    open.value = found ?? (await api.posts.get(id));
  } catch {
    toast(t("That post doesn't exist any more."), "bad");
    setQuery({ open: undefined });
  }
}

function select(p: Post) {
  open.value = p;
  setQuery({ open: String(p.id) });
}

function close() {
  open.value = null;
  setQuery({ open: undefined });
}

function onChanged(updated: Post | null) {
  if (updated) open.value = updated;
  else close();
  load();
  refreshAttention();
}

// ------------------------------------------- list: search, filter, bulk
const search = ref("");
const accountFilter = ref<number | 0>(0);
const accounts = ref<SocialAccount[]>([]);
const picked = ref<number[]>([]);
const bulkBusy = ref(false);
const bulkEditing = ref(false);
let searchTimer: number | undefined;
watch(search, () => { window.clearTimeout(searchTimer); searchTimer = window.setTimeout(load, 300); });
watch(accountFilter, () => load());
watch(tab, () => (picked.value = []));
const allPicked = computed(() => posts.value.length > 0 && picked.value.length === posts.value.length);
function togglePickAll() {
  picked.value = allPicked.value ? [] : posts.value.map((p) => p.id);
}

async function bulk(action: "cancel" | "delete") {
  const n = picked.value.length;
  const ask = action === "delete"
    ? tn(n, "Delete {n} post? This can't be undone.", "Delete {n} posts? This can't be undone.")
    : tn(n, "Cancel {n} post?", "Cancel {n} posts?");
  if (!n || !window.confirm(ask)) return;
  bulkBusy.value = true;
  try {
    const r = await api.posts.bulk(action, picked.value);
    const skipped = Object.keys(r.skipped).length;
    toast(action === "delete" ? tn(r.done.length, "Deleted {n} post.", "Deleted {n} posts.")
      : tn(r.done.length, "Cancelled {n} post.", "Cancelled {n} posts."), "good");
    if (skipped) toast(tn(skipped, "{n} post was skipped: it's publishing or already sent.", "{n} posts were skipped: they're publishing or already sent."), "info", 7000);
    picked.value = [];
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    bulkBusy.value = false;
    load();
    refreshAttention();
  }
}

// ------------------------------------------------- drag to another day
const MOVABLE = ["draft", "scheduled", "failed", "cancelled"];
/** Only posts with nothing sent or in flight can move. */
const movable = (p: Post) => !!p.scheduled_at && p.targets.every((t) => MOVABLE.includes(t.status));
const dragging = ref<Post | null>(null);
const dropDay = ref<string | null>(null);

function onDragStart(e: DragEvent, p: Post) {
  if (!movable(p)) return e.preventDefault();
  dragging.value = p;
  e.dataTransfer?.setData("text/plain", String(p.id));
  if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
}

function onDragOver(e: DragEvent, d: Date) {
  if (!dragging.value) return;
  e.preventDefault();
  dropDay.value = calendarKey(d);
}

async function onDrop(d: Date) {
  const p = dragging.value;
  dragging.value = null;
  dropDay.value = null;
  if (!p?.scheduled_at || dayKey(p.scheduled_at) === calendarKey(d)) return;
  const when = sameTimeOnDay(p.scheduled_at, d);
  if (when.getTime() < Date.now()) return toast(t("That time has already passed."), "bad");
  try {
    await api.posts.update(p.id, { scheduled_at: when.toISOString() });
    toast(t("Moved to {when}.", { when: fmtDateTime(when.toISOString()) }), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  }
  await load();
}

/** Keyboard alternative to dragging: Shift + arrows move a post by a day (←/→)
 * or a week (↑/↓). Arrows follow the page direction in Arabic. */
const KEY_STEP: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
async function onEventKey(e: KeyboardEvent, p: Post) {
  // Shift, not Alt: Alt+←/→ is the browser's Back/Forward on Windows and Linux.
  if (!e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || !(e.key in KEY_STEP) || !p.scheduled_at) return;
  e.preventDefault();
  if (!movable(p)) return toast(t("This post can't be moved: it's publishing or already sent."), "bad");
  const rtl = document.documentElement.dir === "rtl";
  const step = e.key === "ArrowLeft" || e.key === "ArrowRight" ? KEY_STEP[e.key] * (rtl ? -1 : 1) : KEY_STEP[e.key];
  const [y, m, d] = dayKey(p.scheduled_at).split("-").map(Number);
  const target = new Date(y, m - 1, d + step);
  dragging.value = p;
  await onDrop(target);
  if (target.getMonth() !== month.value.getMonth() && !days.value.some((x) => calendarKey(x) === calendarKey(target)))
    month.value = startOfMonth(target);
  await nextTick();
  document.querySelector<HTMLElement>(`.ev[data-post-id="${p.id}"]`)?.focus();
}

function shiftMonth(n: number) {
  month.value = addMonths(month.value, n);
}

watch([view, tab, month, timeZone], load);
// Links into this page (notifications, analytics) may change ?open= while it's open.
watch(() => route.query.open, (id) => {
  if (id) openPost(Number(id));
  else open.value = null;
});
onMounted(async () => {
  api.accounts.list().then((r) => (accounts.value = r.results)).catch(() => {});
  await load();
  if (route.query.open) openPost(Number(route.query.open));
});
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Posts") }}</h1>
        <p>{{ $t("Everything scheduled, sent and waiting.") }}</p>
      </div>
      <span class="spacer" />
      <RouterLink to="/import" class="btn">{{ $t("Import CSV") }}</RouterLink>
      <div class="seg" role="tablist" :aria-label="$t('View')">
        <button :class="{ on: view === 'calendar' }" @click="setQuery({ view: undefined })">{{ $t("Calendar") }}</button>
        <button :class="{ on: view === 'list' }" @click="setQuery({ view: 'list' })">{{ $t("List") }}</button>
      </div>
    </div>

    <GettingStarted />
    <div v-if="attention && attention.total" class="attention" role="status">
      <span class="mark" aria-hidden="true">!</span>
      <span v-if="attention.failed_posts">
        {{ $tn(attention.failed_posts, "{n} post failed in the last 7 days.", "{n} posts failed in the last 7 days.") }}
        <RouterLink :to="{ name: 'problems' }">{{ $t("See why and fix") }}</RouterLink>
      </span>
      <span v-if="attention.approvals">
        {{ $tn(attention.approvals, "{n} post is waiting for your approval.", "{n} posts are waiting for your approval.") }}
        <RouterLink :to="{ name: 'posts', query: { view: 'list', tab: 'approval' } }">{{ $t("Review") }}</RouterLink>
      </span>
      <span v-if="attention.rejected">
        {{ $tn(attention.rejected, "{n} of your posts was sent back.", "{n} of your posts were sent back.") }}
        <RouterLink :to="{ name: 'posts', query: { view: 'list', tab: 'returned' } }">{{ $t("See why") }}</RouterLink>
      </span>
      <span v-if="attention.reconnect.length">
        {{ $tn(attention.reconnect.length, "{n} account needs reconnecting:", "{n} accounts need reconnecting:") }}
        {{ attention.reconnect.map((a) => a.display_name || a.platform).join(", ") }}.
        <RouterLink to="/accounts">{{ $t("Reconnect") }}</RouterLink>
      </span>
    </div>

    <p v-if="error" class="error-text">{{ $t("Couldn't load posts: {error}", { error }) }}</p>

    <!-- calendar -->
    <section v-if="view === 'calendar'" class="card cal">
      <div class="cal-head">
        <button class="btn ghost sm" :aria-label="$t('Previous month')" @click="shiftMonth(-1)"><span class="flip">‹</span></button>
        <h2>{{ fmtMonth(month) }}</h2>
        <button class="btn ghost sm" :aria-label="$t('Next month')" @click="shiftMonth(1)"><span class="flip">›</span></button>
        <button class="btn sm" @click="month = startOfMonth(todayIn())">{{ $t("Today") }}</button>
        <span class="spacer" />
        <button class="btn sm" @click="noteEdit = { note: null, day: calendarKey(todayIn()) }">{{ $t("Add a note") }}</button>
        <span v-if="loading" class="muted">{{ $t("Loading…") }}</span>
      </div>
      <p class="hint drag-hint">{{ $t("Drag a scheduled post to another day to move it, or focus it and press Shift + arrow keys.") }}</p>
      <div class="grid">
        <div v-for="w in WEEKDAYS" :key="w" class="wd">{{ w }}</div>
        <div
          v-for="(d, i) in days" :key="d.toISOString()" class="day"
          :class="{ out: d.getMonth() !== month.getMonth(), today: sameDay(d, today), drop: dropDay === calendarKey(d), picked: pickedDay === calendarKey(d) }"
          @click="pickedDay = calendarKey(d)"
          @dragover="onDragOver($event, d)" @dragleave="dropDay = null" @drop.prevent="onDrop(d)"
        >
          <span class="num">{{ d.getDate() }}</span>
          <span
            v-for="s in seasonDays.get(calendarKey(d)) ?? []" :key="s.key"
            class="season" :class="['s-' + s.set, 'p-' + notePart({ id: 0, title: '', color: 'gray', start_date: s.start, end_date: s.end }, calendarKey(d))]"
            :title="seasonTitle(s)" dir="auto"
          >{{ i % 7 === 0 || calendarKey(d) === s.start ? $t(s.title) : "\u00a0" }}</span>
          <button
            v-for="n in noteDays.get(calendarKey(d)) ?? []" :key="'n' + n.id"
            class="note" :class="['n-' + n.color, 'p-' + notePart(n, calendarKey(d))]" dir="auto"
            :title="n.title" :aria-label="$t('Note: {note}', { note: n.title })"
            @click="noteEdit = { note: n, day: calendarKey(d) }"
          >{{ i % 7 === 0 || ["start", "single"].includes(notePart(n, calendarKey(d))) ? n.title : "\u00a0" }}</button>
          <button
            v-for="p in byDay.get(calendarKey(d)) ?? []" :key="p.id"
            class="ev" :class="[STATUS_TONE[overall(p)], { movable: movable(p), waiting: p.approval === 'pending', returned: p.approval === 'rejected' }]"
            :title="approvalText(p) ? `${approvalText(p)} · ${p.caption}` : p.caption"
            :draggable="movable(p)" @dragstart="onDragStart($event, p)" @dragend="dragging = null; dropDay = null"
            :data-post-id="p.id"
            :aria-label="[fmtDateTime(p.scheduled_at!), approvalText(p), p.caption || $t(FORMAT_LABELS[p.format])].filter(Boolean).join(' · ')"
            :aria-keyshortcuts="movable(p) ? 'Shift+ArrowLeft Shift+ArrowRight Shift+ArrowUp Shift+ArrowDown' : undefined"
            @keydown="onEventKey($event, p)"
            @click="select(p)"
          >
            <span class="t">{{ fmtTime(p.scheduled_at!) }}</span>
            <span class="dots">
              <span v-for="t in p.targets" :key="t.id" class="dot" :style="{ background: PLATFORMS[t.platform].color }" />
            </span>
            <span class="c" dir="auto">{{ p.caption || $t(FORMAT_LABELS[p.format]) }}</span>
            <span v-if="p.repeat_weeks" class="rep" :title="$tn(p.repeat_weeks, 'Repeats every week', 'Repeats every {n} weeks')" aria-hidden="true">↻</span>
          </button>
        </div>
      </div>
      <div class="agenda" aria-live="polite">
        <div class="agenda-head">
          <h3>{{ pickedLabel }}</h3>
          <span class="spacer" />
          <button class="btn sm" @click="noteEdit = { note: null, day: pickedDay }">{{ $t("Add a note") }}</button>
        </div>
        <span v-for="s in seasonDays.get(pickedDay) ?? []" :key="s.key" class="agenda-note season-row" :class="'s-' + s.set">{{ seasonTitle(s) }}</span>
        <button v-for="n in pickedNotes" :key="'n' + n.id" class="agenda-note" :class="'n-' + n.color" dir="auto"
          @click="noteEdit = { note: n, day: pickedDay }">{{ n.title }}</button>
        <p v-if="!pickedPosts.length" class="muted small">{{ $t("No posts this day.") }}</p>
        <button v-for="p in pickedPosts" :key="p.id" class="agenda-row" @click="select(p)">
          <span class="t">{{ fmtTime(p.scheduled_at!) }}</span>
          <span class="what">
            <span class="cap" dir="auto">{{ p.caption || $t(FORMAT_LABELS[p.format]) }}</span>
            <span class="accs"><PlatformLabel v-for="t in p.targets" :key="t.id" :platform="t.platform" /></span>
          </span>
          <span v-if="approvalText(p)" class="badge-ap" :class="p.approval">{{ approvalText(p) }}</span>
          <StatusBadge v-else :status="overall(p)" />
        </button>
      </div>
    </section>

    <!-- list -->
    <section v-else class="card">
      <div class="tabs">
        <button v-for="t in TABS" :key="t.id" :class="{ on: tab === t.id }" @click="setQuery({ tab: t.id })">{{ $t(t.label) }}</button>
      </div>
      <div class="filters">
        <input v-model="search" type="search" class="input" dir="auto" :placeholder="$t('Search captions')" :aria-label="$t('Search captions')" />
        <select v-model="accountFilter" class="input" :aria-label="$t('Account')">
          <option :value="0">{{ $t("All accounts") }}</option>
          <option v-for="a in accounts" :key="a.id" :value="a.id">{{ $t(PLATFORMS[a.platform].label) }} · {{ a.display_name }}</option>
        </select>
      </div>
      <div v-if="posts.length" class="bulkbar">
        <label class="check"><input type="checkbox" :checked="allPicked" :indeterminate="picked.length > 0 && !allPicked" @change="togglePickAll" />
          {{ picked.length ? $tn(picked.length, "{n} selected", "{n} selected") : $t("Select all") }}</label>
        <template v-if="picked.length">
          <button class="btn sm" :disabled="bulkBusy" @click="bulkEditing = true">{{ $t("Edit") }}</button>
          <button class="btn sm" :disabled="bulkBusy" @click="bulk('cancel')">{{ $t("Cancel") }}</button>
          <button class="btn sm danger" :disabled="bulkBusy" @click="bulk('delete')">{{ $t("Delete") }}</button>
        </template>
      </div>
      <p v-if="loading && !posts.length" class="empty">{{ $t("Loading…") }}</p>
      <p v-else-if="!posts.length && (search || accountFilter)" class="empty">{{ $t("No posts match.") }}</p>
      <p v-else-if="!posts.length" class="empty">
        {{ $t("Nothing here yet.") }} <RouterLink to="/compose">{{ $t("Write a post") }}</RouterLink>
      </p>
      <ul v-else class="rows">
        <li v-for="p in posts" :key="p.id" class="pickable">
          <input v-model="picked" type="checkbox" :value="p.id" class="pick" :aria-label="$t('Select')" />
          <button class="rowbtn" @click="select(p)">
            <span class="when">{{ p.scheduled_at ? fmtDateTime(p.scheduled_at) : $t("Draft") }}</span>
            <span class="what">
              <span class="cap" dir="auto">{{ p.caption || $t("(no caption)") }}</span>
              <span class="accs">
                <PlatformLabel v-for="t in p.targets" :key="t.id" :platform="t.platform" />
              </span>
            </span>
            <span class="fmt muted">{{ $t(FORMAT_LABELS[p.format]) }}</span>
            <span v-if="approvalText(p)" class="badge-ap" :class="p.approval">{{ approvalText(p) }}</span>
            <StatusBadge v-else :status="overall(p)" />
          </button>
        </li>
      </ul>
    </section>

    <NoteDialog v-if="noteEdit" :note="noteEdit.note" :day="noteEdit.day" @close="noteEdit = null" @saved="onNotesSaved" />
    <PostDetail v-if="open" :post="open" @close="close" @changed="onChanged" />
    <BulkEditDialog v-if="bulkEditing" :ids="picked" :posts="posts" :accounts="accounts"
      @close="bulkEditing = false" @done="bulkEditing = false; picked = []; load()" />
  </main>
</template>

<style scoped>
[dir="rtl"] .flip { display: inline-block; transform: scaleX(-1); }
.seg { display: inline-flex; padding: 3px; background: #eceef1; border-radius: 8px; }
.seg button { border: 0; background: transparent; padding: 6px 14px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.seg button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }

.cal { padding: 14px; }
.cal-head { display: flex; align-items: center; gap: 8px; padding: 0 4px 12px; }
.cal-head h2 { min-width: 170px; text-align: center; }
.grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); border-top: 1px solid var(--line); border-inline-start: 1px solid var(--line); }
.wd { padding: 8px; font-size: 12px; font-weight: 600; color: var(--muted); border-inline-end: 1px solid var(--line); border-bottom: 1px solid var(--line); background: #fafbfc; }
.day { min-height: 112px; padding: 6px; border-inline-end: 1px solid var(--line); border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.day.out { background: #fafbfc; }
.day.out .num { color: #b0b5bd; }
.num { font-size: 12px; font-weight: 600; color: var(--ink-2); width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%; }
.day.today .num { background: var(--primary); color: #fff; }
.ev {
  display: flex; align-items: center; gap: 5px; width: 100%; min-width: 0; overflow: hidden;
  padding: 3px 6px; border: 0; border-inline-start: 3px solid var(--line-2); border-radius: 4px;
  background: #f3f4f6; font: inherit; font-size: 12px; text-align: start; cursor: pointer;
}
.ev:hover { filter: brightness(.97); }
.ev.info { border-inline-start-color: var(--info); background: var(--info-soft); }
.ev.good { border-inline-start-color: var(--good); background: var(--good-soft); }
.ev.warn { border-inline-start-color: var(--warn); background: var(--warn-soft); }
.ev.bad { border-inline-start-color: var(--bad); background: var(--bad-soft); }
.ev .t { font-weight: 600; flex: none; }
.ev .dots { display: inline-flex; gap: 2px; flex: none; }
.ev .dots .dot { width: 6px; height: 6px; }
.ev .c { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink-2); }

.tabs { display: flex; gap: 4px; padding: 10px 12px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
.tabs button { border: 0; background: transparent; padding: 6px 12px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.tabs button:hover { background: #f3f4f6; }
.tabs button.on { background: var(--primary-soft); color: var(--primary); }
.rows { list-style: none; margin: 0; padding: 0; }
.rows li + li { border-top: 1px solid var(--line); }
.rowbtn {
  display: grid; grid-template-columns: 170px minmax(0, 1fr) 100px auto; gap: 16px; align-items: center;
  width: 100%; padding: 12px 16px; border: 0; background: transparent; font: inherit; text-align: start; cursor: pointer;
}
.rowbtn:hover { background: #fafbfc; }
.when { font-weight: 550; font-size: 13px; }
.what { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.cap { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.accs { display: flex; gap: 12px; flex-wrap: wrap; font-size: 12px; }
.fmt { font-size: 13px; }
.agenda { display: none; }
@media (max-width: 760px) {
  .cal { padding: 10px; }
  .cal-head { flex-wrap: wrap; padding: 0 0 10px; gap: 6px; }
  .cal-head h2 { min-width: 0; flex: 1; font-size: 16px; }
  .cal-head > .spacer, .cal-head > .btn:not(.ghost):last-of-type { display: none; }
  .drag-hint { display: none; }
  .wd { padding: 6px 2px; text-align: center; font-size: 11px; }
  .day { cursor: pointer; }
  .day .ev, .day .note { pointer-events: none; }
  .day .note { font-size: 0; min-height: 4px; height: 4px; padding: 0; }
  .day.picked { box-shadow: inset 0 0 0 2px var(--primary); }
  .agenda { display: flex; flex-direction: column; gap: 6px; padding-top: 12px; }
  .agenda-head { display: flex; align-items: center; gap: 8px; }
  .agenda-head h3 { margin: 0; font-size: 15px; }
  .agenda-note { border: 0; border-radius: 6px; padding: 6px 10px; font: inherit; font-size: 13px; font-weight: 600; text-align: start; }
  .agenda-row {
    display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 10px; align-items: center;
    padding: 10px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface);
    font: inherit; text-align: start; cursor: pointer; min-height: 48px;
  }
  .agenda-row .t { font-weight: 600; font-size: 13px; }
  .rowbtn { grid-template-columns: 1fr auto; }
  .when, .fmt { display: none; }
  .day { min-height: 64px; padding: 4px; }
  .ev { height: 6px; padding: 0; border-inline-start: 0; border-radius: 3px; }
  .ev.info { background: var(--info); }
  .ev.good { background: var(--good); }
  .ev.warn { background: var(--warn); }
  .ev.bad { background: var(--bad); }
  .ev .t, .ev .c, .ev .dots { display: none; }
}
.ev.movable { cursor: grab; }
.day.drop { outline: 2px dashed var(--primary); outline-offset: -3px; background: var(--primary-soft); }
.drag-hint { margin: 0 0 8px; font-size: 12px; }
.attention { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px; padding: 10px 14px; margin-bottom: 12px; border-radius: 10px; background: var(--bad-soft); color: var(--ink); font-size: 14px; }
.attention .mark { display: inline-flex; width: 20px; height: 20px; border-radius: 50%; background: var(--bad); color: #fff; align-items: center; justify-content: center; font-weight: 700; font-size: 12px; }
.filters { display: flex; gap: 8px; padding: 10px 14px 0; flex-wrap: wrap; }
.filters input { flex: 1; min-width: 200px; }
.filters select { max-width: 260px; }
.bulkbar { display: flex; align-items: center; gap: 8px; padding: 8px 14px; border-bottom: 1px solid var(--line); min-height: 44px; }
.rows li.pickable { display: flex; align-items: center; gap: 4px; padding-inline-start: 14px; }
.rows li.pickable .rowbtn { flex: 1; }
.ev.waiting { outline: 1px dashed var(--warn); outline-offset: -1px; }
.ev.returned { outline: 1px dashed var(--bad); outline-offset: -1px; }
.badge-ap { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.badge-ap.pending { background: var(--warn-soft); color: var(--warn); }
.badge-ap.rejected { background: var(--bad-soft); color: var(--bad); }
.ev .rep { flex: none; color: var(--ink-2); }
.note { display: block; width: 100%; border: 0; font: inherit; font-size: 11.5px; font-weight: 600; text-align: start; padding: 1px 6px; margin-bottom: 2px; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-height: 18px; }
.note.p-single { border-radius: 4px; }
.note.p-start { border-start-start-radius: 4px; border-end-start-radius: 4px; margin-inline-end: -7px; width: calc(100% + 7px); }
.note.p-middle { margin-inline: -7px; width: calc(100% + 14px); border-radius: 0; }
.note.p-end { border-start-end-radius: 4px; border-end-end-radius: 4px; margin-inline-start: -7px; width: calc(100% + 7px); }
.season { display: block; font-size: 11px; font-weight: 600; padding: 0 6px; margin-bottom: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-height: 16px; line-height: 16px; border-top: 2px solid currentColor; background: transparent; }
.season.p-start, .season.p-single { margin-inline-end: 0; }
.season.p-middle { margin-inline: -7px; padding-inline: 13px; }
.season.p-end { margin-inline-start: -7px; padding-inline-start: 13px; }
.season.p-start { margin-inline-end: -7px; }
.s-islamic { color: #0f766e; }
.s-shopping { color: #b45309; }
.s-lb, .s-ae, .s-sa, .s-qa, .s-kw, .s-bh, .s-om, .s-eg, .s-jo { color: #6d28d9; }
.agenda-note.season-row { background: transparent; border: 1px dashed currentColor; font-weight: 600; }
@media (max-width: 760px) { .day .season { font-size: 0; min-height: 0; height: 0; line-height: 0; } }
</style>
