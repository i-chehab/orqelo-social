<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { canManage, me, mode } from "../lib/session";

/** First steps for a new studio workspace; hides itself when done or dismissed. */
const KEY = () => `orqelo_social_started_${me.value?.workspace ?? ""}`;
const state = ref<{ accounts: boolean; slots: boolean; post: boolean; team: boolean } | null>(null);
const hidden = ref(false);

onMounted(async () => {
  if (mode.value !== "studio") return;
  try { hidden.value = localStorage.getItem(KEY()) === "1"; } catch { /* ignore */ }
  if (hidden.value) return;
  const [accounts, slots, posts, team] = await Promise.all([
    api.accounts.list().catch(() => null), api.queue.slots().catch(() => null),
    api.posts.list({ page_size: 1 }).catch(() => null), api.team.get().catch(() => null),
  ]);
  state.value = {
    accounts: (accounts?.count ?? 0) > 0, slots: (slots?.length ?? 0) > 0,
    post: (posts?.count ?? 0) > 0, team: (team?.members.length ?? 0) + (team?.invites.length ?? 0) > 1,
  };
});

const steps = computed(() => state.value ? [
  { done: state.value.accounts, label: "Connect your social accounts", to: "/accounts", show: canManage.value },
  { done: state.value.slots, label: "Set your usual posting times", to: "/settings", show: true },
  { done: state.value.post, label: "Write your first post", to: "/compose", show: true },
  { done: state.value.team, label: "Invite your team", to: "/team", show: canManage.value },
].filter((s) => s.show) : []);
const left = computed(() => steps.value.filter((s) => !s.done).length);

function dismiss() {
  hidden.value = true;
  try { localStorage.setItem(KEY(), "1"); } catch { /* ignore */ }
}
</script>

<template>
  <section v-if="!hidden && state && left" class="card start">
    <div class="head">
      <h2>{{ $t("Get started") }}</h2>
      <span class="muted small">{{ $tn(left, "{n} step left", "{n} steps left") }}</span>
      <span class="spacer" />
      <button class="btn ghost sm" :aria-label="$t('Dismiss')" @click="dismiss">✕</button>
    </div>
    <ol>
      <li v-for="s in steps" :key="s.label" :class="{ done: s.done }">
        <span class="tick" aria-hidden="true">{{ s.done ? "✓" : "" }}</span>
        <RouterLink v-if="!s.done" :to="s.to">{{ $t(s.label) }}</RouterLink>
        <span v-else>{{ $t(s.label) }}</span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.start { padding: 16px 18px; margin-bottom: 14px; }
.head { display: flex; align-items: center; gap: 10px; }
.head h2 { margin: 0; font-size: 16px; }
.spacer { flex: 1; }
ol { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px; }
li { display: flex; align-items: center; gap: 8px; font-size: 14px; }
li.done { color: var(--muted); text-decoration: line-through; }
.tick { width: 20px; height: 20px; border-radius: 50%; border: 2px solid var(--line-2, #cbd5e1); display: grid; place-items: center; font-size: 12px; color: #fff; flex: none; }
li.done .tick { background: var(--good); border-color: var(--good); }
.small { font-size: 12px; }
</style>
