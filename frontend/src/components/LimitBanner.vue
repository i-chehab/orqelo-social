<script setup lang="ts">
import { computed, ref } from "vue";
import type { LimitWarning } from "../api";
import { attention } from "../lib/attention";
import { dismiss, dismissed, limitMessage, warningId } from "../lib/limits";

const hidden = ref(dismissed());
const shown = computed(() => (attention.value?.limits ?? []).filter((w) => !hidden.value.has(warningId(w))));

function close(w: LimitWarning) {
  dismiss(w);
  hidden.value = dismissed();
}
</script>

<template>
  <div v-if="shown.length" class="limit-banners">
    <div v-for="w in shown" :key="warningId(w)" class="limit" :class="w.level" role="status">
      <span>{{ limitMessage(w) }}</span>
      <button class="btn ghost sm" :aria-label="$t('Dismiss')" @click="close(w)">✕</button>
    </div>
  </div>
</template>

<style scoped>
.limit-banners { display: flex; flex-direction: column; gap: 6px; max-width: 1180px; margin: 0 auto; padding: 16px 24px 0; }
.limit {
  display: flex; align-items: center; gap: 12px; justify-content: space-between;
  padding: 8px 14px; border-radius: var(--radius-sm); font-size: 13px;
  background: #fff7e6; border: 1px solid #f2d39b; color: #6b4a00;
}
.limit.full { background: #fdecec; border-color: #f0b8b8; color: #7a1f1f; }
@media (max-width: 640px) { .limit-banners { padding: 8px 12px 0; } }
</style>
