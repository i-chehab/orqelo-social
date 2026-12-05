<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, ApiError, type Snippet, type Usage, type CaptionLanguage, type MediaAsset, type Platform, type PostFormat, type PostTemplate, type SocialAccount, type TikTokCreatorInfo } from "../api";
import { commercialLabel, PRIVACY_LABELS, sharedPrivacyOptions, tiktokProblem } from "../lib/tiktok";
import { hasBusinessTimeZone, serverConfig, needsApproval } from "../lib/config";
import { timeZone } from "../lib/tz";
import { insertSnippet } from "../lib/snippets";
import { trackedLinks } from "../lib/utm";
import { grabFrame } from "../lib/thumbnail";
import { hasLink, xLength } from "../lib/x";
import PlatformLabel from "../components/PlatformLabel.vue";
import MediaLibrary from "../components/MediaLibrary.vue";
import CropDialog from "../components/CropDialog.vue";
import { vDialog } from "../lib/dialog";
import PostPreview from "../components/PostPreview.vue";
import { AI_LABEL_PLATFORMS, buildPostInput, defaultOptions, linkProblem, optionsFromTargets, type PlatformOptions } from "../lib/compose";
import { fromLocalInput, toLocalInput } from "../lib/dates";
import { ACCEPT, checkFile, fmtDuration, readMeta } from "../lib/media";
import { checkPlatform, FORMAT_LABELS, PLATFORMS } from "../lib/platforms";
import { intlLocale, t } from "../i18n";
import { toast } from "../lib/toast";

const props = defineProps<{ id?: string }>();
const router = useRouter();
const route = useRoute();
const createdId = ref<number | null>(null); // set if "Publish now" created a post but then failed
const editingId = computed(() => (props.id ? Number(props.id) : createdId.value));

interface Item {
  key: number;
  kind: "image" | "video";
  preview: string;
  name: string;
  asset?: MediaAsset;
  uploading: boolean;
  /** 0..1 while a direct upload is sending. */
  progress?: number;
  error?: string;
  duration?: number | null;
  width?: number | null;
  height?: number | null;
  mime?: string;
  size?: number;
  /** Describes the image for screen readers. */
  alt?: string;
}

const accounts = ref<SocialAccount[]>([]);
const selected = ref<number[]>([]);
const format = ref<PostFormat>("feed");
const caption = ref("");
const items = ref<Item[]>([]);
const options = reactive<PlatformOptions>(defaultOptions());
const captions = reactive<Record<number, string>>({}); // per-account overrides
const aiLanguage = ref<CaptionLanguage>("auto");
const aiBusy = ref(false);
const showPerAccount = ref(false);
const usage = ref<Usage | null>(null);
const libraryOpen = ref(false);
const when = ref(""); // datetime-local
const REPEAT_CHOICES = [1, 2, 4, 8, 12, 26];
const repeatWeeks = ref<number | null>(null);
const repeatUntil = ref("");
const utmCampaign = ref("");
const tracked = computed(() => trackedLinks(
  [caption.value, ...Object.values(captions)].join("\n"), serverConfig.value?.utm_domains ?? [],
  [options.facebook.link, options.linkedin.link].filter(Boolean)));
const busy = ref(false);
const formError = ref("");
const targetErrors = ref<Record<string, string>>({});
const locked = ref(false); // editing a post that already went out
const dragging = ref(false);
let nextKey = 1;
const objectUrls: string[] = [];

const FORMATS: PostFormat[] = ["feed", "carousel", "reel", "story"];

const usable = computed(() => accounts.value.filter((a) => a.status === "active"));
const chosen = computed(() => accounts.value.filter((a) => selected.value.includes(a.id)));
const platforms = computed(() => [...new Set(chosen.value.map((a) => a.platform))] as Platform[]);
// What we know about each file: from the server once uploaded, else from the browser.
const mediaKinds = computed(() => items.value.map((i) => ({
  kind: i.kind,
  mime_type: i.asset?.mime_type ?? i.mime,
  width: i.asset?.width ?? i.width ?? null,
  height: i.asset?.height ?? i.height ?? null,
  duration_seconds: i.asset?.duration_seconds ?? i.duration ?? null,
  size_bytes: i.asset?.size_bytes ?? i.size,
})));

// --------------------------------------------------- TikTok direct post
const config = serverConfig;
const directPost = computed(() => !!config.value?.tiktok_direct_post && platforms.value.includes("tiktok"));
const creators = reactive<Record<number, { info?: TikTokCreatorInfo; error?: string }>>({});
const tiktokAccounts = computed(() => chosen.value.filter((a) => a.platform === "tiktok"));
const tiktokInfos = computed(() =>
  tiktokAccounts.value.map((a) => creators[a.id]?.info).filter((i): i is TikTokCreatorInfo => !!i));
const privacyChoices = computed(() => sharedPrivacyOptions(tiktokInfos.value));
const isPhotoPost = computed(() => items.value.length > 0 && items.value.every((i) => i.kind === "image"));
const videoSeconds = computed(() => {
  const v = items.value.find((i) => i.kind === "video");
  return v ? (v.duration ?? v.asset?.duration_seconds ?? null) : null;
});
const creatorDisabled = (key: "comment_disabled" | "duet_disabled" | "stitch_disabled") =>
  tiktokInfos.value.some((i) => i[key]);
const tiktokLabel = computed(() => commercialLabel(options.tiktok));

// ------------------------------------------------- Instagram cover frame
const coverEl = ref<HTMLVideoElement | null>(null);
const coverVideo = computed(() => (items.value.length === 1 && items.value[0].kind === "video" ? items.value[0] : null));
const coverMaxMs = computed(() => {
  const d = coverVideo.value?.duration ?? coverVideo.value?.asset?.duration_seconds;
  return d ? Math.floor(d * 1000) : 0;
});
function seekCover() {
  if (coverEl.value) coverEl.value.currentTime = options.instagram.cover_ms / 1000;
}
watch([coverVideo, coverMaxMs], ([v, max]) => {
  // A cover only makes sense for the one video it was picked on.
  if (!v || (max && options.instagram.cover_ms > max)) options.instagram.cover_ms = 0;
});

// ---------------------------------------------------------- saved text
const captionEl = ref<HTMLTextAreaElement | null>(null);
const savedOpen = ref(false);
const snippets = ref<Snippet[] | null>(null);

async function toggleSaved() {
  savedOpen.value = !savedOpen.value;
  if (savedOpen.value && snippets.value === null) {
    try {
      snippets.value = await api.snippets.list();
    } catch (e) {
      snippets.value = [];
      toast((e as Error).message, "bad");
    }
  }
}

function useSnippet(s: Snippet) {
  const el = captionEl.value;
  const r = insertSnippet(caption.value, s.kind, s.text, el ? el.selectionStart : null);
  caption.value = r.caption;
  savedOpen.value = false;
  requestAnimationFrame(() => { el?.focus(); el?.setSelectionRange(r.cursor, r.cursor); });
}

