// Compile-time check that the hand-written types in api.ts still match the
// backend's OpenAPI schema (docs/api/openapi.yaml -> openapi.d.ts, regenerated
// with `npm run gen:api`). Nothing here runs; `vue-tsc` fails the build when
// a field is missing from the API or an enum differs.
import type * as Api from "../api";
import type { components } from "./openapi";

type S = components["schemas"];

/** Every key of Hand must exist in Gen. */
type KeysIn<Hand, Gen> = Exclude<keyof Hand, keyof Gen> extends never
  ? true
  : { missingFromApi: Exclude<keyof Hand, keyof Gen> };
/** Two string unions must be the same set. */
type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : { onlyInApi: Exclude<B, A> }) : { onlyInUi: Exclude<A, B> };

export const checks: true[] = [
  true as KeysIn<Api.Post, S["Post"]>,
  true as KeysIn<Api.PostTarget, S["PostTarget"]>,
  true as KeysIn<Api.MediaAsset, S["MediaAsset"]>,
  true as KeysIn<Api.SocialAccount, S["SocialAccount"]>,
  true as KeysIn<Api.PostActivity, S["PostActivity"]>,
  true as KeysIn<Api.Snippet, S["Snippet"]>,
  true as KeysIn<Api.Attention, S["Attention"]>,
  true as KeysIn<Api.ServerConfig, S["ServerConfig"]>,
  true as KeysIn<Api.TikTokCreatorInfo, S["TikTokCreatorInfo"]>,
  true as KeysIn<Api.AuditEntry, S["AuditEntry"]>,
  true as KeysIn<Api.LimitWarning, S["LimitWarning"]>,
  true as KeysIn<Api.BestTimeSuggestion, S["BestTimeSuggestion"]>,
  true as KeysIn<Api.WorkspaceExport, S["Export"]>,
  true as KeysIn<Api.Me, S["AuthMe"]>,
  true as KeysIn<Api.TeamMember, S["TeamMember"]>,
  true as KeysIn<Api.Billing, S["Billing"]>,
  true as KeysIn<Api.BillingPlan, S["BillingPlan"]>,
  true as KeysIn<Api.TeamInvite, S["TeamInvite"]>,
  true as KeysIn<Api.InviteInfo, S["InviteInfo"]>,
  true as KeysIn<Api.AuthOptions, S["AuthOptions"]>,
  true as KeysIn<Api.StaffWorkspace, S["StaffWorkspace"]>,
  true as KeysIn<Api.StaffRequest, S["StaffRequest"]>,
  true as KeysIn<Api.StaffMember, S["StaffMember"]>,
  true as KeysIn<Api.StaffWorkspaceDetail, S["StaffWorkspaceDetail"]>,
  true as KeysIn<Api.StaffUser, S["StaffUser"]>,
  true as KeysIn<Api.StaffPlan, S["StaffPlan"]>,
  true as KeysIn<Api.StaffOverview, S["StaffOverview"]>,
  true as Same<Api.Role, S["AuthWorkspace"]["role"]>,
  true as Same<Api.AuditEntry["kind"], S["AuditEntryKindEnum"]>,
  true as Same<Api.Platform, S["PlatformEnum"]>,
  true as Same<Api.PostFormat, S["PostFormatEnum"]>,
  true as Same<Api.TargetStatus, S["PostTargetStatusEnum"]>,
  true as Same<Api.ActivityAction, S["ActivityActionEnum"]>,
  true as Same<Api.SocialAccount["status"], S["SocialAccountStatusEnum"]>,
  true as Same<Api.MediaAsset["kind"], S["MediaAssetKindEnum"]>,
  true as Same<Api.Snippet["kind"], S["SnippetKindEnum"]>,
  true as Same<Api.CaptionLanguage, S["LanguageEnum"]>,
];
