// Thin client for the Orqelo Social API.
// Orqelo supplies the JWT. When embedded, call configure({ getToken }) once;
// in standalone dev the token comes from VITE_DEV_TOKEN or the dev login screen.

import type { SeasonSet } from "./lib/seasons";

export type Platform = "instagram" | "facebook" | "linkedin" | "youtube" | "tiktok" | "x";
export type Provider = "meta" | "linkedin" | "youtube" | "tiktok" | "x";
export type PostFormat = "feed" | "carousel" | "reel" | "story";
export type TargetStatus =
  | "draft" | "scheduled" | "queued" | "publishing" | "processing"
  | "published" | "in_inbox" | "failed" | "cancelled";

export interface SocialAccount {
  id: number;
  platform: Platform;
  external_id: string;
  display_name: string;
  status: "active" | "needs_reauth" | "disabled";
  token_expires_at: string | null;
  scopes: string[];
  extra: Record<string, unknown>;
  created_at: string;
}

export interface MediaAsset {
  id: number;
  kind: "image" | "video";
  public_url: string;
  mime_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  created_at: string;
  /** Number of posts using the file (in list responses). */
  used_in?: number;
  original_name?: string;
  /** Labels for finding files again; lower-case. */
  tags: string[];
  /** Videos: a small JPEG frame; "" until one is made. */
  thumbnail_url: string;
}

export interface PostTarget {
  id: number;
  account: number;
  platform: Platform;
  account_name: string;
  status: TargetStatus;
  publish_at: string | null;
  caption_override: string;
  options: Record<string, unknown>;
  attempts: number;
  external_post_id: string;
  external_url: string;
  last_error: string;
  published_at: string | null;
  /** Latest snapshot (7-day if available, else 1-day), or null. */
  metrics: (Metrics & { kind: "d1" | "d7"; captured_at: string }) | null;
}

export interface Metrics {
  views?: number;
  reach?: number;
  likes?: number;
  comments?: number;
  shares?: number;
  saved?: number;
}

export interface AnalyticsRow {
  target_id: number;
  post_id: number;
  platform: Platform;
  account_name: string;
  format: PostFormat;
  caption_preview: string;
  published_at: string;
  external_url: string;
  snapshot: "d1" | "d7" | null;
  metrics: Metrics;
  engagement: number;
  /** false when this platform's numbers aren't collected (not supported or not enabled) */
  collected: boolean;
}

export interface Analytics {
  from: string;
  to: string;
  /** Metric keys are absent when no post on that platform reported them. */
  totals: Partial<Record<Platform, Metrics & { posts: number; measured: number; collected: boolean }>>;
  posts: AnalyticsRow[];
  /** Best weekday/hour slots from this tenant's own measured posts; empty when too few. */
  best_times: BestTime[];
  /** How many measured posts the best times are based on. */
  best_times_basis: number;
  /** Time zone best_times hours are in. */
  timezone: string;
  /** This period vs the same length just before, on first-day (1-day) numbers per post. */
  comparison: {
    previous_from: string;
    previous_to: string;
    current: Partial<Record<Platform, PeriodSummary>>;
    previous: Partial<Record<Platform, PeriodSummary>>;
  };
  /** Up to 3 best measured posts per platform. */
  top_by_platform: Partial<Record<Platform, AnalyticsRow[]>>;
}

export interface PeriodSummary {
  posts: number;
  /** Posts with first-day numbers. */
  measured: number;
  /** Average first-day value per measured post (only metrics the platform reported). */
  avg?: Partial<Record<"views" | "reach" | "likes" | "comments" | "shares" | "saved" | "engagement", number>>;
}

export interface BestTime {
  /** 0 = Monday */
  weekday: number;
  hour: number;
  posts: number;
  avg_engagement: number;
}

export interface Post {
  id: number;
  format: PostFormat;
  caption: string;
  scheduled_at: string | null;
  media: MediaAsset[];
  targets: PostTarget[];
  /** Alt text per image, keyed by media id (only ones that have it). */
  media_alt: Record<string, string>;
  created_by: string;
  /** Author's display name from Orqelo at the time; may be "". */
  created_by_name: string;
  created_at: string;
  updated_at: string;
  /** "" = no approval needed; pending posts don't go out until approved. */
  approval: Approval;
  approval_by_name: string;
  approval_at: string | null;
  /** Why it was sent back (or the approver's note). */
  approval_note: string;
  /** Repeat every N weeks after it goes out; null = once. */
  repeat_weeks: number | null;
  /** Last day (YYYY-MM-DD, business time zone) a copy may be scheduled. */
  repeat_until: string | null;
  /** The post this one is a repeat of. */
  repeated_from: number | null;
  /** utm_campaign for this post's tracked links; "" = workspace default. */
  utm_campaign: string;
}

export type Approval = "" | "pending" | "approved" | "rejected";