// Close the menu on Escape or a click elsewhere.
function closeSaved(e: Event) {
  if (!savedOpen.value) return;
  if (e instanceof KeyboardEvent ? e.key === "Escape" : !(e.target as Element).closest?.(".saved-wrap"))
    savedOpen.value = false;
}
onMounted(() => { document.addEventListener("click", closeSaved); document.addEventListener("keydown", closeSaved); });
onBeforeUnmount(() => { document.removeEventListener("click", closeSaved); document.removeEventListener("keydown", closeSaved); });

async function saveCaption() {
  const name = window.prompt(t("Name for this caption"), caption.value.split("\n")[0].slice(0, 60));
  if (!name?.trim()) return;
  try {
    const s = await api.snippets.create({ kind: "caption", name: name.trim(), text: caption.value });
    snippets.value = [...(snippets.value ?? []), s];
    savedOpen.value = false;
    toast(t("Caption saved."), "good");
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

// Where the "Made with AI" label actually lands, for the chosen accounts.
const aiLabelHint = computed(() => {
  const labelled = platforms.value.filter((p) =>
    AI_LABEL_PLATFORMS.includes(p) && (p !== "tiktok" || directPost.value));
  const unlabelled = platforms.value.filter((p) => !labelled.includes(p));
  if (!platforms.value.length) return t("Instagram, YouTube, TikTok and X show an AI label on the post.");
  const names = (ps: Platform[]) => ps.map((p) => t(PLATFORMS[p].label)).join(t(", "));
  if (!unlabelled.length) return t("Labelled as AI-generated on {platforms}.", { platforms: names(labelled) });
  if (!labelled.length) return t("{platforms} won't show an AI label.", { platforms: names(unlabelled) });
  return t("Labelled on {labelled}; {unlabelled} won't show the label.",
    { labelled: names(labelled), unlabelled: names(unlabelled) });
});

async function loadCreator(id: number) {
  creators[id] = {};
  try {
    creators[id] = { info: await api.accounts.tiktokCreator(id) };
  } catch (e) {
    creators[id] = { error: t("TikTok says this account can't post right now. Try again later.") + ` (${(e as Error).message})` };
  }
}
watch([directPost, tiktokAccounts], () => {
  if (!directPost.value) return;
  for (const a of tiktokAccounts.value) if (!creators[a.id]) loadCreator(a.id);
}, { immediate: true });
// Interactions the creator turned off in TikTok can't be turned on here.
watch(tiktokInfos, () => {
  if (creatorDisabled("comment_disabled")) options.tiktok.allow_comment = false;
  if (creatorDisabled("duet_disabled")) options.tiktok.allow_duet = false;
  if (creatorDisabled("stitch_disabled")) options.tiktok.allow_stitch = false;
});
// Branded content can't be private.
watch(() => options.tiktok.brand_content, (on) => {
  if (on && options.tiktok.privacy_level === "SELF_ONLY") options.tiktok.privacy_level = "";
});

function tiktokIssue(a: SocialAccount): string | null {
  if (a.platform !== "tiktok" || !directPost.value) return null;
  const c = creators[a.id];
  if (!c || (!c.info && !c.error)) return t("Checking the TikTok account…");
  if (c.error) return c.error;
  return tiktokProblem(options.tiktok, [c.info!], { isPhoto: isPhotoPost.value, videoSeconds: videoSeconds.value });
}

const issues = computed(() =>
  chosen.value.map((a) => ({
    account: a,
    problem: targetErrors.value[String(a.id)]
      ?? checkPlatform(a.platform, format.value, mediaKinds.value, caption.value)
      ?? tiktokIssue(a)
      ?? xIssue(a)
      ?? linkProblem(a.platform, format.value, options, mediaKinds.value),
  })),
);
function xIssue(a: SocialAccount): string | null {
  if (a.platform !== "x") return null;
  const text = captions[a.id] ?? caption.value;
  const limit = serverConfig.value?.x_max_chars ?? 280;
  const n = xLength(text);
  if (n > limit) return t("X allows {limit} characters; this is {n} (links count as 23)", { limit, n });
  if (serverConfig.value && !serverConfig.value.x_allow_links && hasLink(text)) return t("Links aren't allowed in X posts on this server");
  return null;
}
const blocking = computed(() => issues.value.filter((i) => i.problem));
const uploading = computed(() => items.value.some((i) => i.uploading));
const failedUploads = computed(() => items.value.some((i) => i.error));

// Reel options, the cover of a single video, or the first comment (when on).
const showInstagramOptions = computed(() => platforms.value.includes("instagram") && (
  format.value === "reel" || (format.value === "feed" && !!coverVideo.value)
  || (!!serverConfig.value?.instagram_first_comment && format.value !== "story")));
const hasOptions = computed(() =>
  (platforms.value.includes("facebook") && format.value === "feed") ||
  (platforms.value.includes("linkedin") && format.value === "feed") ||
  showInstagramOptions.value ||
  platforms.value.includes("youtube") ||
  platforms.value.includes("tiktok"),
);

const xLimit = computed(() => serverConfig.value?.x_max_chars ?? PLATFORMS.x.captionLimit);
const limitOf = (p: Platform) => (p === "x" ? xLimit.value : PLATFORMS[p].captionLimit);
const captionLimit = computed(() => {
  const limits = platforms.value.map(limitOf);
  return limits.length ? Math.min(...limits) : null;
});
/** X counts links and some characters differently; use its count when X sets the limit. */
const countFor = (p: Platform | null, text: string) => (p === "x" ? xLength(text) : text.length);
const captionCount = computed(() =>
  countFor(platforms.value.includes("x") && captionLimit.value === xLimit.value ? "x" : null, caption.value));

const canSend = computed(
  () => chosen.value.length > 0 && !blocking.value.length && !uploading.value && !failedUploads.value && !busy.value && !locked.value,
);
const canDraft = computed(() => chosen.value.length > 0 && !uploading.value && !busy.value && !locked.value);

watch([format, caption, items, selected], () => {
  targetErrors.value = {};
  formError.value = "";
}, { deep: true });

function toggle(id: number) {
  selected.value = selected.value.includes(id) ? selected.value.filter((x) => x !== id) : [...selected.value, id];
}

// ------------------------------------------------------------------ media
function addFiles(files: FileList | File[]) {
  for (const file of Array.from(files)) {
    const problem = checkFile(file);
    if (problem) {
      toast(`${file.name}: ${problem}`, "bad");
      continue;
    }
    const preview = URL.createObjectURL(file);
    objectUrls.push(preview);
    const item = reactive<Item>({
      key: nextKey++, kind: file.type.startsWith("video/") ? "video" : "image",
      preview, name: file.name, uploading: true, mime: file.type, size: file.size,
    });
    items.value.push(item);
    upload(item, file);
  }
}

async function upload(item: Item, file: File) {
  try {
    const meta = await readMeta(file, item.preview);
    item.duration = meta.duration_seconds ?? null;
    item.width = meta.width ?? null;
    item.height = meta.height ?? null;
    item.asset = await api.media.upload(file, meta, {
      direct: !!serverConfig.value?.direct_uploads, onProgress: (f) => (item.progress = f),
    });
    if (item.kind === "video" && item.asset) {
      // Best effort: the library and drawer show this instead of loading the video.
      grabFrame(item.preview).then((jpeg) => api.media.setThumbnail(item.asset!.id, jpeg))
        .then((a) => { if (item.asset) item.asset.thumbnail_url = a.thumbnail_url; }).catch(() => {});
    }
  } catch (e) {
    item.error = (e as Error).message;
  } finally {
    item.uploading = false;
  }
}

// Crop: the result is uploaded as a new image and takes the old one's place.
const cropping = ref<Item | null>(null);
function onCropped(file: File) {
  const old = cropping.value;
  cropping.value = null;
  if (!old) return;
  const i = items.value.indexOf(old);
  const preview = URL.createObjectURL(file);
  objectUrls.push(preview);
  const item = reactive<Item>({
    key: nextKey++, kind: "image", preview, name: file.name, uploading: true,
    mime: file.type, size: file.size, alt: old.alt,
  });
  if (i >= 0) items.value.splice(i, 1, item);
  else items.value.push(item);
  upload(item, file);
}

function addFromLibrary(assets: MediaAsset[]) {
  for (const a of assets) {
    if (items.value.some((i) => i.asset?.id === a.id)) continue;
    items.value.push({
      key: nextKey++, kind: a.kind, preview: a.public_url, name: "", asset: a,
      uploading: false, duration: a.duration_seconds,
    });
  }
  libraryOpen.value = false;
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  if (e.dataTransfer?.files.length) addFiles(e.dataTransfer.files);
}

function onPick(e: Event) {
  const input = e.target as HTMLInputElement;
  if (input.files) addFiles(input.files);
  input.value = "";
}

function move(i: number, d: -1 | 1) {
  const j = i + d;
  if (j < 0 || j >= items.value.length) return;
  const list = [...items.value];
  [list[i], list[j]] = [list[j], list[i]];
  items.value = list;
}

function removeItem(i: number) {
  items.value = items.value.filter((_, k) => k !== i);
}

// --------------------------------------------------------------------- AI
async function adaptCaptions() {
  if (!caption.value.trim() || !chosen.value.length) return;
  aiBusy.value = true;
  try {
    const { variants } = await api.ai.captions({
      caption: caption.value, platforms: platforms.value, format: format.value, language: aiLanguage.value,
    });
    for (const a of chosen.value) {
      const v = variants[a.platform];
      if (v) captions[a.id] = v.caption;
    }
    const yt = variants.youtube;
    if (yt?.title && !options.youtube.title.trim()) options.youtube.title = yt.title;
    showPerAccount.value = true;
    toast(t("Captions written for each platform. Review them before posting."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    aiBusy.value = false;
  }
}

function resetCaption(id: number) {
  delete captions[id];
}

// ------------------------------------------------------------------ queue
const bestBusy = ref(false);
const bestNote = ref("");
async function pickBestTime() {
  bestBusy.value = true;
  bestNote.value = "";
  try {
    const r = await api.queue.best(chosen.value.map((a) => a.id), editingId.value);
    if (!r.scheduled_at) {
      bestNote.value = t("Not enough measured posts yet, and no posting times set in Settings.");
      return;
    }
    when.value = toLocalInput(r.scheduled_at);
    bestNote.value = r.source === "best_time" && r.slot
      ? t("Best on {day} around {hour}: your posts then average {n} interactions ({posts} posts).", {
        // Shown in the composer's time zone (the slot itself is in the business one).
        day: new Intl.DateTimeFormat(intlLocale(), { weekday: "long", timeZone: timeZone.value }).format(new Date(r.scheduled_at)),
        hour: new Intl.DateTimeFormat(intlLocale(), { hour: "numeric", timeZone: timeZone.value }).format(new Date(r.scheduled_at)),
        n: fmtInt(Math.round(r.slot.avg_engagement)), posts: r.slot.posts })
      : t("Not enough measured posts yet, so this is your next posting time from Settings.");
  } catch (e) {
    toast((e as Error).message, "bad");
  } finally {
    bestBusy.value = false;
  }
}

async function addToQueue() {
  try {
    const { scheduled_at } = await api.queue.next(chosen.value.map((a) => a.id), editingId.value);
    if (!scheduled_at) {
      toast(t("No free posting time. Set posting times in Settings first."), "bad", 7000);
      return;
    }
    when.value = toLocalInput(scheduled_at);
    await save("schedule");
  } catch (e) {
    toast((e as Error).message, "bad");
  }
}

// ----------------------------------------------------------------- submit
function input(scheduledAt: string | null) {
  return buildPostInput({
    format: format.value,
    caption: caption.value,
    scheduledAt,
    accounts: chosen.value,
    mediaIds: items.value.filter((i) => i.asset).map((i) => i.asset!.id),
    options,
    captions,
    alts: Object.fromEntries(items.value.filter((i) => i.asset && i.alt).map((i) => [i.asset!.id, i.alt!])),
    repeatWeeks: repeatWeeks.value,
    repeatUntil: repeatUntil.value,
    utmCampaign: utmCampaign.value,
  });
}

async function save(mode: "draft" | "schedule" | "now") {
  formError.value = "";
  targetErrors.value = {};
  let scheduledAt: string | null = null;
  if (mode === "schedule") {
    scheduledAt = fromLocalInput(when.value);
    if (!scheduledAt) return (formError.value = t("Pick a date and time."));
    if (new Date(scheduledAt).getTime() < Date.now()) return (formError.value = t("That time is in the past."));
  }
  busy.value = true;
  try {
    const data = input(scheduledAt);
    let post = editingId.value
      ? await api.posts.update(editingId.value, data)
      : await api.posts.create(data);
    if (!props.id) createdId.value = post.id; // retries update this post instead of creating another
    if (mode === "now") post = await api.posts.publishNow(post.id);
    toast(
      mode === "now" ? t("Publishing now.")
        : mode === "schedule" ? (post.approval === "pending" ? t("Sent for approval.") : t("Scheduled."))
          : t("Draft saved."),
      "good",
    );
    if (directPost.value && mode !== "draft")
      toast(t("TikTok can take a few minutes to process a post before it shows on the profile."), "info", 7000);
    router.push({ name: "posts", query: { open: String(post.id) } });
  } catch (e) {
    if (e instanceof ApiError) {
      targetErrors.value = e.targetErrors;
      const rest = ApiError.summarize(e.status, e.fields);
      if (rest && !(Object.keys(e.targetErrors).length && rest.startsWith("Request failed"))) formError.value = rest;
    } else {
      formError.value = (e as Error).message;
    }
  } finally {
    busy.value = false;
  }
}

// ------------------------------------------------- hashtag suggestions
const allTagIdeas = ref<{ tag: string; posts: number; avg_engagement: number }[]>([]);
const tagIdeas = computed(() => {
  const have = new Set((caption.value.match(/#[^\s#]+/g) ?? []).map((h) => h.slice(1).toLowerCase()));
  return allTagIdeas.value.filter((h) => !have.has(h.tag)).slice(0, 10);
});
function addTag(tag: string) {
  caption.value = insertSnippet(caption.value, "hashtags", "#" + tag, null).caption;
}
api.hashtags().then((r) => (allTagIdeas.value = r.hashtags)).catch(() => {});

// -------------------------------------------------------------- templates
const templates = ref<PostTemplate[]>([]);
const savingTemplate = ref(false);
const templateName = ref("");

/** Fill the composer from a template, skipping accounts that can't post now. */
function applyTemplate(tpl: PostTemplate) {
  format.value = tpl.format;
  caption.value = tpl.caption;
  selected.value = tpl.account_ids.filter((id) => usable.value.some((a) => a.id === id));
  const platformOf = (id: string) => accounts.value.find((a) => a.id === Number(id))?.platform;
  Object.assign(options, optionsFromTargets(Object.entries(tpl.target_options)
    .filter(([id]) => platformOf(id)).map(([id, o]) => ({ platform: platformOf(id)!, options: o }))));
  for (const k of Object.keys(captions)) delete captions[Number(k)];
  for (const [id, text] of Object.entries(tpl.target_captions)) if (text) captions[Number(id)] = text;
  showPerAccount.value = Object.values(tpl.target_captions).some(Boolean);
  items.value = tpl.media.map((m) => ({
    key: nextKey++, kind: m.kind, preview: m.public_url, name: "", asset: m,
    uploading: false, duration: m.duration_seconds, alt: tpl.media_alt?.[String(m.id)] ?? "",
  }));
  repeatWeeks.value = tpl.repeat_weeks;
  const missing = tpl.media_ids.length - tpl.media.length;
  const droppedAccounts = tpl.account_ids.length - selected.value.length;
  if (missing || droppedAccounts)
    toast(t("Template loaded. Skipped: {files} deleted files, {accounts} accounts that can't post now.",
      { files: missing, accounts: droppedAccounts }), "info", 7000);
}

function onPickTemplate(e: Event) {
  const el = e.target as HTMLSelectElement;
  const tpl = templates.value.find((x) => x.id === Number(el.value));
  el.value = "";
  if (tpl) applyTemplate(tpl);
}

async function saveTemplate() {
  const name = templateName.value.trim();
  if (!name) return;
  const body = input(null);
  try {
    const tpl = await api.templates.create({
      name, format: body.format, caption: body.caption, account_ids: body.account_ids, media_ids: body.media_ids,
      media_alt: body.media_alt, target_options: body.target_options ?? {}, target_captions: body.target_captions ?? {},
      repeat_weeks: body.repeat_weeks ?? null,
    });
    templates.value = [...templates.value, tpl].sort((a, b) => a.name.localeCompare(b.name));
    savingTemplate.value = false;
    templateName.value = "";
    toast(t("Saved as a template."), "good");
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  }
}

// ------------------------------------------------------------------- load
onMounted(async () => {
  try {
    accounts.value = (await api.accounts.list()).results;
    api.usage().then((u) => (usage.value = u)).catch(() => {});
    api.templates.list().then((x) => {
      templates.value = x;
      const want = Number(route.query.template);
      const tpl = !editingId.value && !route.query.from && x.find((t) => t.id === want);
      if (tpl) applyTemplate(tpl);
    }).catch(() => {});
    const sourceId = editingId.value ?? (route.query.from ? Number(route.query.from) : null);
    if (sourceId) {
      const post = await api.posts.get(sourceId);
      format.value = post.format;
      caption.value = post.caption;
      selected.value = post.targets.map((t) => t.account);
      if (editingId.value) {
        when.value = toLocalInput(post.scheduled_at); // duplicates start unscheduled
        repeatWeeks.value = post.repeat_weeks;
        repeatUntil.value = post.repeat_until ?? "";
        utmCampaign.value = post.utm_campaign ?? "";
      }
      Object.assign(options, optionsFromTargets(post.targets));
      for (const t of post.targets) if (t.caption_override) captions[t.account] = t.caption_override;
      showPerAccount.value = post.targets.some((t) => t.caption_override);
      items.value = post.media.map((m) => ({
        key: nextKey++, kind: m.kind, preview: m.public_url, name: "", asset: m,
        uploading: false, duration: m.duration_seconds, alt: post.media_alt?.[String(m.id)] ?? "",
      }));
      const editable = ["draft", "scheduled", "failed", "cancelled"];
      locked.value = !!editingId.value && post.targets.some((t) => !editable.includes(t.status));
      // a duplicate can't target accounts that were disconnected since
      if (!editingId.value) selected.value = selected.value.filter((id) => usable.value.some((a) => a.id === id));
    } else if (usable.value.length === 1) {
      selected.value = [usable.value[0].id];
    }
  } catch (e) {
    formError.value = (e as Error).message;
  }
});

onBeforeUnmount(() => objectUrls.forEach((u) => URL.revokeObjectURL(u)));

const minWhen = computed(() => toLocalInput(new Date().toISOString()));
const fmtInt = (n: number) => new Intl.NumberFormat(intlLocale()).format(n);
</script>

<template>
  <main class="page">
    <div class="page-head">
      <div>
        <h1>{{ editingId ? $t("Edit post") : route.query.from ? $t("Duplicate post") : $t("New post") }}</h1>
        <p>{{ $t("Write once, send to every account you pick.") }}</p>
      </div>
      <select v-if="templates.length && !editingId && !locked" class="input tpl-pick" :aria-label="$t('Start from a template')" @change="onPickTemplate">
        <option value="">{{ $t("Start from a template…") }}</option>
        <option v-for="x in templates" :key="x.id" :value="x.id">{{ x.name }}</option>
      </select>
    </div>

    <p v-if="locked" class="banner">{{ $t("This post is already publishing or published, so it can't be edited.") }}</p>

    <div class="layout">
      <div class="stack main">
        <!-- accounts -->
        <section class="card block">
          <div class="block-head">
            <h2>{{ $t("Post to") }}</h2>
            <RouterLink class="btn ghost sm" to="/accounts">{{ $t("Manage accounts") }}</RouterLink>
          </div>
          <p v-if="!accounts.length" class="muted">
            {{ $t("No accounts yet.") }} <RouterLink to="/accounts">{{ $t("Connect an account to start.") }}</RouterLink>
          </p>
          <div class="chips">
            <button
              v-for="a in accounts"
              :key="a.id"
              type="button"
              class="chip"
              :class="{ on: selected.includes(a.id) }"
              :disabled="a.status !== 'active' || locked"
              :title="a.status !== 'active' ? $t('Reconnect this account first') : ''"
              @click="toggle(a.id)"
            >
              <PlatformLabel :platform="a.platform" :name="a.display_name || a.external_id" />
              <span v-if="a.status !== 'active'" class="chip-note">{{ $t("reconnect") }}</span>
            </button>
          </div>
        </section>

        <!-- format + caption + media -->
        <section class="card block stack">
          <div class="tabs" role="tablist">
            <button
              v-for="f in FORMATS" :key="f" role="tab" type="button"
              :aria-selected="format === f" :class="{ on: format === f }" :disabled="locked"
              @click="format = f"
            >{{ $t(FORMAT_LABELS[f]) }}</button>
          </div>

          <label class="field">
            <span>{{ $t("Caption") }}</span>
            <textarea ref="captionEl" v-model="caption" dir="auto" class="input" :disabled="locked" :placeholder="$t('What do you want to say?')" />
            <span class="hint row">
              <span v-if="format === 'story'">{{ $t("Stories don't show a caption on Instagram.") }}</span>
              <span class="spacer" />
              <span :class="{ over: captionLimit && captionCount > captionLimit }">
                {{ captionCount }}<template v-if="captionLimit"> / {{ fmtInt(captionLimit) }}</template>
              </span>
            </span>
          </label>

          <div class="ai-row">
            <button
              type="button" class="btn sm"
              :disabled="locked || aiBusy || !caption.trim() || !chosen.length"
              :title="!chosen.length ? $t('Pick accounts first') : !caption.trim() ? $t('Write a draft first') : ''"
              @click="adaptCaptions"
            >{{ aiBusy ? $t("Writing…") : "✨ " + $t("Write a version for each platform") }}</button>
            <select v-model="aiLanguage" class="input lang" :disabled="locked || aiBusy" :aria-label="$t('Caption language')">
              <option value="auto">{{ $t("Same language as draft") }}</option>
              <option value="ar">{{ $t("Arabic") }}</option>
              <option value="en">{{ $t("English") }}</option>
              <option value="ar+en">{{ $t("Arabic + English") }}</option>
            </select>
            <div class="saved-wrap">
              <button type="button" class="btn sm" :disabled="locked" :aria-expanded="savedOpen" @click="toggleSaved">
                {{ $t("Saved text") }} ▾
              </button>
              <div v-if="savedOpen" class="saved card" role="menu">
                <p v-if="snippets === null" class="muted small">{{ $t("Loading…") }}</p>
                <template v-else>
                  <p v-if="!snippets.length" class="muted small">{{ $t("Nothing saved yet. Save a caption here, or add hashtag groups in Settings.") }}</p>
                  <template v-for="group in (['caption', 'hashtags'] as const)" :key="group">
                    <h4 v-if="snippets.some((s) => s.kind === group)">{{ group === "caption" ? $t("Captions") : $t("Hashtag groups") }}</h4>
                    <button v-for="s in snippets.filter((x) => x.kind === group)" :key="s.id" type="button" role="menuitem"
                            class="snip" @click="useSnippet(s)">
                      <b>{{ s.name }}</b><span dir="auto">{{ s.text.slice(0, 80) }}</span>
                    </button>
                  </template>
                </template>
                <div class="row foot">
                  <button type="button" class="btn ghost sm" :disabled="!caption.trim()" @click="saveCaption">{{ $t("Save this caption…") }}</button>
                  <RouterLink to="/settings#saved" class="small">{{ $t("Manage") }}</RouterLink>
                </div>
              </div>
            </div>
            <span class="spacer" />
            <button v-if="chosen.length > 1 || showPerAccount" type="button" class="btn ghost sm" @click="showPerAccount = !showPerAccount">
              {{ showPerAccount ? $t("Hide per-account captions") : $t("Edit per-account captions") }}
            </button>
          </div>

          <div v-if="tagIdeas.length && !locked" class="tag-ideas">
            <span class="hint">{{ $t("Hashtags that worked for you:") }}</span>
            <button v-for="h in tagIdeas" :key="h.tag" type="button" class="tag-idea" dir="auto"
                    :title="$t('{e} interactions per post on average, {n} posts', { e: h.avg_engagement, n: h.posts })"
                    @click="addTag(h.tag)">#{{ h.tag }}</button>
          </div>

          <label class="check ai-label">
            <input v-model="options.common.ai_generated" type="checkbox" :disabled="locked" />
            <span>{{ $t("Made with AI") }}
              <span class="hint">{{ aiLabelHint }}</span></span>
          </label>

          <div v-if="showPerAccount && chosen.length" class="per-account">
            <div v-for="a in chosen" :key="a.id" class="pa">
              <div class="row">
                <PlatformLabel :platform="a.platform" :name="a.display_name" />
                <span class="spacer" />
                <span class="hint">{{ countFor(a.platform, captions[a.id] ?? caption) }} / {{ fmtInt(limitOf(a.platform)) }}</span>
                <button v-if="captions[a.id] !== undefined" type="button" class="btn ghost sm" :disabled="locked" @click="resetCaption(a.id)">{{ $t("Use main") }}</button>
              </div>
              <textarea
                dir="auto" class="input small" :disabled="locked"
                :value="captions[a.id] ?? ''" :placeholder="caption || $t('Uses the main caption')"
                @input="captions[a.id] = ($event.target as HTMLTextAreaElement).value"
              />
            </div>
          </div>

          <div class="field">
            <span>{{ $t("Media") }}</span>
            <div
              class="drop" :class="{ over: dragging }"
              @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="onDrop"
            >
              <div v-if="items.length" class="thumbs">
                <figure v-for="(it, i) in items" :key="it.key" class="thumb" :class="{ bad: it.error }">
                  <video v-if="it.kind === 'video'" :src="it.preview" muted preload="metadata" />
                  <img v-else :src="it.preview" alt="" />
                  <span v-if="it.kind === 'video' && it.duration" class="dur">{{ fmtDuration(it.duration) }}</span>
                  <span v-if="it.uploading" class="state">{{ it.progress !== undefined && it.progress < 1 ? `${Math.round(it.progress * 100)}%` : $t("Uploading…") }}</span>
                  <span v-else-if="it.error" class="state err" :title="it.error">{{ $t("Upload failed") }}</span>
                  <input v-if="it.kind === 'image'" v-model="it.alt" class="alt-in" dir="auto" maxlength="1000"
                         :disabled="locked" :placeholder="$t('Alt text')" :aria-label="$t('Describe this image for people using screen readers')" />
                  <div v-if="!locked" class="thumb-actions">
                    <button type="button" :title="$t('Move earlier')" :disabled="i === 0" @click="move(i, -1)"><span class="flip">‹</span></button>
                    <button v-if="it.kind === 'image' && !it.uploading && !it.error" type="button" :title="$t('Crop')" :aria-label="$t('Crop')" @click="cropping = it">⧉</button>
                    <button type="button" :title="$t('Remove')" @click="removeItem(i)">✕</button>
                    <button type="button" :title="$t('Move later')" :disabled="i === items.length - 1" @click="move(i, 1)"><span class="flip">›</span></button>
                  </div>
                </figure>
              </div>
              <label v-if="!locked" class="pick">
                <input type="file" :accept="ACCEPT" multiple hidden @change="onPick" />
                <span class="btn sm">{{ $t("Add images or video") }}</span>
                <button type="button" class="btn sm" @click.prevent="libraryOpen = true">{{ $t("From library") }}</button>
                <span class="hint">{{ $t("or drop files here") }} · JPEG, PNG, MP4, MOV</span>
              </label>
              <p v-if="items.some((i) => i.kind === 'image')" class="hint">
                {{ $t("Alt text describes an image for people using screen readers. Sent to Instagram (feed and carousel images), Facebook and LinkedIn.") }}
              </p>
            </div>
          </div>
        </section>

        <!-- per-platform options -->
        <section v-if="hasOptions" class="card block stack">
          <h2>{{ $t("Platform options") }}</h2>
          <div v-if="platforms.includes('facebook') && format === 'feed'" class="opt">
            <h3>Facebook</h3>
            <label class="field">
              <span>{{ $t("Link (optional)") }}</span>
              <input v-model="options.facebook.link" class="input" type="url" placeholder="https://" :disabled="locked" />
              <span class="hint">{{ $t("Facebook shows the page's own preview, so the post can't also have an image.") }}</span>
            </label>
          </div>
          <div v-if="platforms.includes('linkedin') && format === 'feed'" class="opt">
            <h3>LinkedIn</h3>
            <label class="field">
              <span>{{ $t("Link (optional)") }}</span>
              <input v-model="options.linkedin.link" class="input" type="url" placeholder="https://" :disabled="locked" />
            </label>
            <template v-if="options.linkedin.link.trim()">
              <label class="field">
                <span>{{ $t("Link title") }}</span>
                <input v-model="options.linkedin.link_title" dir="auto" class="input" maxlength="400" :disabled="locked" />
              </label>
              <label class="field">
                <span>{{ $t("Link description (optional)") }}</span>
                <input v-model="options.linkedin.link_description" dir="auto" class="input" :disabled="locked" />
              </label>
              <p class="hint">{{ $t("LinkedIn doesn't read the page, so the preview shows this title and description, with the post's image as the picture.") }}</p>
            </template>
          </div>
          <div v-if="showInstagramOptions" class="opt">
            <h3>Instagram</h3>
            <label v-if="format === 'reel'" class="check">
              <input v-model="options.instagram.share_to_feed" type="checkbox" :disabled="locked" />
              {{ $t("Also show the reel in the profile grid") }}
            </label>
            <div v-if="coverVideo" class="cover">
              <video ref="coverEl" :src="coverVideo.preview" muted preload="auto" playsinline @loadedmetadata="seekCover" />
              <label class="field">
                <span>{{ $t("Cover frame at {t} s", { t: (options.instagram.cover_ms / 1000).toFixed(1) }) }}</span>
                <input v-model.number="options.instagram.cover_ms" type="range" min="0" :max="coverMaxMs" step="100"
                       :disabled="locked || !coverMaxMs" @input="seekCover" />
              </label>
            </div>
            <label v-if="serverConfig?.instagram_first_comment" class="field">
              <span>{{ $t("First comment (optional)") }}</span>
              <textarea v-model="options.instagram.first_comment" class="input" rows="2" maxlength="2200" dir="auto"
                        :placeholder="$t('e.g. hashtags, added as a comment right after posting')" :disabled="locked" />
            </label>
          </div>
          <div v-if="platforms.includes('youtube')" class="opt">
            <h3>YouTube</h3>
            <div class="two">
              <label class="field">
                <span>{{ $t("Title") }}</span>
                <input v-model="options.youtube.title" dir="auto" class="input" maxlength="100" :placeholder="caption.split('\n')[0] || $t('Defaults to the caption\'s first line')" :disabled="locked" />
              </label>
              <label class="field">
                <span>{{ $t("Visibility") }}</span>
                <select v-model="options.youtube.privacy" class="input" :disabled="locked">
                  <option value="public">{{ $t("Public") }}</option>
                  <option value="unlisted">{{ $t("Unlisted") }}</option>
                  <option value="private">{{ $t("Private") }}</option>
                </select>
              </label>
            </div>
            <label class="check">
              <input v-model="options.youtube.made_for_kids" type="checkbox" :disabled="locked" />
              {{ $t("Made for kids") }}
            </label>
          </div>
          <div v-if="platforms.includes('tiktok')" class="opt tiktok">
            <h3>TikTok</h3>
            <p v-if="!directPost" class="hint">
              {{ $t("The video arrives in the creator's TikTok inbox as a draft. They tap the inbox notification and finish posting in the TikTok app.") }}
            </p>
            <template v-else>
              <ul class="creators">
                <li v-for="a in tiktokAccounts" :key="a.id">
                  <template v-if="creators[a.id]?.info">
                    <img v-if="creators[a.id]!.info!.creator_avatar_url" :src="creators[a.id]!.info!.creator_avatar_url" alt="" />
                    <span>{{ $t("Posting to {name}", { name: creators[a.id]!.info!.creator_nickname }) }}
                      <span class="muted">@{{ creators[a.id]!.info!.creator_username }}</span></span>
                  </template>
                  <span v-else-if="creators[a.id]?.error" class="error-text">{{ creators[a.id]!.error }}</span>
                  <span v-else class="muted">{{ $t("Checking the TikTok account…") }}</span>
                </li>
              </ul>
              <label class="field narrow">
                <span>{{ $t("Who can view this post") }}</span>
                <select v-model="options.tiktok.privacy_level" class="input" :disabled="locked">
                  <option value="" disabled>{{ $t("Choose…") }}</option>
                  <option v-for="p in privacyChoices" :key="p" :value="p"
                          :disabled="p === 'SELF_ONLY' && options.tiktok.brand_content"
                          :title="p === 'SELF_ONLY' && options.tiktok.brand_content ? $t('Branded content visibility cannot be set to private.') : ''">
                    {{ $t(PRIVACY_LABELS[p] ?? p) }}
                  </option>
                </select>
              </label>
              <fieldset class="toggles">
                <legend>{{ $t("Allow users to") }}</legend>
                <label class="check" :class="{ off: creatorDisabled('comment_disabled') }">
                  <input v-model="options.tiktok.allow_comment" type="checkbox" :disabled="locked || creatorDisabled('comment_disabled')" />
                  {{ $t("Comment") }}
                </label>
                <template v-if="!isPhotoPost">
                  <label class="check" :class="{ off: creatorDisabled('duet_disabled') }">
                    <input v-model="options.tiktok.allow_duet" type="checkbox" :disabled="locked || creatorDisabled('duet_disabled')" />
                    {{ $t("Duet") }}
                  </label>
                  <label class="check" :class="{ off: creatorDisabled('stitch_disabled') }">
                    <input v-model="options.tiktok.allow_stitch" type="checkbox" :disabled="locked || creatorDisabled('stitch_disabled')" />
                    {{ $t("Stitch") }}
                  </label>
                </template>
              </fieldset>
              <label class="check">
                <input v-model="options.tiktok.commercial" type="checkbox" role="switch" :disabled="locked" />
                {{ $t("Disclose post content") }}
              </label>
              <p class="hint">{{ $t("Turn on to disclose that this content promotes goods or services in exchange for something of value.") }}</p>
              <div v-if="options.tiktok.commercial" class="stack sub">
                <label class="check">
                  <input v-model="options.tiktok.brand_organic" type="checkbox" :disabled="locked" />
                  <span>{{ $t("Your brand") }}<br /><span class="hint">{{ $t("You are promoting yourself or your own business.") }}</span></span>
                </label>
                <label class="check">
                  <input v-model="options.tiktok.brand_content" type="checkbox" :disabled="locked" />
                  <span>{{ $t("Branded content") }}<br /><span class="hint">{{ $t("You are promoting another brand or a third party.") }}</span></span>
                </label>
                <p v-if="tiktokLabel" class="note">{{ tiktokLabel }}</p>
              </div>
            </template>
          </div>
        </section>
      </div>

      <!-- sidebar -->
      <aside class="side">
        <section class="card block stack">
          <h2>{{ $t("Checks") }}</h2>
          <p v-if="!chosen.length" class="muted">{{ $t("Pick at least one account.") }}</p>
          <ul class="checks">
            <li v-for="c in issues" :key="c.account.id" :class="{ bad: c.problem }">
              <span class="mark">{{ c.problem ? "!" : "✓" }}</span>
              <div>
                <PlatformLabel :platform="c.account.platform" :name="c.account.display_name" />
                <p v-if="c.problem" class="why">{{ c.problem }}</p>
              </div>
            </li>
          </ul>
        </section>

        <section class="card block stack">
          <label class="field">
            <span>{{ $t("Schedule for") }}</span>
            <span class="when-row">
              <input v-model="when" class="input" type="datetime-local" :min="minWhen" :disabled="locked" />
              <button type="button" class="btn sm" :disabled="!chosen.length || locked || bestBusy" :title="$t('Pick a time from when your posts did best')" @click="pickBestTime">{{ $t("Best time") }}</button>
            </span>
            <span v-if="bestNote" class="hint best-note">{{ bestNote }}</span>
            <span class="hint">{{ hasBusinessTimeZone ? $t("Business time ({tz})", { tz: timeZone }) : $t("Your local time ({tz})", { tz: timeZone }) }}</span>
          </label>
          <div class="repeat">
            <label class="field">
              <span>{{ $t("Repeat") }}</span>
              <select v-model="repeatWeeks" class="input" :disabled="locked">
                <option :value="null">{{ $t("Don't repeat") }}</option>
                <option v-for="n in REPEAT_CHOICES" :key="n" :value="n">{{ $tn(n, "Every week", "Every {n} weeks") }}</option>
              </select>
            </label>
            <label v-if="repeatWeeks" class="field">
              <span>{{ $t("Until (optional)") }}</span>
              <input v-model="repeatUntil" class="input" type="date" :disabled="locked" />
            </label>
          </div>
          <div v-if="tracked.length" class="tracking">
            <p class="hint">{{ $tn(tracked.length, "1 link to your site gets tracking tags (utm_source = the platform, utm_medium = social).", "{n} links to your site get tracking tags (utm_source = the platform, utm_medium = social).") }}</p>
            <label class="field">
              <span>{{ $t("Campaign (utm_campaign)") }}</span>
              <input v-model="utmCampaign" class="input" maxlength="80" dir="auto" :placeholder="serverConfig?.utm_campaign || 'social'" :disabled="locked" />
            </label>
          </div>
          <p v-if="repeatWeeks" class="hint">{{ $t("After it goes out, a copy is scheduled for the same day and time. Some platforms limit identical posts, so vary the caption now and then.") }}</p>
          <p v-if="formError" class="error-text">{{ formError }}</p>
          <p v-if="directPost" class="consent">
            <template v-if="options.tiktok.commercial && options.tiktok.brand_content">
              {{ $t("By posting, you agree to TikTok's") }}
              <a href="https://www.tiktok.com/legal/bc-policy" target="_blank" rel="noopener">{{ $t("Branded Content Policy") }}</a>
              {{ $t("and Music Usage Confirmation.") }}
            </template>
            <template v-else>{{ $t("By posting, you agree to TikTok's Music Usage Confirmation.") }}</template>
          </p>
          <p v-if="needsApproval" class="hint approval-hint">{{ $t("An approver checks posts before they go out. Scheduling sends this one for approval.") }}</p>
          <button class="btn primary" :disabled="!canSend || !when" @click="save('schedule')">
            {{ busy ? $t("Saving…") : needsApproval ? $t("Submit for approval") : $t("Schedule") }}
          </button>
          <button class="btn" :disabled="!canSend" :title="$t('Next free posting time from Settings')" @click="addToQueue">{{ $t("Add to queue") }}</button>
          <div class="row">
            <button v-if="!needsApproval" class="btn grow" :disabled="!canSend" @click="save('now')">{{ $t("Publish now") }}</button>
            <button class="btn grow" :disabled="!canDraft" @click="save('draft')">{{ $t("Save draft") }}</button>
          </div>
          <form v-if="savingTemplate" class="row" @submit.prevent="saveTemplate">
            <input v-model="templateName" class="input grow" maxlength="80" dir="auto" :placeholder="$t('Template name')" :aria-label="$t('Template name')" />
            <button class="btn sm primary" type="submit" :disabled="!templateName.trim()">{{ $t("Save") }}</button>
            <button class="btn ghost sm" type="button" @click="savingTemplate = false">{{ $t("Cancel") }}</button>
          </form>
          <button v-else class="btn ghost sm" :disabled="!canDraft" @click="savingTemplate = true">{{ $t("Save as template") }}</button>
          <p v-if="uploading" class="hint">{{ $t("Waiting for uploads to finish…") }}</p>
          <p v-if="usage && usage.posts_per_month.limit !== null" class="hint">
            {{ $t("{used} of {limit} posts used this month (each account counts once).", { used: usage.posts_per_month.used, limit: usage.posts_per_month.limit }) }}
          </p>
          <p v-if="usage && usage.ai_captions_per_month.limit !== null" class="hint">
            {{ $t("AI captions: {used} of {limit} this month.", { used: usage.ai_captions_per_month.used, limit: usage.ai_captions_per_month.limit }) }}
          </p>
        </section>
        <PostPreview
          :accounts="chosen" :format="format" :caption="caption" :captions="captions"
          :media="items.filter((i) => !i.error).map((i) => ({ kind: i.kind, preview: i.preview }))"
        />
      </aside>
    </div>
    <div v-if="libraryOpen" class="modal-scrim" @click.self="libraryOpen = false">
      <div v-dialog="() => (libraryOpen = false)" class="modal card" role="dialog" :aria-label="$t('Pick from media library')">
        <div class="modal-head">
          <h2>{{ $t("Media library") }}</h2>
          <button class="btn ghost sm" :aria-label="$t('Close')" @click="libraryOpen = false">✕</button>
        </div>
        <MediaLibrary
          mode="pick"
          :exclude="items.filter((i) => i.asset).map((i) => i.asset!.id)"
          @pick="addFromLibrary"
        />
      </div>
    </div>
    <CropDialog v-if="cropping" :src="cropping.preview" :name="cropping.name || cropping.asset?.original_name || 'image'"
      @close="cropping = null" @done="onCropped" />
  </main>
</template>

<style scoped>
.layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 20px; align-items: start; }
@media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
.side { display: flex; flex-direction: column; gap: 16px; }
.block { padding: 18px; }
.block-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.banner { background: var(--warn-soft); color: var(--warn); border-radius: var(--radius-sm); padding: 10px 14px; margin-bottom: 16px; font-weight: 550; }

.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip {
  display: inline-flex; align-items: center; gap: 8px; padding: 7px 12px 7px 10px;
  border: 1px solid var(--line-2); border-radius: 999px; background: #fff;
  font: inherit; cursor: pointer; max-width: 260px;
}
.chip:hover:not(:disabled) { border-color: var(--primary); }
.chip.on { border-color: var(--primary); background: var(--primary-soft); box-shadow: inset 0 0 0 1px var(--primary); }
.chip:disabled { opacity: .55; cursor: not-allowed; }
.chip-note { font-size: 11px; color: var(--bad); font-weight: 600; }

.tabs { display: inline-flex; gap: 2px; padding: 3px; background: #f1f2f4; border-radius: 8px; align-self: flex-start; flex-wrap: wrap; }
.tabs button { border: 0; background: transparent; padding: 6px 14px; border-radius: 6px; font: inherit; font-weight: 550; color: var(--ink-2); cursor: pointer; }
.tabs button.on { background: #fff; color: var(--ink); box-shadow: var(--shadow); }
.tabs button:disabled { cursor: not-allowed; }
.over { color: var(--bad); font-weight: 600; }

.drop { border: 1.5px dashed var(--line-2); border-radius: var(--radius); padding: 14px; display: flex; flex-direction: column; gap: 12px; }
.drop.over { border-color: var(--primary); background: var(--primary-soft); }
.pick { display: flex; align-items: center; gap: 10px; cursor: pointer; }
.thumbs { display: flex; flex-wrap: wrap; gap: 10px; }
.thumb { position: relative; width: 120px; height: 120px; margin: 0; border-radius: 8px; overflow: hidden; background: #e5e7eb; }
.thumb.bad { outline: 2px solid var(--bad); }
.thumb img, .thumb video { width: 100%; height: 100%; object-fit: cover; display: block; }
.dur { position: absolute; inset-inline-start: 6px; bottom: 6px; background: rgb(0 0 0 / 65%); color: #fff; font-size: 11px; padding: 1px 5px; border-radius: 4px; }
.state { position: absolute; inset: 0; display: grid; place-items: center; background: rgb(255 255 255 / 70%); font-size: 12px; font-weight: 600; }
.state.err { color: var(--bad); }
.thumb-actions { position: absolute; top: 4px; inset-inline-end: 4px; display: none; gap: 2px; }
.thumb:hover .thumb-actions, .thumb:focus-within .thumb-actions { display: flex; }
.thumb-actions button { width: 24px; height: 24px; border: 0; border-radius: 4px; background: rgb(17 24 39 / 75%); color: #fff; cursor: pointer; font-size: 13px; }
[dir="rtl"] .flip { display: inline-block; transform: scaleX(-1); }
.thumb-actions button:disabled { opacity: .35; }

.ai-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: -4px; }
.lang { width: auto; min-height: 30px; padding: 4px 8px; font-size: 13px; }
.per-account { display: flex; flex-direction: column; gap: 12px; padding: 12px; background: #fafbfc; border: 1px solid var(--line); border-radius: var(--radius); }
.pa { display: flex; flex-direction: column; gap: 6px; }
textarea.input.small { min-height: 90px; font-size: 13px; }
.modal-scrim { position: fixed; inset: 0; background: rgb(17 24 39 / 35%); z-index: 60; display: grid; place-items: center; padding: 20px; }
.modal { width: min(920px, 100%); max-height: 86vh; overflow-y: auto; padding: 18px; }
.modal-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.opt { border-top: 1px solid var(--line); padding-top: 14px; display: flex; flex-direction: column; gap: 10px; }
.opt:first-of-type { border-top: 0; padding-top: 0; }
.two { display: grid; grid-template-columns: 1fr 160px; gap: 10px; }
.narrow { max-width: 260px; }

.checks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.checks li { display: flex; gap: 10px; align-items: flex-start; }
.checks .mark { flex: none; width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 700; background: var(--good-soft); color: var(--good); margin-top: 6px; }
.checks li.bad .mark { background: var(--bad-soft); color: var(--bad); }
.why { font-size: 12px; color: var(--bad); margin-top: 2px; }
.grow { flex: 1; }
.tiktok .creators { list-style: none; margin: 0 0 8px; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.tiktok .creators li { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.tiktok .creators img { width: 28px; height: 28px; border-radius: 50%; object-fit: cover; }
.tiktok .toggles { border: 0; padding: 0; margin: 8px 0; display: flex; gap: 16px; flex-wrap: wrap; }
.tiktok .toggles legend { font-size: 13px; color: var(--muted); padding: 0; margin-bottom: 4px; }
.tiktok .check.off { opacity: 0.5; }
.tiktok .sub { padding-inline-start: 24px; }
.tiktok .note { font-size: 13px; color: var(--warn); }
.consent { font-size: 12px; color: var(--muted); }
.ai-label { margin-top: 4px; }
.ai-label .hint { display: block; }
.saved-wrap { position: relative; }
.saved { position: absolute; z-index: 20; inset-inline-start: 0; top: calc(100% + 4px); width: min(360px, 80vw); max-height: 360px; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 4px; box-shadow: var(--shadow-lg); }
.saved h4 { font-size: 12px; color: var(--muted); margin: 6px 0 2px; font-weight: 600; }
.saved .snip { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; text-align: start; background: none; border: 0; padding: 6px 8px; border-radius: 6px; cursor: pointer; font: inherit; color: var(--ink); }
.saved .snip:hover, .saved .snip:focus-visible { background: var(--primary-soft); }
.saved .snip span { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.saved .foot { border-top: 1px solid var(--line); padding-top: 8px; margin-top: 4px; }
.alt-in { position: absolute; inset-inline: 4px; bottom: 4px; width: calc(100% - 8px); font-size: 11px; padding: 3px 6px; border: 1px solid var(--line-2); border-radius: 4px; background: rgb(255 255 255 / 92%); color: var(--ink); }
.cover { display: flex; gap: 12px; align-items: center; margin-top: 8px; }
.cover video { width: 72px; height: 128px; object-fit: cover; border-radius: 6px; background: #111; flex: none; }
.cover .field { flex: 1; }
.approval-hint { background: var(--warn-soft); color: var(--ink); padding: 8px 10px; border-radius: 6px; margin: 0; }
.repeat { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.tpl-pick { width: auto; min-width: 220px; }
.grow { flex: 1; }
.tracking { display: flex; flex-direction: column; gap: 6px; }
.tag-ideas { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.tag-idea { border: 1px dashed var(--primary); background: #fff; color: var(--primary); border-radius: 999px; padding: 2px 10px; font: inherit; font-size: 12.5px; cursor: pointer; }
.tag-idea:hover { background: var(--primary-soft); }
.when-row { display: flex; gap: 6px; align-items: center; }
.when-row .input { flex: 1; min-width: 0; }
.best-note { color: var(--primary); }
</style>
