from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts.api import SocialAccountViewSet
from apps.accounts.deletion import meta_data_deletion, meta_data_deletion_status
from apps.accounts.oauth.views import ConnectStart, oauth_callback
from apps.ai.api import CaptionsView, UsageView
from apps.analytics.api import (
    AnalyticsExportView, AnalyticsView, HashtagsView, ReportFileView, ReportsView,
)
from apps.slots.api import BestTimeView, NextSlotView, SlotsView
from apps.audit.api import AuditExportView, AuditView
from apps.bio.api import BioPageView
from apps.bio.views import go as bio_go
from apps.bio.views import public_page as bio_page
from apps.comments.api import CommentViewSet
from apps.posts.api import (
    AttentionView, BulkImportView, ProblemsView, CalendarNoteViewSet, MediaAssetViewSet, PostTemplateViewSet, PostViewSet,
    SnippetViewSet,
)
from apps.tenants.config_api import ConfigView
from apps.exports.api import ExportFileView, ExportsView
from apps.identity import api as auth_api
from apps.identity import team as team_api
from apps.billing import api as billing_api
from apps.staff import api as staff_api
from apps.tenants.internal import DeleteTenant, ResumeTenant, SuspendTenant, TenantExport, TenantExportStatus
from config.metrics import metrics_view

def healthz(request):
    """Liveness + DB check for load balancers. No auth, no details."""
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
    except Exception:
        return JsonResponse({"ok": False}, status=503)
    return JsonResponse({"ok": True})


