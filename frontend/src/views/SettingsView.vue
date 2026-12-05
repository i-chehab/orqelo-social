<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { FORMAT_LABELS } from "../lib/platforms";
import BioCard from "../components/BioCard.vue";
import ExportCard from "../components/ExportCard.vue";
import { api, type PostTemplate, ApiError, type Snippet } from "../api";
import { byWeekday, toSlots, WEEKDAYS, weekdayName } from "../lib/slots";
import { locale, setLocale, t } from "../i18n";
import { toast } from "../lib/toast";
import { hasBusinessTimeZone, serverConfig } from "../lib/config";
import { mode } from "../lib/session";
import { browserTimeZone, timeZone as businessTz } from "../lib/tz";
import { SEASON_SETS, type SeasonSet } from "../lib/seasons";

const browserTz = browserTimeZone;
const grid = ref<Record<number, string[]>>(byWeekday([]));
// New posting times default to the business time zone.
const timezone = ref(businessTz.value);
const adding = ref<Record<number, string>>({});
const loading = ref(true);
const saving = ref(false);
const dirty = ref(false);

const total = computed(() => WEEKDAYS.reduce((n, d) => n + grid.value[d].length, 0));

// --------------------------------------------------------- link tracking
const utmDomains = ref((serverConfig.value?.utm_domains ?? []).join(", "));
const utmCampaign = ref(serverConfig.value?.utm_campaign ?? "");
watch(serverConfig, (c) => {
  if (!c) return;
  utmDomains.value = c.utm_domains.join(", ");
  utmCampaign.value = c.utm_campaign;
});
const utmBusy = ref(false);
async function saveTracking() {
  utmBusy.value = true;
  try {
    serverConfig.value = await api.updateConfig({
      utm_domains: utmDomains.value.split(/[\s,]+/).filter(Boolean), utm_campaign: utmCampaign.value,
    });
    toast(serverConfig.value.utm_domains.length ? t("Link tracking saved.") : t("Link tracking is off."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    utmBusy.value = false;
  }
}

// ------------------------------------------------------------ holidays
const seasons = computed<SeasonSet[]>(() => serverConfig.value?.calendar_seasons ?? []);
const seasonBusy = ref(false);
async function toggleSeason(id: SeasonSet) {
  const next = seasons.value.includes(id) ? seasons.value.filter((s) => s !== id) : [...seasons.value, id];
  seasonBusy.value = true;
  try {
    serverConfig.value = await api.updateConfig({ calendar_seasons: next });
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    seasonBusy.value = false;
  }
}

// ------------------------------------------------------------ templates
const templates = ref<PostTemplate[] | null>(null);
const renaming = ref<number | null>(null);
const newName = ref("");
onMounted(async () => {
  try {
    templates.value = await api.templates.list();
  } catch {
    templates.value = [];
  }
});
async function renameTemplate(x: PostTemplate) {
  try {
    const u = await api.templates.update(x.id, { name: newName.value });
    templates.value = templates.value!.map((y) => (y.id === x.id ? u : y));
    renaming.value = null;
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}
async function removeTemplate(x: PostTemplate) {
  try {
    await api.templates.remove(x.id);
    templates.value = templates.value!.filter((y) => y.id !== x.id);
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

// ----------------------------------------------------------- saved text
const snips = ref<Snippet[] | null>(null);
const editing = ref<number | null>(null);
const draft = ref({ name: "", text: "" });
const fresh = ref<{ kind: Snippet["kind"]; name: string; text: string }>({ kind: "hashtags", name: "", text: "" });
const snipError = ref("");

onMounted(async () => {
  try {
    snips.value = await api.snippets.list();
  } catch (e) {
    snips.value = [];
    toast((e as Error).message, "bad");
  }
});

function errorText(e: unknown): string {
  return e instanceof ApiError ? ApiError.summarize(e.status, e.fields) : (e as Error).message;
}

const approvalBusy = ref(false);
async function setApproval(on: boolean) {
  approvalBusy.value = true;
  try {
    serverConfig.value = await api.updateConfig({ require_approval: on });
    toast(on ? t("Posts by people who can't approve now wait for an approver.") : t("Approval turned off. Posts already waiting still need approving."), "good", 6000);
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    approvalBusy.value = false;
  }
}

async function addSnip() {
  snipError.value = "";
  try {
    const s = await api.snippets.create({ ...fresh.value, name: fresh.value.name.trim() });
    snips.value = [...(snips.value ?? []), s].sort((a, b) => a.name.localeCompare(b.name));
    fresh.value = { kind: fresh.value.kind, name: "", text: "" };
  } catch (e) {
    snipError.value = errorText(e);
  }
}

function startEdit(s: Snippet) {
  editing.value = s.id;
  draft.value = { name: s.name, text: s.text };
}

async function saveEdit(s: Snippet) {
  try {
    const updated = await api.snippets.update(s.id, draft.value);
    snips.value = snips.value!.map((x) => (x.id === s.id ? updated : x));
    editing.value = null;
  } catch (e) {
    toast(errorText(e), "bad", 7000);
  }
}

async function removeSnip(s: Snippet) {
  if (!window.confirm(t("Delete \"{name}\"?", { name: s.name }))) return;
  try {
    await api.snippets.remove(s.id);
    snips.value = snips.value!.filter((x) => x.id !== s.id);
  } catch (e) {
    toast(errorText(e), "bad");
  }
}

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
    toast(t("Posting times saved."), "good");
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
        <h1>{{ $t("Settings") }}</h1>
        <p>{{ $t("Workspace preferences for posting.") }}</p>
      </div>
      <RouterLink class="btn" to="/activity">{{ $t("Activity log") }}</RouterLink>
    </div>

    <section class="card block stack">
      <div class="row">
        <div>
          <h2>{{ $t("Posting times") }}</h2>
          <p class="muted small">
            {{ $t("\"Add to queue\" in the composer picks the next of these times that the post's accounts aren't already using.") }}
          </p>
        </div>
        <span class="spacer" />
        <button class="btn primary" :disabled="!dirty || saving" @click="save">{{ saving ? $t("Saving…") : $t("Save") }}</button>
      </div>
      <p class="hint">
        {{ $t("Times are in") }} <b>{{ timezone }}</b>.
        <button v-if="hasBusinessTimeZone && timezone !== businessTz" class="linkish" @click="timezone = businessTz; dirty = true">{{ $t("Use the business time zone ({tz})", { tz: businessTz }) }}</button>
        <button v-else-if="!hasBusinessTimeZone && timezone !== browserTz" class="linkish" @click="timezone = browserTz; dirty = true">{{ $t("Use my time zone ({tz})", { tz: browserTz }) }}</button>
      </p>

      <p v-if="loading" class="muted">{{ $t("Loading…") }}</p>
      <div v-else class="days">
        <div v-for="d in WEEKDAYS" :key="d" class="day">
          <div class="dname">{{ weekdayName(d) }}</div>
          <div class="times">
            <span v-for="t in grid[d]" :key="t" class="time">
              {{ t }}
              <button :aria-label="$t('Remove {time}', { time: t })" @click="remove(d, t)">✕</button>
            </span>
            <span v-if="!grid[d].length" class="none">—</span>
          </div>
          <div class="add">
            <input v-model="adding[d]" type="time" class="input" :aria-label="$t('Add a time on {day}', { day: weekdayName(d) })" @keydown.enter="add(d)" />
            <button class="btn sm" :disabled="!adding[d]" @click="add(d)">{{ $t("Add") }}</button>
            <button v-if="d === 0 && grid[0].length" class="btn ghost sm" :title="$t('Copy Monday\'s times to Tuesday–Friday')" @click="copyToWeekdays(0)">{{ $t("Copy to weekdays") }}</button>
          </div>
        </div>
      </div>
      <p class="hint">{{ $tn(total, "{n} posting time per week.", "{n} posting times per week.") }}</p>
    </section>

    <section v-if="serverConfig?.approvals_supported" class="card block stack">
      <h2>{{ $t("Approval") }}</h2>
      <label class="check">
        <input type="checkbox" :checked="serverConfig.require_approval" :disabled="!serverConfig.can_approve || approvalBusy"
               @change="setApproval(($event.target as HTMLInputElement).checked)" />
        {{ $t("Posts need approval before they go out") }}
      </label>
      <p v-if="mode === 'studio'" class="hint">{{ $t("When on, posts scheduled by editors wait until the owner or an admin approves them. Owners' and admins' own posts go out as scheduled.") }}</p>
      <p v-else class="hint">{{ $t("When on, posts scheduled by people without approval rights wait until an approver (Orqelo role with Social Studio approve) approves them. Approvers' own posts go out as scheduled.") }}</p>
      <p v-if="!serverConfig.can_approve" class="hint">{{ $t("Only approvers can change this.") }}</p>
    </section>

    <section class="card block stack">
      <h2>{{ $t("Language") }}</h2>
      <div class="row">
        <label class="check"><input type="radio" :checked="locale === 'en'" @change="setLocale('en')" /> English</label>
        <label class="check"><input type="radio" :checked="locale === 'ar'" @change="setLocale('ar')" /> العربية</label>
      </div>
    </section>

    <BioCard />

    <section id="tracking" class="card block stack">
      <div>
        <h2>{{ $t("Link tracking") }}</h2>
        <p class="muted small">{{ $t("Links to your own sites get UTM tags when posts go out, so your website analytics shows which platform and campaign sent each visit. Other links are never changed, nor are links that already have UTM tags.") }}</p>
      </div>
      <form class="stack" @submit.prevent="saveTracking">
        <label class="field">
          <span>{{ $t("Your sites (leave empty to turn off)") }}</span>
          <input v-model="utmDomains" class="input" dir="ltr" placeholder="acme.coffee, shop.acme.coffee" :disabled="!serverConfig?.can_approve" />
        </label>
        <label class="field">
          <span>{{ $t("Default campaign (utm_campaign)") }}</span>
          <input v-model="utmCampaign" class="input" maxlength="80" dir="auto" placeholder="social" :disabled="!serverConfig?.can_approve" />
        </label>
        <p v-if="utmDomains.trim()" class="hint" dir="ltr">https://{{ utmDomains.split(/[\s,]+/)[0] }}/menu?utm_source=instagram&amp;utm_medium=social&amp;utm_campaign={{ encodeURIComponent(utmCampaign.trim() || "social").replace(/%20/g, "+") }}</p>
        <div v-if="serverConfig?.can_approve" class="row"><button class="btn primary sm" type="submit" :disabled="utmBusy">{{ $t("Save") }}</button></div>
        <p v-else class="hint">{{ $t("Only approvers can change this.") }}</p>
      </form>
    </section>

    <section id="seasons" class="card block stack">
      <div>
        <h2>{{ $t("Holidays on the calendar") }}</h2>
        <p class="muted small">{{ $t("Show holidays and seasons on the calendar, to plan posts around them. Ramadan and Eid dates follow the Umm al-Qura calendar and can move a day with the moon sighting.") }}</p>
      </div>
      <div class="season-sets">
        <label v-for="s in SEASON_SETS" :key="s.id" class="check">
          <input type="checkbox" :checked="seasons.includes(s.id)" :disabled="!serverConfig?.can_approve || seasonBusy" @change="toggleSeason(s.id)" />
          {{ $t(s.label) }}
        </label>
      </div>
      <p v-if="!serverConfig?.can_approve" class="hint">{{ $t("Only approvers can change this.") }}</p>
    </section>

    <ExportCard />

    <section id="templates" class="card block stack">
      <div>
        <h2>{{ $t("Post templates") }}</h2>
        <p class="muted small">{{ $t("Save a post as a template from the composer, then start new posts from it.") }}</p>
      </div>
      <p v-if="templates === null" class="muted">{{ $t("Loading…") }}</p>
      <p v-else-if="!templates.length" class="muted small">{{ $t("None yet.") }}</p>
      <ul v-else class="snips">
        <li v-for="x in templates" :key="x.id">
          <form v-if="renaming === x.id" class="row" @submit.prevent="renameTemplate(x)">
            <input v-model="newName" class="input" maxlength="80" dir="auto" :aria-label="$t('Template name')" />
            <button class="btn primary sm" type="submit">{{ $t("Save") }}</button>
            <button class="btn ghost sm" type="button" @click="renaming = null">{{ $t("Cancel") }}</button>
          </form>
          <div v-else class="row">
            <b dir="auto">{{ x.name }}</b>
            <span class="muted small">{{ $t(FORMAT_LABELS[x.format]) }} · {{ $tn(x.media.length, "{n} file", "{n} files") }}</span>
            <span class="spacer" />
            <RouterLink class="btn sm" :to="{ name: 'compose', query: { template: String(x.id) } }">{{ $t("Use") }}</RouterLink>
            <button class="btn ghost sm" @click="renaming = x.id; newName = x.name">{{ $t("Rename") }}</button>
            <button class="btn ghost sm danger" @click="removeTemplate(x)">{{ $t("Delete") }}</button>
          </div>
          <p v-if="x.caption" class="snip-text" dir="auto">{{ x.caption }}</p>
        </li>
      </ul>
    </section>

    <section id="saved" class="card block stack">
      <div>
        <h2>{{ $t("Saved text") }}</h2>
        <p class="muted small">{{ $t("Captions and hashtag groups you can drop into any post from the composer.") }}</p>
      </div>
      <p v-if="snips === null" class="muted">{{ $t("Loading…") }}</p>
      <template v-else>
        <div v-for="group in (['hashtags', 'caption'] as const)" :key="group" class="snip-group">
          <h3>{{ group === "caption" ? $t("Captions") : $t("Hashtag groups") }}</h3>
          <p v-if="!snips.some((s) => s.kind === group)" class="muted small">{{ $t("None yet.") }}</p>
          <ul class="snips">
            <li v-for="s in snips.filter((x) => x.kind === group)" :key="s.id">
              <template v-if="editing === s.id">
                <input v-model="draft.name" class="input" maxlength="80" :aria-label="$t('Name')" />
                <textarea v-model="draft.text" class="input" dir="auto" rows="3" :aria-label="$t('Text')" />
                <div class="row">
                  <button class="btn primary sm" @click="saveEdit(s)">{{ $t("Save") }}</button>
                  <button class="btn ghost sm" @click="editing = null">{{ $t("Cancel") }}</button>
                </div>
              </template>
              <template v-else>
                <div class="row">
                  <b>{{ s.name }}</b><span class="spacer" />
                  <button class="btn ghost sm" @click="startEdit(s)">{{ $t("Edit") }}</button>
                  <button class="btn ghost sm danger" @click="removeSnip(s)">{{ $t("Delete") }}</button>
                </div>
                <p class="snip-text" dir="auto">{{ s.text }}</p>
              </template>
            </li>
          </ul>
        </div>
        <form class="stack add-snip" @submit.prevent="addSnip">
          <h3>{{ $t("Add") }}</h3>
          <div class="row">
            <select v-model="fresh.kind" class="input narrow" :aria-label="$t('Type')">
              <option value="hashtags">{{ $t("Hashtag group") }}</option>
              <option value="caption">{{ $t("Caption") }}</option>
            </select>
            <input v-model="fresh.name" class="input" maxlength="80" :placeholder="$t('Name')" />
          </div>
          <textarea v-model="fresh.text" class="input" dir="auto" rows="3"
                    :placeholder="fresh.kind === 'hashtags' ? '#coffee #beirut #specialtycoffee' : $t('Text')" />
          <p v-if="snipError" class="error-text">{{ snipError }}</p>
          <div><button class="btn" :disabled="!fresh.name.trim() || !fresh.text.trim()">{{ $t("Add") }}</button></div>
        </form>
      </template>
    </section>
  </main>
</template>

<style scoped>
.block { padding: 18px; margin-bottom: 16px; }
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
.snip-group h3, .add-snip h3 { font-size: 14px; margin: 4px 0; }
.snips { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.snips li { border-top: 1px solid var(--line); padding: 8px 0; display: flex; flex-direction: column; gap: 6px; }
.snip-text { white-space: pre-wrap; font-size: 13px; color: var(--ink-2); margin: 0; }
.narrow { max-width: 180px; }
.season-sets { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 8px 16px; }
.season-sets .check { display: flex; align-items: center; gap: 8px; }
</style>
