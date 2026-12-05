<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { api, type Analytics, type Platform } from "../api";
import PlatformLabel from "../components/PlatformLabel.vue";
import { fmtDateTime } from "../lib/dates";
import { fmtNum } from "../lib/numbers";
import { changeTone, pctChange } from "../lib/compare";
import ReportsCard from "../components/ReportsCard.vue";
import { FORMAT_LABELS } from "../lib/platforms";
import { weekdayName } from "../lib/slots";

const RANGES = [7, 30, 90];
const days = ref(30);
const data = ref<Analytics | null>(null);
const loading = ref(false);
const error = ref("");

const platforms = computed(() => Object.keys(data.value?.totals ?? {}) as Platform[]);
const grand = computed(() => {
  const t = { posts: 0, measured: 0, views: 0, likes: 0, comments: 0, shares: 0 };
  for (const p of platforms.value) {
    const x = data.value!.totals[p]!;
    t.posts += x.posts; t.measured += x.measured; t.views += x.views ?? 0;
    t.likes += x.likes ?? 0; t.comments += x.comments ?? 0; t.shares += x.shares ?? 0;
  }
  return t;
});

const cmpPlatforms = computed(() => {
  const c = data.value?.comparison;
  return c ? ([...new Set([...Object.keys(c.current), ...Object.keys(c.previous)])] as Platform[]) : [];
});
const cur = (p: Platform) => data.value?.comparison.current[p];
const prev = (p: Platform) => data.value?.comparison.previous[p];
const topPlatforms = computed(() => Object.keys(data.value?.top_by_platform ?? {}) as Platform[]);
function fmtPct(pct: number | null): string {
  if (pct === null) return "";
  return `${pct > 0 ? "▲" : pct < 0 ? "▼" : "="} ${Math.abs(pct)}%`;
}

const tags = ref<Awaited<ReturnType<typeof api.hashtags>> | null>(null);
api.hashtags().then((r) => (tags.value = r)).catch(() => {});

const since = () => new Date(Date.now() - days.value * 86_400_000).toISOString();

/** "19:00" style label for an hour in the business time zone. */
const hourLabel = (h: number) => `${String(h).padStart(2, "0")}:00`;

const exporting = ref(false);
async function exportCsv() {
  exporting.value = true;
  error.value = "";
  try {
    const { blob, filename } = await api.analyticsCsv(since());
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement("a"), { href: url, download: filename });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    exporting.value = false;
  }
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    data.value = await api.analytics(since());
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

