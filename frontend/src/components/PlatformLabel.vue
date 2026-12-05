<script setup lang="ts">
import type { Platform } from "../api";
import { PLATFORMS } from "../lib/platforms";

defineProps<{ platform: Platform; name?: string }>();
</script>

<template>
  <span class="pl">
    <span class="dot" :style="{ background: PLATFORMS[platform].color }" />
    <span class="txt">
      <span class="p">{{ $t(PLATFORMS[platform].label) }}</span>
      <span v-if="name" class="n"><bdi>{{ name }}</bdi></span>
    </span>
  </span>
</template>

<style scoped>
.pl { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
.txt { display: flex; flex-direction: column; min-width: 0; line-height: 1.3; }
.p { font-size: 12px; color: var(--muted); }
.n { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.txt .p:only-child { font-size: inherit; color: inherit; font-weight: 550; }
</style>