/** A starting point for new posts. Accounts/files that no longer exist are skipped when used. */
export interface PostTemplate {
  id: number;
  name: string;
  format: PostFormat;
  caption: string;
  account_ids: number[];
  media_ids: number[];
  media_alt: Record<string, string>;
  target_options: Record<string, Record<string, unknown>>;
  target_captions: Record<string, string>;
  repeat_weeks: number | null;
  /** The template's files that still exist, in order. */
  media: MediaAsset[];
}

export type PostTemplateInput = Omit<PostTemplate, "id" | "media">;

export interface InboxComment {
  id: number;
  post_id: number;
  platform: Platform;
  account_name: string;
  post_url: string;
  caption_preview: string;
  author_name: string;
  text: string;
  commented_at: string | null;
  state: "open" | "replied" | "done";
  handled_by_name: string;
  handled_at: string | null;
  /** Replies sent from here. */
  replies: { text: string; at: string | null; by: string }[];
}

export interface MonthlyReport {
  id: number;
  /** First day of the month covered (YYYY-MM-DD). */
  month: string;
  language: "en" | "ar";
  size_bytes: number;
  /** "" = made automatically. */
  created_by: string;
  created_at: string;
}

export type AuditAction =
  | "account_connected" | "account_disconnected" | "post_deleted" | "media_deleted"
  | "settings_changed" | "report_created" | "export_started"
  | "member_invited" | "member_joined" | "member_role_changed" | "member_removed" | "owner_changed"
  | "plan_requested" | "plan_changed";

/** One line of the workspace activity log: a post event or a workspace event. */
export interface AuditEntry {
  at: string;
  kind: "post" | "workspace";
  action: ActivityAction | AuditAction;
  /** Orqelo user ID; "" = the system. */
  actor: string;
  actor_name: string;
  post_id: number | null;
  caption_preview: string;
  account_name: string;
  platform: Platform | "";
  detail: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
}

export interface AuditFilters { actor?: string; action?: string; from?: string; to?: string }

export interface BioLink { id?: string; title: string; url: string }

export interface BioPage {
  enabled: boolean;
  slug: string;
  title: string;
  bio: string;
  language: "en" | "ar";
  avatar_url: string;
  links: BioLink[];
  show_recent_posts: boolean;
  /** Where the page is, once it has an address. */
  public_url: string;
  /** Clicks per link id (or "post:<id>"), last 30 days. */
  clicks: Record<string, number>;
}

export type ErrorKind = "account" | "content" | "gave_up" | "uncertain" | "internal";

export interface Problem {
  target_id: number;
  post_id: number;
  caption_preview: string;
  format: PostFormat;
  platform: Platform;
  account_id: number;
  account_name: string;
  account_status: string;
  kind: ErrorKind;
  /** The message as the platform (or we) gave it; usually English. */
  error: string;
  failed_at: string;
  scheduled_at: string | null;
}

export interface Problems {
  items: Problem[];
  counts: Partial<Record<ErrorKind, number>>;
  truncated: boolean;
}

export type NoteColor = "gray" | "blue" | "green" | "amber" | "red" | "purple";

/** A label on calendar days ("Ramadan", "Summer sale"). Dates are YYYY-MM-DD, inclusive. */
export interface CalendarNote {
  id: number;
  title: string;
  start_date: string;
  end_date: string;
  color: NoteColor;
}

export type ActivityAction =
  | "created" | "edited" | "publish_now" | "retried" | "cancelled" | "published" | "in_inbox" | "failed"
  | "submitted" | "approved" | "rejected" | "repeated" | "repeat_stopped";

export interface PostActivity {
  id: number;
  at: string;
  /** Orqelo user ID; "" = the system (publisher). */
  actor: string;
  /** Display name from Orqelo's token at the time; may be "". */
  actor_name: string;
  action: ActivityAction;
  account_name: string;
  platform: Platform | "";
  detail: {
    scheduled_at?: string | null;
    source?: "csv";
    changes?: ("caption" | "format" | "media" | "alt_text" | "account_captions" | "options" | "repeat")[];
    added?: string[];
    removed?: string[];
    schedule?: "scheduled" | "rescheduled" | "draft";
    count?: number;
    accounts?: string[];
    url?: string;
    error?: string;
    note?: string;
    late?: boolean;
    post_id?: number;
    reason?: "user" | "until" | "limit" | "accounts" | "invalid" | "deleted";
    message?: string;
    skipped?: string[];
  };
}

export interface Attention {
  /** Posts with an account that failed in the last 7 days. */
  failed_posts: number;
  reconnect: { id: number; platform: Platform; display_name: string }[];
  /** Posts waiting for approval (0 for people who can't approve). */
  approvals: number;
  /** This user's posts sent back in the last 7 days. */
  rejected: number;
  /** Unanswered comments in the inbox (0 when it's off). */
  comments_open: number;
  /** Plan limits at 80% or more (not counted in total). */
  limits: LimitWarning[];
  total: number;
}