router = DefaultRouter()
router.register("accounts", SocialAccountViewSet, basename="account")
router.register("media", MediaAssetViewSet, basename="media")
router.register("posts", PostViewSet, basename="post")
router.register("snippets", SnippetViewSet, basename="snippet")
router.register("calendar-notes", CalendarNoteViewSet, basename="calendar-note")
router.register("templates", PostTemplateViewSet, basename="post-template")
router.register("comments", CommentViewSet, basename="comment")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", healthz),
    path("l/<slug:slug>/", bio_page, name="bio-page"),
    path("l/<slug:slug>/go/<str:link_id>", bio_go, name="bio-go"),
    path("api/v1/bio/", BioPageView.as_view(), name="bio"),
    path("api/v1/activity/", AuditView.as_view(), name="activity"),
    path("api/v1/activity/export/", AuditExportView.as_view(), name="activity-export"),
    path("api/v1/exports/", ExportsView.as_view(), name="exports"),
    path("api/v1/auth/options/", auth_api.OptionsView.as_view()),
    path("api/v1/auth/signup/", auth_api.SignupView.as_view()),
    path("api/v1/auth/login/", auth_api.LoginView.as_view()),
    path("api/v1/auth/verify-email/", auth_api.VerifyEmailView.as_view()),
    path("api/v1/auth/verify-email/resend/", auth_api.ResendVerifyView.as_view()),
    path("api/v1/auth/password/forgot/", auth_api.ForgotPasswordView.as_view()),
    path("api/v1/auth/password/reset/", auth_api.ResetPasswordView.as_view()),
    path("api/v1/auth/password/change/", auth_api.ChangePasswordView.as_view()),
    path("api/v1/auth/magic-link/", auth_api.MagicLinkView.as_view()),
    path("api/v1/auth/magic-link/verify/", auth_api.MagicLinkVerifyView.as_view()),
    path("api/v1/auth/phone/start/", auth_api.PhoneStartView.as_view()),
    path("api/v1/auth/phone/verify/", auth_api.PhoneVerifyView.as_view()),
    path("api/v1/auth/google/start/", auth_api.GoogleStartView.as_view()),
    path("api/v1/auth/google/callback/", auth_api.GoogleCallbackView.as_view()),
    path("api/v1/auth/handoff/", auth_api.HandoffView.as_view()),
    path("api/v1/auth/refresh/", auth_api.RefreshView.as_view()),
    path("api/v1/auth/logout/", auth_api.LogoutView.as_view()),
    path("api/v1/auth/me/", auth_api.MeView.as_view()),
    path("api/v1/auth/switch/", auth_api.SwitchWorkspaceView.as_view()),
    path("api/v1/auth/workspaces/", auth_api.WorkspacesView.as_view()),
    path("api/v1/auth/invite/", team_api.InviteInfoView.as_view()),
    path("api/v1/auth/invite/accept/", team_api.InviteAcceptView.as_view()),
    path("api/v1/team/", team_api.TeamView.as_view()),
    path("api/v1/billing/", billing_api.BillingView.as_view()),
    path("api/v1/billing/request/", billing_api.UpgradeRequestView.as_view()),
    path("api/v1/staff/overview/", staff_api.OverviewView.as_view()),
    path("api/v1/staff/workspaces/", staff_api.WorkspacesView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/", staff_api.WorkspaceDetailView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/plan/", staff_api.SetPlanView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/extend-trial/", staff_api.ExtendTrialView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/cancel/", staff_api.CancelPlanView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/suspend/", staff_api.SuspendView.as_view()),
    path("api/v1/staff/workspaces/<str:wid>/resume/", staff_api.ResumeView.as_view()),
    path("api/v1/staff/requests/", staff_api.RequestsView.as_view()),
    path("api/v1/staff/requests/<int:pk>/dismiss/", staff_api.DismissRequestView.as_view()),
    path("api/v1/staff/users/", staff_api.UsersView.as_view()),
    path("api/v1/staff/users/<int:pk>/active/", staff_api.UserActiveView.as_view()),
    path("api/v1/staff/plans/", staff_api.PlansView.as_view()),
    path("api/v1/staff/plans/<int:pk>/", staff_api.PlanDetailView.as_view()),
    path("api/v1/team/invites/", team_api.InvitesView.as_view()),
    path("api/v1/team/invites/<int:pk>/", team_api.InviteDetailView.as_view()),
    path("api/v1/team/members/<int:user_id>/", team_api.MemberView.as_view()),
    path("api/v1/team/transfer/", team_api.TransferView.as_view()),
    path("api/v1/exports/<int:pk>/file/", ExportFileView.as_view(), name="export-file"),
    path("metrics", metrics_view),
    path("api/v1/connect/<str:provider>/", ConnectStart.as_view(), name="connect"),
    path("api/v1/ai/captions/", CaptionsView.as_view(), name="ai-captions"),
    path("api/v1/usage/", UsageView.as_view(), name="usage"),
    path("api/v1/config/", ConfigView.as_view(), name="config"),
    path("api/v1/problems/", ProblemsView.as_view(), name="problems"),
    path("api/v1/attention/", AttentionView.as_view(), name="attention"),
    path("api/v1/import/", BulkImportView.as_view(), name="bulk-import"),
    path("api/v1/analytics/", AnalyticsView.as_view(), name="analytics"),
    path("api/v1/analytics/export/", AnalyticsExportView.as_view(), name="analytics-export"),
    path("api/v1/analytics/hashtags/", HashtagsView.as_view(), name="analytics-hashtags"),
    path("api/v1/reports/", ReportsView.as_view(), name="reports"),
    path("api/v1/reports/<int:pk>/", ReportFileView.as_view(), name="report-file"),
    path("api/v1/queue/slots/", SlotsView.as_view(), name="queue-slots"),
    path("api/v1/queue/next/", NextSlotView.as_view(), name="queue-next"),
    path("api/v1/queue/best/", BestTimeView.as_view(), name="queue-best"),
    path("api/v1/", include(router.urls)),
    path("api/internal/tenants/<str:tid>/suspend/", SuspendTenant.as_view(), name="tenant-suspend"),
    path("api/internal/tenants/<str:tid>/resume/", ResumeTenant.as_view(), name="tenant-resume"),
    path("api/internal/tenants/<str:tid>/export/", TenantExport.as_view(), name="tenant-export"),
    path("api/internal/tenants/<str:tid>/export/<int:pk>/", TenantExportStatus.as_view(), name="tenant-export-status"),
    path("api/internal/tenants/<str:tid>/", DeleteTenant.as_view(), name="tenant-delete"),
    path("oauth/meta/data-deletion", meta_data_deletion, name="meta-data-deletion"),
    path("oauth/meta/data-deletion/<str:code>", meta_data_deletion_status, name="meta-data-deletion-status"),
    path("oauth/<str:provider>/callback", oauth_callback, name="oauth-callback"),
    path("api/schema/", SpectacularAPIView.as_view(permission_classes=[]), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema", permission_classes=[]),
        name="docs",
    ),
]
