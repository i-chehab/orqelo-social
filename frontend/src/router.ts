import { createRouter, createWebHistory } from "vue-router";
import AuthView from "./views/AuthView.vue";
import { me, ready, signedIn, start } from "./lib/session";

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: "/", name: "home", component: () => import("./views/LandingView.vue"), meta: { public: true } },
    { path: "/privacy", name: "privacy", component: () => import("./views/LegalView.vue"), meta: { public: true } },
    { path: "/terms", name: "terms", component: () => import("./views/LegalView.vue"), meta: { public: true } },
    { path: "/login", name: "login", component: AuthView, meta: { public: true, auth: "login" } },
    { path: "/signup", name: "signup", component: AuthView, meta: { public: true, auth: "signup" } },
    { path: "/forgot", name: "forgot", component: AuthView, meta: { public: true, auth: "forgot" } },
    { path: "/auth/reset", name: "reset", component: AuthView, meta: { public: true, auth: "reset" } },
    { path: "/auth/verify", name: "verify", component: AuthView, meta: { public: true, auth: "verify" } },
    { path: "/auth/magic", name: "magic", component: AuthView, meta: { public: true, auth: "magic" } },
    { path: "/auth/google", name: "google", component: AuthView, meta: { public: true, auth: "google" } },
    { path: "/invite", name: "invite", component: () => import("./views/InviteView.vue"), meta: { public: true } },
    { path: "/billing", name: "billing", component: () => import("./views/BillingView.vue") },
    { path: "/team", name: "team", component: () => import("./views/TeamView.vue") },
    { path: "/account", name: "account", component: () => import("./views/AccountView.vue") },
    { path: "/posts", name: "posts", component: () => import("./views/PostsView.vue") },
    { path: "/compose", name: "compose", component: () => import("./views/ComposerView.vue") },
    { path: "/compose/:id(\\d+)", name: "edit", component: () => import("./views/ComposerView.vue"), props: true },
    { path: "/accounts", name: "accounts", component: () => import("./views/AccountsView.vue") },
    { path: "/import", name: "import", component: () => import("./views/ImportView.vue") },
    { path: "/analytics", name: "analytics", component: () => import("./views/AnalyticsView.vue") },
    { path: "/media", name: "media", component: () => import("./views/MediaView.vue") },
    { path: "/inbox", name: "inbox", component: () => import("./views/InboxView.vue") },
    { path: "/problems", name: "problems", component: () => import("./views/ProblemsView.vue") },
    { path: "/activity", name: "activity", component: () => import("./views/ActivityView.vue") },
    { path: "/settings", name: "settings", component: () => import("./views/SettingsView.vue") },
    { path: "/staff", name: "staff", component: () => import("./views/StaffView.vue"), meta: { staff: true } },
  ],
});

// Signed-out people go to sign-in (except on the public auth pages).
router.beforeEach(async (to) => {
  if (!ready.value) await start();
  if (to.meta.public) {
    if (signedIn.value && (to.name === "login" || to.name === "signup" || to.name === "home")) return "/posts";
    return true;
  }
  if (!signedIn.value) return { name: "login", query: to.fullPath !== "/posts" ? { next: to.fullPath } : {} };
  if (to.meta.staff && !me.value?.is_staff) return "/posts";
  return true;
});