/** What a bulk edit changes; leave out what stays. */
export interface BulkEdit {
  shift_minutes?: number;
  add_text?: string;
  add_account_ids?: number[];
  remove_account_ids?: number[];
}

export type Role = "owner" | "admin" | "editor" | "viewer";

export interface Me {
  id: number;
  name: string;
  email: string | null;
  email_verified: boolean;
  phone: string | null;
  has_password: boolean;
  google: boolean;
  locale: string;
  /** Runs the product: can open the staff pages (/staff). */
  is_staff: boolean;
  /** Which emails this person gets. */
  email_prefs: { problems: boolean; approvals: boolean; plan: boolean };
  /** The workspace this session is in. */
  workspace: string | null;
  workspaces: { id: string; name: string; role: Role }[];
}

export interface Session { access: string; me: Me }

export interface TeamMember { user_id: number; name: string; email: string | null; phone: string | null; role: Role; joined_at: string; you: boolean }
export interface TeamInvite { id: number; email: string; role: Role; invited_by: string; created_at: string; expires_at: string }
export interface InviteInfo { workspace: string; invited_by: string; email: string; role: Role; has_account: boolean }

export interface BillingPlan {
  code: string; name: string; name_ar: string; price_monthly: string; currency: string;
  limits: Partial<Record<"accounts" | "posts_per_month" | "ai_captions_per_month" | "seats", number>>;
  /** The free plan: no price, no end date, can't be requested. */
  free: boolean;
}
export interface Billing {
  status: "trial" | "free" | "active" | "past_due" | "expired" | "canceled" | "";
  plan: BillingPlan | null;
  trial_ends_at: string | null;
  paid_until: string | null;
  usage: Record<string, { used: number; limit: number | null }>;
  plans: BillingPlan[];
  /** How to reach sales (a link or an address), "" when not set. */
  contact: string;
  pending_request: string | null;
}

// ---- staff pages (/staff): people who run Social Studio
export type PlanStatus = "" | "trial" | "free" | "active" | "past_due" | "expired" | "canceled";
export type PlanLimits = Partial<Record<"accounts" | "posts_per_month" | "ai_captions_per_month" | "seats", number>>;
export interface StaffWorkspace {
  id: string; name: string; source: "orqelo" | "studio"; active: boolean; status: PlanStatus;
  /** Trial or plan ended: the workspace is read-only. */
  blocked: boolean;
  plan: string | null; plan_name: string | null; trial_ends_at: string | null; paid_until: string | null;
  created_at: string; owner: string | null; members: number; accounts: number;
}
export interface StaffRequest {
  id: number; workspace: string; workspace_name: string; plan: string; plan_name: string;
  price_monthly: string; currency: string; by: string; contact: string; note: string;
  created_at: string; handled_at: string | null;
}
export interface StaffMember { user: number; name: string; contact: string; role: Role; active: boolean }
export interface StaffWorkspaceDetail {
  workspace: StaffWorkspace; limits: PlanLimits;
  usage: Record<string, { used: number; limit: number | null }>;
  members: StaffMember[]; requests: StaffRequest[]; accounts_by_platform: Record<string, number>;
  published_30d: number; failed_30d: number;
}
export interface StaffUser {
  id: number; name: string; email: string | null; email_verified: boolean; phone: string | null; google: boolean;
  active: boolean; is_staff: boolean; created_at: string; last_login_at: string | null;
  workspaces: { id: string; name: string; role: Role }[];
}
export interface StaffPlan {
  id: number; code: string; name: string; name_ar: string; price_monthly: string; currency: string;
  limits: PlanLimits; is_public: boolean; sort: number; workspaces: number;
}
export interface StaffOverview {
  workspaces: Record<"trial" | "free" | "active" | "past_due" | "expired" | "canceled" | "total" | "orqelo" | "suspended", number>;
  signups: Record<"7d" | "30d", number>;
  users: number;
  /** Prices of the active plans, by currency (what's due each month, not what was collected). */
  monthly_revenue: Record<string, string | number>;
  open_requests: number;
  trials_ending: StaffWorkspace[];
  renewals_due: StaffWorkspace[];
  published_30d: number; failed_30d: number;
}
export interface Paged<T> { results: T[]; count: number; next: number | null }

export interface AuthOptions {
  app_name: string; signup: boolean; google: boolean; phone: boolean; orqelo: boolean; trial_days: number;
  legal_name: string; legal_country: string; contact_email: string; plans: BillingPlan[];
}

export interface WorkspaceExport {
  id: number;
  status: "pending" | "running" | "ready" | "failed" | "expired";
  include_media: boolean;
  size_bytes: number;
  error: string;
  created_at: string;
  finished_at: string | null;
  expires_at: string | null;
}

