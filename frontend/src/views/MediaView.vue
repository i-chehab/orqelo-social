<script setup lang="ts">
import MediaLibrary from "../components/MediaLibrary.vue";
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
      <MediaLibrary mode="manage" />
    </section>
  </main>
</template>

<style scoped>
.block { padding: 18px; }
</style>
