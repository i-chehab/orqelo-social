<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { t } from "../i18n";
import { cropRect, croppedName, loadImage, outputSize, RATIOS, renderCrop } from "../lib/crop";
import { vDialog } from "../lib/dialog";

const props = defineProps<{ src: string; name: string }>();
const emit = defineEmits<{ close: []; done: [file: File] }>();

const img = ref<HTMLImageElement | null>(null);
const error = ref("");
const busy = ref(false);
const ratio = ref(RATIOS[1]);
const zoom = ref(1);
const px = ref(0.5);
const py = ref(0.5);

onMounted(async () => {
  try {
    img.value = await loadImage(props.src);
  } catch (e) {
    error.value = (e as Error).message;
  }
});

const rect = computed(() => img.value
  ? cropRect(img.value.naturalWidth, img.value.naturalHeight, ratio.value.w, ratio.value.h, zoom.value, px.value, py.value)
  : null);
/** The crop window as percentages of the shown image, for the overlay. */
const box = computed(() => {
  if (!img.value || !rect.value) return {};
  const W = img.value.naturalWidth, H = img.value.naturalHeight, r = rect.value;
  return { left: `${(r.x / W) * 100}%`, top: `${(r.y / H) * 100}%`, width: `${(r.w / W) * 100}%`, height: `${(r.h / H) * 100}%` };
});
const canSlideX = computed(() => !!img.value && !!rect.value && rect.value.w < img.value.naturalWidth);
const canSlideY = computed(() => !!img.value && !!rect.value && rect.value.h < img.value.naturalHeight);

async function apply() {
  if (!img.value || !rect.value) return;
  busy.value = true;
  error.value = "";
  try {
    const blob = await renderCrop(img.value, rect.value);
    emit("done", new File([blob], croppedName(props.name, ratio.value.id), { type: "image/jpeg" }));
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <form v-dialog="() => emit('close')" class="card dlg stack" role="dialog" :aria-label="$t('Crop image')" @submit.prevent="apply">
      <h2>{{ $t("Crop image") }}</h2>
      <div class="ratios" role="radiogroup" :aria-label="$t('Shape')">
        <label v-for="r in RATIOS" :key="r.id" class="ratio" :class="{ on: ratio.id === r.id }">
          <input v-model="ratio" type="radio" :value="r" name="ratio" />
          <span class="shape" :style="{ aspectRatio: `${r.w} / ${r.h}` }" aria-hidden="true" />
          <b>{{ $t(r.label) }}</b>
          <small class="muted">{{ $t(r.hint) }}</small>
        </label>
      </div>
      <div class="stage">
        <p v-if="!img && !error" class="muted">{{ $t("Loading…") }}</p>
        <div v-if="img" class="frame">
          <img :src="src" alt="" crossorigin="anonymous" />
          <div class="window" :style="box" />
        </div>
      </div>
      <div class="sliders">
        <label>{{ $t("Zoom") }} <input v-model.number="zoom" type="range" dir="ltr" min="1" max="3" step="0.05" /></label>
        <label v-if="canSlideX">{{ $t("Left / right") }} <input v-model.number="px" type="range" dir="ltr" min="0" max="1" step="0.01" /></label>
        <label v-if="canSlideY">{{ $t("Up / down") }} <input v-model.number="py" type="range" dir="ltr" min="0" max="1" step="0.01" /></label>
      </div>
      <p v-if="rect" class="hint">{{ t("The crop is saved as a new JPEG ({w}×{h}). The original stays in your library.", outputSize(rect)) }}</p>
      <p v-if="error" class="error-text">{{ error }}</p>
      <div class="row end">
        <button type="button" class="btn ghost" @click="emit('close')">{{ $t("Cancel") }}</button>
        <button type="submit" class="btn primary" :disabled="!img || busy">{{ busy ? $t("Saving…") : $t("Use this crop") }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); display: grid; place-items: center; z-index: 50; padding: 16px; }
.dlg { width: min(720px, 100%); max-height: calc(100vh - 32px); overflow: auto; padding: 20px; }
.dlg h2 { margin: 0; font-size: 17px; }
.ratios { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; }
.ratio { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 8px 6px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; text-align: center; font-size: 12px; }
.ratio input { position: absolute; opacity: 0; pointer-events: none; }
.ratio.on { border-color: var(--primary); background: var(--primary-soft); }
.ratio:has(input:focus-visible) { outline: 2px solid var(--primary); }
.shape { display: block; height: 28px; max-width: 48px; border: 2px solid currentColor; border-radius: 3px; opacity: .6; }
.stage { display: grid; place-items: center; background: #111827; border-radius: 8px; padding: 12px; min-height: 200px; }
.frame { position: relative; display: inline-block; max-width: 100%; }
.frame img { display: block; max-width: 100%; max-height: 50vh; }
.window { position: absolute; box-shadow: 0 0 0 9999px rgb(0 0 0 / 55%); outline: 2px solid #fff; pointer-events: none; }
.frame { overflow: hidden; }
.sliders { display: flex; flex-wrap: wrap; gap: 16px; }
.sliders label { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.row.end { justify-content: flex-end; }
@media (max-width: 640px) { .ratios { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
</style>