export interface BestTimeSuggestion {
  scheduled_at: string | null;
  /** best_time: from your measured posts; queue: next posting time (not enough data); none. */
  source: "best_time" | "queue" | "none";
  slot: { weekday: number; hour: number; posts: number; avg_engagement: number } | null;
}

export interface LimitWarning {
  key: "accounts" | "posts_per_month" | "ai_captions_per_month";
  used: number;
  limit: number;
  level: "near" | "full";
  /** "YYYY-MM" (UTC) for monthly limits, "" for accounts. */
  period: string;
}

export interface Snippet {
  id: number;
  kind: "caption" | "hashtags";
  name: string;
  text: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface TikTokCreatorInfo {
  creator_nickname: string;
  creator_username: string;
  creator_avatar_url: string;
  privacy_level_options: string[];
  comment_disabled: boolean;
  duet_disabled: boolean;
  stitch_disabled: boolean;
  max_video_post_duration_sec: number;
}

export interface ServerConfig {
  tiktok_direct_post: boolean;
  tiktok_photos: boolean;
  /** X's weighted character limit (280 unless the server allows more). */
  x_max_chars: number;
  /** false: X posts may not contain links. */
  x_allow_links: boolean;
  /** Holiday sets shown on the calendar. */
  calendar_seasons: SeasonSet[];
  linkedin_organizations: boolean;
  analytics_meta: boolean;
  /** Instagram first comment is available (needs a Meta permission). */
  instagram_first_comment: boolean;
  /** Comments inbox (Facebook, Instagram, YouTube) is turned on. */
  comments_inbox: boolean;
  /** Files go straight from the browser to the bucket. */
  direct_uploads: boolean;
  ai_captions: boolean;
  /** The business time zone from Orqelo, or "" if none was sent. */
  timezone: string;
  /** Posts by people who can't approve wait for an approver. */
  require_approval: boolean;
  /** Orqelo sends permissions, so approval can be turned on. */
  approvals_supported: boolean;
  can_approve: boolean;
  /** Links to these sites get UTM tags when published; empty = off. */
  utm_domains: string[];
  /** Default utm_campaign ("social" when blank). */
  utm_campaign: string;
  /** A PDF report on the 1st of each month in this language; "" = off. */
  monthly_report_language: "" | "en" | "ar";
}

export interface PostInput {
  format: PostFormat;
  caption: string;
  scheduled_at: string | null;
  account_ids: number[];
  media_ids: number[];
  target_options: Record<string, Record<string, unknown>>;
  /** Per-account caption overrides; "" or missing = main caption. */
  target_captions: Record<string, string>;
  /** Alt text per image, keyed by media id. */
  media_alt: Record<string, string>;
  repeat_weeks?: number | null;
  repeat_until?: string | null;
  utm_campaign?: string;
}

export type CaptionLanguage = "auto" | "en" | "ar" | "ar+en";
export type CaptionVariants = Partial<Record<Platform, { caption: string; title?: string }>>;

export interface UsageItem {
  used: number;
  limit: number | null;
}
export interface Usage {
  accounts: UsageItem;
  posts_per_month: UsageItem;
  ai_captions_per_month: UsageItem;
}

export interface QueueSlot {
  weekday: number; // 0 = Monday … 6 = Sunday
  time: string; // "HH:MM" or "HH:MM:SS"
  timezone: string;
}

export interface ImportRow {
  row: number;
  ok: boolean;
  caption: string;
  scheduled_at?: string;
  accounts?: number;
  post_id?: number | null;
  error?: string;
}

export interface ImportResult {
  committed: boolean;
  valid: number;
  invalid: number;
  rows: ImportRow[];
}

export interface Page<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

/** Error from the API. `fields` holds DRF validation errors when present. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public fields: Record<string, unknown> = {},
  ) {
    super(ApiError.summarize(status, fields));
  }

  static summarize(status: number, fields: Record<string, unknown>): string {
    if (typeof fields.detail === "string") return fields.detail;
    const parts: string[] = [];
    for (const [key, value] of Object.entries(fields)) {
      if (key === "targets") continue; // shown per account by the composer
      const text = Array.isArray(value) ? value.join(" ") : typeof value === "string" ? value : "";
      if (text) parts.push(key === "non_field_errors" ? text : `${key}: ${text}`);
    }
    return parts.join(" · ") || `Request failed (${status})`;
  }

  /** Per-account errors returned as {"targets": {"<account id>": "message"}}. */
  get targetErrors(): Record<string, string> {
    const t = this.fields.targets;
    return t && typeof t === "object" ? (t as Record<string, string>) : {};
  }
}

const TOKEN_KEY = "orqelo_social_token";

let config = {
  baseUrl: import.meta.env.VITE_API_BASE ?? "",
  getToken: (): string | null => studioAccess ?? readStoredToken() ?? import.meta.env.VITE_DEV_TOKEN ?? null,
  /** Called once on a 401 to renew the session; resolves true when it did. */
  onUnauthorized: async (): Promise<boolean> => false,
};