watch(days, load);
onMounted(load);
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Analytics") }}</h1>
        <p>{{ $t("Posts published in the last {n} days. Numbers are taken 1 day and 7 days after publishing.", { n: days }) }}</p>
      </div>
      <span class="spacer" />
      <div class="seg" role="tablist" :aria-label="$t('Range')">
        <button v-for="r in RANGES" :key="r" :class="{ on: days === r }" @click="days = r">{{ $t("{n} days", { n: r }) }}</button>
      </div>
      <button class="btn" :disabled="exporting || !data?.posts.length" @click="exportCsv">
        {{ exporting ? $t("Exporting…") : $t("Export CSV") }}
      </button>
    </div>

    <p v-if="error" class="error-text">{{ error }}</p>

    <template v-if="data">
      <section class="kpis">
        <div class="card kpi"><span>{{ $t("Published") }}</span><b>{{ grand.posts }}</b><small>{{ $t("{n} with numbers", { n: grand.measured }) }}</small></div>
        <div class="card kpi"><span>{{ $t("Views") }}</span><b>{{ fmtNum(grand.views) }}</b></div>
        <div class="card kpi"><span>{{ $t("Likes") }}</span><b>{{ fmtNum(grand.likes) }}</b></div>
        <div class="card kpi"><span>{{ $t("Comments") }}</span><b>{{ fmtNum(grand.comments) }}</b></div>
        <div class="card kpi"><span>{{ $t("Shares") }}</span><b>{{ fmtNum(grand.shares) }}</b></div>
      </section>

      <section v-if="platforms.length" class="card block">
        <h2>{{ $t("By platform") }}</h2>
        <table class="tbl">
          <thead><tr><th>{{ $t("Platform") }}</th><th>{{ $t("Posts") }}</th><th>{{ $t("Views") }}</th><th>{{ $t("Likes") }}</th><th>{{ $t("Comments") }}</th><th>{{ $t("Shares") }}</th></tr></thead>
          <tbody>
            <tr v-for="p in platforms" :key="p">
              <td><PlatformLabel :platform="p" /></td>
              <td>
                {{ data.totals[p]!.posts }}
                <span class="muted">{{ data.totals[p]!.collected || data.totals[p]!.measured ? $t("({n} measured)", { n: data.totals[p]!.measured }) : $t("(not collected)") }}</span>
              </td>
              <td>{{ fmtNum(data.totals[p]!.views) }}</td>
              <td>{{ fmtNum(data.totals[p]!.likes) }}</td>
              <td>{{ fmtNum(data.totals[p]!.comments) }}</td>
              <td>{{ fmtNum(data.totals[p]!.shares) }}</td>
            </tr>
          </tbody>
        </table>
        <p class="hint">
          {{ $t("YouTube numbers are collected automatically. Instagram and Facebook need extra Meta permissions and are off until enabled on the server; LinkedIn and TikTok aren't collected yet.") }}
        </p>
      </section>

      <section v-if="cmpPlatforms.length" class="card block">
        <h2>{{ $t("Compared with the {n} days before", { n: days }) }}</h2>
        <table class="tbl">
          <thead><tr><th>{{ $t("Platform") }}</th><th>{{ $t("Posts") }}</th><th>{{ $t("Interactions per post") }}</th><th>{{ $t("Views per post") }}</th></tr></thead>
          <tbody>
            <tr v-for="p in cmpPlatforms" :key="p">
              <td><PlatformLabel :platform="p" /></td>
              <td>
                {{ cur(p)?.posts ?? 0 }}
                <span class="delta" :class="changeTone(pctChange(cur(p)?.posts ?? 0, prev(p)?.posts ?? 0))">{{ fmtPct(pctChange(cur(p)?.posts ?? 0, prev(p)?.posts ?? 0)) }}</span>
                <span class="muted small">{{ $t("was {n}", { n: prev(p)?.posts ?? 0 }) }}</span>
              </td>
              <td v-for="k in (['engagement', 'views'] as const)" :key="k">
                <template v-if="cur(p)?.avg?.[k] !== undefined">
                  {{ fmtNum(cur(p)!.avg![k]) }}
                  <span class="delta" :class="changeTone(pctChange(cur(p)?.avg?.[k], prev(p)?.avg?.[k]))">{{ fmtPct(pctChange(cur(p)?.avg?.[k], prev(p)?.avg?.[k])) }}</span>
                  <span v-if="prev(p)?.avg?.[k] !== undefined" class="muted small">{{ $t("was {n}", { n: fmtNum(prev(p)!.avg![k]) }) }}</span>
                </template>
                <span v-else class="muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">{{ $t("Per post, using each post's first-day numbers, so recent posts compare fairly with older ones. Interactions = likes, comments, shares and saves.") }}</p>
      </section>

      <section v-if="topPlatforms.length" class="card block">
        <h2>{{ $t("Best post on each platform") }}</h2>
        <div class="tops">
          <div v-for="p in topPlatforms" :key="p" class="top-col">
            <h3><PlatformLabel :platform="p" /></h3>
            <ol>
              <li v-for="r in data.top_by_platform[p]" :key="r.target_id">
                <RouterLink :to="{ name: 'posts', query: { open: String(r.post_id) } }" dir="auto">{{ r.caption_preview || $t(FORMAT_LABELS[r.format]) }}</RouterLink>
                <small class="muted">{{ $t("{e} interactions", { e: fmtNum(r.engagement) }) }}<template v-if="r.metrics.views !== undefined"> · {{ $t("{v} views", { v: fmtNum(r.metrics.views) }) }}</template></small>
              </li>
            </ol>
          </div>
        </div>
      </section>

      <section v-if="tags?.hashtags.length" class="card block">
        <h2>{{ $t("Hashtags that worked") }}</h2>
        <table class="tbl">
          <thead><tr><th>{{ $t("Hashtag") }}</th><th>{{ $t("Interactions per post") }}</th><th>{{ $t("Posts") }}</th></tr></thead>
          <tbody>
            <tr v-for="h in tags.hashtags" :key="h.tag"><td><bdi>#{{ h.tag }}</bdi></td><td>{{ fmtNum(h.avg_engagement) }}</td><td>{{ h.posts }}</td></tr>
          </tbody>
        </table>
        <p class="hint">{{ $t("From your {n} measured posts in the last 90 days; only hashtags used at least twice.", { n: tags.basis }) }}</p>
      </section>

      <section class="card block">
        <h2>{{ $t("Best times to post") }}</h2>
        <template v-if="data.best_times.length">
          <ol class="best">
            <li v-for="b in data.best_times" :key="`${b.weekday}-${b.hour}`">
              <div>
                <b><bdi>{{ weekdayName(b.weekday) }} {{ hourLabel(b.hour) }}</bdi></b>
                <span class="muted">{{ $t("{e} avg. interactions · {n} posts", { e: fmtNum(b.avg_engagement), n: b.posts }) }}</span>
              </div>
            </li>
          </ol>
          <p class="hint">{{ $t("From your own {n} measured posts in this period (likes, comments, shares and saves), in {tz} time. A guide, not a guarantee.", { n: data.best_times_basis, tz: data.timezone }) }}</p>
        </template>
        <p v-else class="empty">{{ $t("Not enough measured posts yet ({n}). Times show once a few posts at the same day and hour have numbers; try a longer range.", { n: data.best_times_basis }) }}</p>
      </section>

      <section class="card block">
        <h2>{{ $t("Top posts") }}</h2>
        <p v-if="!data.posts.length" class="empty">{{ $t("Nothing published in this period yet.") }}</p>
        <table v-else class="tbl">
          <thead><tr><th>{{ $t("Post") }}</th><th>{{ $t("Account") }}</th><th>{{ $t("Views") }}</th><th>{{ $t("Likes") }}</th><th>{{ $t("Comments") }}</th><th>{{ $t("Shares") }}</th><th /></tr></thead>
          <tbody>
            <tr v-for="r in data.posts" :key="r.target_id">
              <td class="cap">
                <RouterLink :to="{ name: 'posts', query: { open: String(r.post_id) } }" dir="auto">{{ r.caption_preview || $t(FORMAT_LABELS[r.format]) }}</RouterLink>
                <small class="muted">{{ fmtDateTime(r.published_at) }} · {{ $t(FORMAT_LABELS[r.format]) }}</small>
              </td>
              <td><PlatformLabel :platform="r.platform" :name="r.account_name" /></td>
              <td>{{ fmtNum(r.metrics.views) }}</td>
              <td>{{ fmtNum(r.metrics.likes) }}</td>
              <td>{{ fmtNum(r.metrics.comments) }}</td>
              <td>{{ fmtNum(r.metrics.shares) }}</td>
              <td>
                <span v-if="!r.collected && !r.snapshot" class="muted small">{{ $t("not collected") }}</span>
                <span v-else-if="!r.snapshot" class="muted small">{{ $t("waiting") }}</span>
                <span v-else class="muted small">{{ r.snapshot === "d7" ? $t("7-day") : $t("1-day") }}</span>
                <a v-if="r.external_url" :href="r.external_url" target="_blank" rel="noopener" class="small">{{ $t("open") }} ↗</a>
              </td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
    <p v-else-if="loading" class="muted">{{ $t("Loading…") }}</p>
    <ReportsCard class="reports" />
  </main>
