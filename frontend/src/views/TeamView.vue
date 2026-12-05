<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, type Role, type TeamInvite, type TeamMember } from "../api";
import { t } from "../i18n";
import { fmtDateTime } from "../lib/dates";
import { canManage, me, renew, role as myRole } from "../lib/session";
import { toast } from "../lib/toast";

const router = useRouter();
const members = ref<TeamMember[] | null>(null);
const invites = ref<TeamInvite[]>([]);
const email = ref("");
const newRole = ref<Role>("editor");
const busy = ref(false);
const ROLES: Role[] = ["admin", "editor", "viewer"];
const LABEL: Record<Role, string> = { owner: "Owner", admin: "Admin", editor: "Editor", viewer: "Viewer" };
const WHAT: Record<Role, string> = {
  owner: "Everything, including the team and the plan.",
  admin: "Everything, including the team and settings.",
  editor: "Writes and schedules posts (approval may be needed).",
  viewer: "Sees everything, changes nothing.",
};
const isOwner = computed(() => myRole.value === "owner");

async function load() {
  try {
    const r = await api.team.get();
    members.value = r.members;
    invites.value = r.invites;
  } catch (e) {
    toast((e as Error).message, "bad");
    members.value = [];
  }
}

async function act(fn: () => Promise<unknown>, ok?: string) {
  busy.value = true;
  try {
    await fn();
    if (ok) toast(ok, "good");
    await load();
  } catch (e) {
    toast((e as Error).message, "bad", 7000);
  } finally {
    busy.value = false;
  }
}

const sendInvite = () => act(async () => {
  await api.team.invite(email.value.trim(), newRole.value);
  email.value = "";
}, t("Invitation sent."));

const setRole = (m: TeamMember, r: Role) => act(() => api.team.setRole(m.user_id, r), t("Role changed."));
function remove(m: TeamMember) {
  if (!confirm(t("Remove {name} from this workspace?", { name: m.name }))) return;
  act(() => api.team.remove(m.user_id), t("Removed."));
}
async function leave() {
  const mine = members.value?.find((m) => m.you);
  if (!mine || !confirm(t("Leave this workspace? You'll need a new invitation to come back."))) return;
  await act(() => api.team.remove(mine.user_id));
  await renew();
  await router.push("/posts");
}
function transfer(m: TeamMember) {
  if (!confirm(t("Make {name} the owner? You'll become an admin.", { name: m.name }))) return;
  act(async () => { await api.team.transfer(m.user_id); await renew(); }, t("Ownership handed over."));
}
onMounted(load);
</script>

<template>
  <main class="page narrow">
    <div class="page-head">
      <div>
        <h1>{{ $t("Team") }}</h1>
        <p>{{ $t("People who work in {workspace}.", { workspace: me?.workspaces.find((w) => w.id === me?.workspace)?.name ?? "" }) }}</p>
      </div>
    </div>

    <section v-if="canManage" class="card block stack">
      <h2>{{ $t("Invite someone") }}</h2>
      <form class="row" @submit.prevent="sendInvite">
        <input v-model="email" class="input grow" type="email" dir="ltr" required :placeholder="$t('Email')" :aria-label="$t('Email')" />
        <select v-model="newRole" class="input role" :aria-label="$t('Role')">
          <option v-for="r in ROLES" :key="r" :value="r">{{ $t(LABEL[r]) }}</option>
        </select>
        <button class="btn primary" :disabled="busy">{{ $t("Invite") }}</button>
      </form>
      <p class="hint">{{ $t(WHAT[newRole]) }} {{ $t("The link works for 7 days.") }}</p>
    </section>

    <section class="card block stack">
      <h2>{{ $t("People") }}</h2>
      <p v-if="members === null" class="muted">{{ $t("Loading…") }}</p>
      <ul v-else class="list">
        <li v-for="m in members" :key="m.user_id">
          <div class="who">
            <b dir="auto">{{ m.name }}<span v-if="m.you" class="muted"> ({{ $t("you") }})</span></b>
            <small class="muted"><bdi dir="ltr">{{ m.email || m.phone }}</bdi></small>
          </div>
          <span class="spacer" />
          <select v-if="canManage && m.role !== 'owner' && !m.you" class="input role" :value="m.role" :disabled="busy"
            :aria-label="$t('Role')" @change="setRole(m, ($event.target as HTMLSelectElement).value as Role)">
            <option v-for="r in ROLES" :key="r" :value="r">{{ $t(LABEL[r]) }}</option>
          </select>
          <span v-else class="badge">{{ $t(LABEL[m.role]) }}</span>
          <button v-if="isOwner && !m.you" class="btn ghost sm" :disabled="busy" @click="transfer(m)">{{ $t("Make owner") }}</button>
          <button v-if="canManage && m.role !== 'owner' && !m.you" class="btn ghost sm danger" :disabled="busy" @click="remove(m)">{{ $t("Remove") }}</button>
          <button v-if="m.you && m.role !== 'owner'" class="btn ghost sm" :disabled="busy" @click="leave">{{ $t("Leave") }}</button>
        </li>
      </ul>
    </section>

    <section v-if="invites.length" class="card block stack">
      <h2>{{ $t("Waiting to join") }}</h2>
      <ul class="list">
        <li v-for="i in invites" :key="i.id">
          <div class="who"><bdi dir="ltr">{{ i.email }}</bdi>
            <small class="muted">{{ $t(LABEL[i.role]) }} · {{ $t("until {date}", { date: fmtDateTime(i.expires_at) }) }}</small></div>
          <span class="spacer" />
          <template v-if="canManage">
            <button class="btn ghost sm" :disabled="busy" @click="act(() => api.team.resend(i.id), t('Sent again.'))">{{ $t("Send again") }}</button>
            <button class="btn ghost sm danger" :disabled="busy" @click="act(() => api.team.revoke(i.id))">{{ $t("Cancel") }}</button>
          </template>
        </li>
      </ul>
    </section>
  </main>
</template>

<style scoped>
.narrow { max-width: 760px; }
.block { padding: 18px; margin-bottom: 16px; }
.block h2 { margin: 0; font-size: 16px; }
.row { display: flex; gap: 8px; flex-wrap: wrap; }
.grow { flex: 1 1 220px; }
.role { width: auto; flex: 0 0 auto; }
.list { list-style: none; margin: 0; padding: 0; }
.list li { display: flex; align-items: center; gap: 8px; padding: 10px 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
.list li:first-child { border-top: 0; }
.who { display: flex; flex-direction: column; min-width: 0; }
.spacer { flex: 1; }
.badge { font-size: 12px; font-weight: 600; padding: 3px 8px; border-radius: 999px; background: var(--primary-soft); color: var(--primary); }
</style>