/** Social Studio's own sign-in: the short-lived access token, in memory only. */
let studioAccess: string | null = null;
let studioUserId: string | null = null;
export function setStudioSession(access: string | null, userId: string | null = null) {
  studioAccess = access;
  studioUserId = userId;
}

export function configure(opts: Partial<typeof config>) {
  config = { ...config, ...opts };
}

function readStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function storeDevToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: token lasts for this page only */
    if (token) configure({ getToken: () => token });
  }
}

/** The signed-in user ID (display only, not verified). */
export function currentUserId(): string | null {
  if (studioAccess) return studioUserId;
  const token = config.getToken();
  try {
    const part = token?.split(".")[1];
    if (!part) return null;
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    const sub = JSON.parse(json).sub;
    return sub == null ? null : String(sub);
  } catch {
    return null;
  }
}

export function hasToken(): boolean {
  return !!config.getToken();
}

/** Query string from defined, non-empty values. */
function query(p: Record<string, string | number | undefined>): string {
  return new URLSearchParams(
    Object.entries(p).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)]),
  ).toString();
}

async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
  // Marks our own requests: the server requires it where a cookie signs in.
  const headers: Record<string, string> = { "X-Requested-With": "fetch" };
  const token = config.getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(`${config.baseUrl}${path}`, { method, headers, body: payload });
  if (res.status === 401 && !retried && !path.startsWith("/api/v1/auth/") && await config.onUnauthorized())
    return request<T>(method, path, body, true);
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}

