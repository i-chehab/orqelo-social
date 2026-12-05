<script setup lang="ts">
import { ref } from "vue";
import type { MediaAsset } from "../api";
import BulkScheduleDialog from "../components/BulkScheduleDialog.vue";
import MediaLibrary from "../components/MediaLibrary.vue";

const scheduling = ref<MediaAsset[] | null>(null);
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ $t("Media") }}</h1>
        <p>{{ $t("Everything you've uploaded. Reuse files from the composer; files not used by any post can be deleted.") }}</p>
      </div>
    </div>
    <section class="card block">
      <MediaLibrary mode="manage" @schedule="scheduling = $event" />
    </section>
    <BulkScheduleDialog v-if="scheduling?.length" :assets="scheduling" @close="scheduling = null" />
  </main>
</template>

<style scoped>
.block { padding: 18px; }
</style>
