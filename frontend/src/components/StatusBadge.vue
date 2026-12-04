<script setup lang="ts">
import type { TargetStatus } from "../api";
import { STATUS_LABELS, STATUS_TONE } from "../lib/platforms";

defineProps<{ status: TargetStatus }>();
</script>

<template>
  <span class="badge" :class="STATUS_TONE[status]">{{ $t(STATUS_LABELS[status]) }}</span>
</template>

<style scoped>
.badge {
  display: inline-flex; align-items: center; height: 22px; padding: 0 8px;
  border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap;
  background: #f1f2f4; color: var(--ink-2);
}
.info { background: var(--info-soft); color: var(--info); }
.good { background: var(--good-soft); color: var(--good); }
.warn { background: var(--warn-soft); color: var(--warn); }
.bad { background: var(--bad-soft); color: var(--bad); }
</style>