/** GET a file (e.g. a CSV export) with auth, as a Blob plus the server's filename. */
async function download(path: string, retried = false): Promise<{ blob: Blob; filename: string }> {
  const headers: Record<string, string> = {};
  const token = config.getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${config.baseUrl}${path}`, { headers });
  if (res.status === 401 && !retried && await config.onUnauthorized()) return download(path, true);
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => ({})));
  const m = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  return { blob: await res.blob(), filename: m?.[1] ?? "export.csv" };
}

/** PUT a file to a presigned URL (no auth header: the URL carries the signature). */
function putWithProgress(url: string, file: File, headers: Record<string, string>,
  onProgress?: (fraction: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(e.loaded / e.total); };
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve()
      : reject(new Error(`Upload to storage failed (${xhr.status}).`)));
    xhr.onerror = () => reject(new Error("Upload to storage failed (network or CORS)."));
    xhr.send(file);
  });
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const api = {
  auth: {
    options: () => request<AuthOptions>("GET", "/api/v1/auth/options/"),
    signup: (input: { email: string; password: string; name?: string; workspace?: string; timezone?: string; locale?: string }) =>
      request<Session>("POST", "/api/v1/auth/signup/", input),
    login: (email: string, password: string) => request<Session>("POST", "/api/v1/auth/login/", { email, password }),
    refresh: () => request<Session>("POST", "/api/v1/auth/refresh/"),
    logout: () => request<{ ok: boolean }>("POST", "/api/v1/auth/logout/"),
    me: () => request<Me>("GET", "/api/v1/auth/me/"),
    updateMe: (input: { name?: string; locale?: string; email_prefs?: Partial<Me["email_prefs"]> }) => request<Me>("PATCH", "/api/v1/auth/me/", input),
    verifyEmail: (token: string) => request<{ ok: boolean }>("POST", "/api/v1/auth/verify-email/", { token }),
    resendVerify: () => request<{ ok: boolean }>("POST", "/api/v1/auth/verify-email/resend/"),
    forgot: (email: string) => request<{ ok: boolean }>("POST", "/api/v1/auth/password/forgot/", { email }),
    reset: (token: string, password: string) => request<Session>("POST", "/api/v1/auth/password/reset/", { token, password }),
    changePassword: (password: string, current?: string) =>
      request<Session>("POST", "/api/v1/auth/password/change/", { password, current }),
    magicLink: (email: string) => request<{ ok: boolean }>("POST", "/api/v1/auth/magic-link/", { email }),
    magicVerify: (token: string) => request<Session>("POST", "/api/v1/auth/magic-link/verify/", { token }),
    phoneStart: (phone: string, locale: string) => request<{ ok: boolean }>("POST", "/api/v1/auth/phone/start/", { phone, locale }),
    phoneVerify: (input: { phone: string; code: string; name?: string; timezone?: string; locale?: string }) =>
      request<Session>("POST", "/api/v1/auth/phone/verify/", input),
    googleStart: (next: string) => request<{ authorize_url: string }>("GET", `/api/v1/auth/google/start/${qs({ next })}`),
    handoff: (code: string) => request<Session>("POST", "/api/v1/auth/handoff/", { code }),
    switchTo: (workspace: string) => request<Session>("POST", "/api/v1/auth/switch/", { workspace }),
    newWorkspace: (name: string, timezone: string) => request<Session>("POST", "/api/v1/auth/workspaces/", { name, timezone }),
    invite: (token: string) => request<InviteInfo>("GET", `/api/v1/auth/invite/${qs({ token })}`),
    acceptInvite: (token: string) => request<Session>("POST", "/api/v1/auth/invite/accept/", { token }),
    signupInvited: (input: { email: string; password: string; name: string; invite: string; locale?: string }) =>
      request<Session>("POST", "/api/v1/auth/signup/", input),
  },
  billing: {
    get: () => request<Billing>("GET", "/api/v1/billing/"),
    request: (plan: string, note: string) => request<{ ok: boolean }>("POST", "/api/v1/billing/request/", { plan, note }),
  },
  staff: {
    overview: () => request<StaffOverview>("GET", "/api/v1/staff/overview/"),
    workspaces: (p: { q?: string; status?: string; source?: string; offset?: number } = {}) =>
      request<Paged<StaffWorkspace>>("GET", `/api/v1/staff/workspaces/?${query(p)}`),
    workspace: (id: string) => request<StaffWorkspaceDetail>("GET", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/`),
    setPlan: (id: string, plan: string, opts: { months?: number; until?: string }) =>
      request<{ workspace: StaffWorkspace }>("POST", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/plan/`, { plan, ...opts }),
    extendTrial: (id: string, days: number) =>
      request<{ workspace: StaffWorkspace }>("POST", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/extend-trial/`, { days }),
    cancel: (id: string) => request<{ workspace: StaffWorkspace }>("POST", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/cancel/`),
    suspend: (id: string) => request<{ workspace: StaffWorkspace }>("POST", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/suspend/`),
    resume: (id: string) =>
      request<{ workspace: StaffWorkspace; missed: number }>("POST", `/api/v1/staff/workspaces/${encodeURIComponent(id)}/resume/`),
    requests: (all = false) => request<{ results: StaffRequest[] }>("GET", `/api/v1/staff/requests/${all ? "?all=true" : ""}`),
    dismiss: (id: number) => request<{ request: StaffRequest }>("POST", `/api/v1/staff/requests/${id}/dismiss/`),
    users: (p: { q?: string; offset?: number } = {}) => request<Paged<StaffUser>>("GET", `/api/v1/staff/users/?${query(p)}`),
    setUserActive: (id: number, active: boolean) =>
      request<{ user: StaffUser }>("POST", `/api/v1/staff/users/${id}/active/`, { active }),
    plans: () => request<{ results: StaffPlan[] }>("GET", "/api/v1/staff/plans/"),
    createPlan: (p: Partial<StaffPlan>) => request<{ plan: StaffPlan }>("POST", "/api/v1/staff/plans/", p),
    updatePlan: (id: number, p: Partial<StaffPlan>) => request<{ plan: StaffPlan }>("PATCH", `/api/v1/staff/plans/${id}/`, p),
  },
  team: {
    get: () => request<{ members: TeamMember[]; invites: TeamInvite[] }>("GET", "/api/v1/team/"),
    invite: (email: string, role: Role) => request<TeamInvite>("POST", "/api/v1/team/invites/", { email, role }),
    resend: (id: number) => request<TeamInvite>("POST", `/api/v1/team/invites/${id}/`),
    revoke: (id: number) => request<void>("DELETE", `/api/v1/team/invites/${id}/`),
    setRole: (userId: number, role: Role) => request<void>("PATCH", `/api/v1/team/members/${userId}/`, { role }),
    remove: (userId: number) => request<void>("DELETE", `/api/v1/team/members/${userId}/`),
    transfer: (userId: number) => request<void>("POST", "/api/v1/team/transfer/", { user_id: userId }),
  },
  accounts: {
    list: () => request<Page<SocialAccount>>("GET", "/api/v1/accounts/?page_size=200"),
    remove: (id: number) => request<void>("DELETE", `/api/v1/accounts/${id}/`),
    tiktokCreator: (id: number) => request<TikTokCreatorInfo>("GET", `/api/v1/accounts/${id}/tiktok-creator/`),
  },
  connect: (provider: Provider, returnUrl: string) =>
    request<{ authorize_url: string }>("POST", `/api/v1/connect/${provider}/`, { return_url: returnUrl }),
  media: {
    list: (params: { kind?: "image" | "video"; unused?: boolean; q?: string; tag?: string; page?: number; page_size?: number } = {}) =>
      request<Page<MediaAsset>>("GET", `/api/v1/media/${qs(params)}`),
    remove: (id: number) => request<void>("DELETE", `/api/v1/media/${id}/`),
    setThumbnail: (id: number, jpeg: Blob) => {
      const form = new FormData();
      form.append("file", jpeg, "thumbnail.jpg");
      return request<MediaAsset>("POST", `/api/v1/media/${id}/thumbnail/`, form);
    },
    update: (id: number, input: { original_name?: string; tags?: string[] }) =>
      request<MediaAsset>("PATCH", `/api/v1/media/${id}/`, input),
    tags: () => request<{ tag: string; count: number }[]>("GET", "/api/v1/media/tags/"),
    bulkTag: (ids: number[], add: string[], remove: string[] = []) =>
      request<{ updated: number }>("POST", "/api/v1/media/bulk-tag/", { ids, add, remove }),
    /**
     * Upload a file. With direct uploads on (config direct_uploads), the browser
     * PUTs it straight into the bucket and the server checks the result;
     * otherwise it's posted to the API. onProgress gets 0..1 (direct only).
     */
    upload: async (file: File, meta: { width?: number; height?: number; duration_seconds?: number },
      opts: { direct?: boolean; onProgress?: (fraction: number) => void } = {}) => {
      if (opts.direct) {
        const ticket = await request<{ upload_id: number; url: string; headers: Record<string, string> }>(
          "POST", "/api/v1/media/upload-url/", { name: file.name, content_type: file.type, size: file.size });
        await putWithProgress(ticket.url, file, ticket.headers, opts.onProgress);
        return request<MediaAsset>("POST", "/api/v1/media/complete/", { upload_id: ticket.upload_id });
      }
      const form = new FormData();
      form.append("file", file);
      for (const [k, v] of Object.entries(meta)) if (v !== undefined) form.append(k, String(v));
      return request<MediaAsset>("POST", "/api/v1/media/", form);
    },
  },
  ai: {
    captions: (input: { caption: string; platforms: Platform[]; format: PostFormat; language: CaptionLanguage }) =>
      request<{ variants: CaptionVariants }>("POST", "/api/v1/ai/captions/", input),
  },
  usage: () => request<Usage>("GET", "/api/v1/usage/"),
  config: () => request<ServerConfig>("GET", "/api/v1/config/"),
  updateConfig: (input: { require_approval?: boolean; utm_domains?: string[]; utm_campaign?: string; monthly_report_language?: "" | "en" | "ar"; calendar_seasons?: SeasonSet[] }) => request<ServerConfig>("PATCH", "/api/v1/config/", input),
  attention: () => request<Attention>("GET", "/api/v1/attention/"),
  comments: {
    list: (params: { state?: "open" | "replied" | "done" | "all"; platform?: Platform; page?: number } = {}) =>
      request<Page<InboxComment>>("GET", `/api/v1/comments/${qs(params)}`),
    reply: (id: number, text: string) => request<InboxComment>("POST", `/api/v1/comments/${id}/reply/`, { text }),
    mark: (id: number, state: "open" | "done") => request<InboxComment>("POST", `/api/v1/comments/${id}/mark/`, { state }),
    refresh: () => request<{ targets: number; new: number; errors: number }>("POST", "/api/v1/comments/refresh/"),
  },
  problems: (days = 30) => request<Problems>("GET", `/api/v1/problems/${qs({ days })}`),
  templates: {
    list: () => request<PostTemplate[]>("GET", "/api/v1/templates/"),
    create: (t: PostTemplateInput) => request<PostTemplate>("POST", "/api/v1/templates/", t),
    update: (id: number, t: Partial<PostTemplateInput>) => request<PostTemplate>("PATCH", `/api/v1/templates/${id}/`, t),
    remove: (id: number) => request<void>("DELETE", `/api/v1/templates/${id}/`),
  },
  notes: {
    list: (from: string, to: string) => request<CalendarNote[]>("GET", `/api/v1/calendar-notes/${qs({ from, to })}`),
    create: (n: Omit<CalendarNote, "id">) => request<CalendarNote>("POST", "/api/v1/calendar-notes/", n),
    update: (id: number, n: Partial<Omit<CalendarNote, "id">>) => request<CalendarNote>("PATCH", `/api/v1/calendar-notes/${id}/`, n),
    remove: (id: number) => request<void>("DELETE", `/api/v1/calendar-notes/${id}/`),
  },
  snippets: {
    list: () => request<Snippet[]>("GET", "/api/v1/snippets/"),
    create: (s: Pick<Snippet, "kind" | "name" | "text">) => request<Snippet>("POST", "/api/v1/snippets/", s),
    update: (id: number, s: Partial<Pick<Snippet, "name" | "text">>) => request<Snippet>("PATCH", `/api/v1/snippets/${id}/`, s),
    remove: (id: number) => request<void>("DELETE", `/api/v1/snippets/${id}/`),
  },
  bulkImport: (file: File, timezone: string, commit: boolean) => {
    const form = new FormData();
    form.append("file", file);
    form.append("timezone", timezone);
    form.append("commit", String(commit));
    return request<ImportResult>("POST", "/api/v1/import/", form);
  },
  analytics: (from: string, to?: string) => request<Analytics>("GET", `/api/v1/analytics/${qs({ from, to })}`),
  bio: {
    get: () => request<BioPage>("GET", "/api/v1/bio/"),
    save: (p: Omit<BioPage, "public_url" | "clicks">) => request<BioPage>("PUT", "/api/v1/bio/", p),
  },
  reports: {
    list: () => request<MonthlyReport[]>("GET", "/api/v1/reports/"),
    create: (month: string, language: "en" | "ar") => request<MonthlyReport>("POST", "/api/v1/reports/", { month, language }),
    download: (id: number) => download(`/api/v1/reports/${id}/`),
    remove: (id: number) => request<void>("DELETE", `/api/v1/reports/${id}/`),
  },
  exports: {
    list: () => request<WorkspaceExport[]>("GET", "/api/v1/exports/"),
    start: (includeMedia: boolean) => request<WorkspaceExport>("POST", "/api/v1/exports/", { include_media: includeMedia }),
    link: (id: number) => request<{ url: string }>("GET", `/api/v1/exports/${id}/file/`),
  },
  activity: {
    list: (f: AuditFilters & { before?: string } = {}) =>
      request<{ results: AuditEntry[]; next_before: string | null }>("GET", `/api/v1/activity/${qs({ ...f })}`),
    csv: (f: AuditFilters = {}) => download(`/api/v1/activity/export/${qs({ ...f })}`),
  },
  hashtags: (params: { platform?: Platform; days?: number } = {}) =>
    request<{ hashtags: { tag: string; posts: number; avg_engagement: number }[]; basis: number }>(
      "GET", `/api/v1/analytics/hashtags/${qs(params)}`),
  analyticsCsv: (from: string, to?: string) => download(`/api/v1/analytics/export/${qs({ from, to })}`),
  queue: {
    slots: () => request<QueueSlot[]>("GET", "/api/v1/queue/slots/"),
    saveSlots: (slots: QueueSlot[]) => request<QueueSlot[]>("PUT", "/api/v1/queue/slots/", slots),
    best: (accountIds: number[], excludePost?: number | null) =>
      request<BestTimeSuggestion>(
        "GET", `/api/v1/queue/best/${qs({ account_ids: accountIds.join(","), exclude_post: excludePost ?? undefined })}`,
      ),
    next: (accountIds: number[], excludePost?: number | null) =>
      request<{ scheduled_at: string | null }>(
        "GET", `/api/v1/queue/next/${qs({ account_ids: accountIds.join(","), exclude_post: excludePost ?? undefined })}`,
      ),
  },
  posts: {
    list: (params: { from?: string; to?: string; status?: TargetStatus; unscheduled?: boolean; q?: string; account?: number; approval?: Exclude<Approval, "">; page_size?: number; page?: number } = {}) =>
      request<Page<Post>>("GET", `/api/v1/posts/${qs(params)}`),
    bulk: (action: "cancel" | "delete", ids: number[]) =>
      request<{ done: number[]; skipped: Record<string, string> }>("POST", "/api/v1/posts/bulk/", { action, ids }),
    bulkEdit: (input: BulkEdit & { ids: number[]; dry_run?: boolean }) =>
      request<{ done: number[]; skipped: Record<string, string>; dry_run: boolean }>("POST", "/api/v1/posts/bulk-edit/", input),
    get: (id: number) => request<Post>("GET", `/api/v1/posts/${id}/`),
    create: (input: PostInput) => request<Post>("POST", "/api/v1/posts/", input),
    update: (id: number, input: Partial<PostInput>) => request<Post>("PATCH", `/api/v1/posts/${id}/`, input),
    remove: (id: number) => request<void>("DELETE", `/api/v1/posts/${id}/`),
    cancel: (id: number) => request<Post>("POST", `/api/v1/posts/${id}/cancel/`),
    publishNow: (id: number) => request<Post>("POST", `/api/v1/posts/${id}/publish-now/`),
    /** Send failed accounts again (all failed, or just these target IDs). */
    bulkCreate: (input: {
      account_ids: number[]; format: PostFormat; mode: "queue" | "interval" | "draft";
      items: { media_ids: number[]; caption?: string; media_alt?: Record<string, string> }[];
      start?: string; every_hours?: number; dry_run?: boolean;
    }) => request<{ times: (string | null)[]; created: number[] }>("POST", "/api/v1/posts/bulk-create/", input),
    retry: (id: number, targetIds?: number[]) =>
      request<Post>("POST", `/api/v1/posts/${id}/retry/`, targetIds ? { target_ids: targetIds } : {}),
    activity: (id: number) => request<PostActivity[]>("GET", `/api/v1/posts/${id}/activity/`),
    approve: (id: number, note = "") => request<Post>("POST", `/api/v1/posts/${id}/approve/`, { note }),
    stopRepeat: (id: number) => request<Post>("POST", `/api/v1/posts/${id}/stop-repeat/`),
    reject: (id: number, note: string) => request<Post>("POST", `/api/v1/posts/${id}/reject/`, { note }),
  },
};