</template>

<style scoped>
.seg { display: inline-flex; padding: 3px; background: #eceef1; border-radius: 8px; }
.seg button { border: 0; background: transparent; padding: 6px 12px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.seg button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 16px; }
.kpi { padding: 14px 16px; display: flex; flex-direction: column; gap: 2px; }
.kpi span { color: var(--muted); font-size: 13px; }
.kpi b { font-size: 24px; font-weight: 650; }
.kpi small { color: var(--muted); font-size: 12px; }
.block { padding: 18px; margin-bottom: 16px; display: flex; flex-direction: column; gap: 10px; }
.tbl { width: 100%; border-collapse: collapse; font-size: 13px; }
.tbl th { text-align: start; font-weight: 600; color: var(--muted); padding: 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.tbl td { padding: 10px 8px; border-bottom: 1px solid var(--line); vertical-align: middle; }
.tbl tr:last-child td { border-bottom: 0; }
.cap { max-width: 360px; display: flex; flex-direction: column; gap: 2px; }
.cap a { color: var(--ink); text-decoration: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 550; }
.cap a:hover { text-decoration: underline; }
.small { font-size: 12px; }
td a.small { margin-inline-start: 8px; }
.best { margin: 0; padding-inline-start: 20px; display: flex; flex-direction: column; gap: 6px; }
.best li { display: list-item; }
.best li > div { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
.delta { font-size: 12px; font-weight: 600; margin-inline: 6px 4px; }
.delta.up { color: var(--good); }
.delta.down { color: var(--bad); }
.delta.flat { color: var(--ink-2); }
.tops { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; }
.top-col h3 { margin: 0 0 6px; font-size: 14px; }
.top-col ol { margin: 0; padding-inline-start: 18px; display: flex; flex-direction: column; gap: 8px; }
.top-col li a { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.top-col li small { display: block; }
.reports { margin-top: 16px; }
@media (max-width: 760px) {
  .tbl th:nth-child(n+5), .tbl td:nth-child(n+5) { display: none; }
}
</style>
