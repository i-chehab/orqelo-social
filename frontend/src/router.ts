import { createRouter, createWebHistory } from "vue-router";

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: "/", redirect: "/posts" },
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
  ],
});
