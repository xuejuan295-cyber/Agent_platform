<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { api } from "../api.js";

const emit = defineEmits(["chat"]);

const agents = ref([]);
const teams = ref([]);
const form = reactive({
  name: "",
  description: "",
  memberIds: [],
});
const editingId = ref(null);
const error = ref("");
const saving = ref(false);

const selectedMembers = computed(() =>
  form.memberIds
    .map((id) => agents.value.find((agent) => agent.id === id))
    .filter(Boolean),
);

async function reload() {
  const [nextAgents, nextTeams] = await Promise.all([api.listAgents(), api.listTeams()]);
  agents.value = nextAgents;
  teams.value = nextTeams;
}

onMounted(() => {
  reload().catch((err) => {
    error.value = err.message;
  });
});

function toggleMember(id) {
  if (form.memberIds.includes(id)) {
    form.memberIds = form.memberIds.filter((item) => item !== id);
  } else {
    form.memberIds = [...form.memberIds, id];
  }
}

function moveMember(id, delta) {
  const index = form.memberIds.indexOf(id);
  const next = index + delta;
  if (index < 0 || next < 0 || next >= form.memberIds.length) return;
  const copy = [...form.memberIds];
  const [item] = copy.splice(index, 1);
  copy.splice(next, 0, item);
  form.memberIds = copy;
}

function startEdit(team) {
  editingId.value = team.id;
  form.name = team.name;
  form.description = team.description;
  form.memberIds = team.members.map((item) => item.agentId);
  error.value = "";
}

function resetForm() {
  editingId.value = null;
  form.name = "";
  form.description = "";
  form.memberIds = [];
}

async function onSubmit() {
  saving.value = true;
  error.value = "";
  try {
    const body = {
      name: form.name,
      description: form.description,
      memberIds: form.memberIds,
    };
    if (editingId.value) {
      await api.updateTeam(editingId.value, body);
    } else {
      await api.createTeam(body);
    }
    resetForm();
    await reload();
  } catch (err) {
    error.value = err.message;
  } finally {
    saving.value = false;
  }
}

async function onDelete(id) {
  if (!window.confirm("删除团队会同时删除它的协同对话，确定继续吗？")) return;
  error.value = "";
  try {
    await api.deleteTeam(id);
    if (editingId.value === id) resetForm();
    await reload();
  } catch (err) {
    error.value = err.message;
  }
}
</script>

<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>智能体团队</h1>
        <p>把多个智能体组成团队。用户发送一条请求后，成员会按顺序发言，对话里会显示每个人的贡献。</p>
      </div>
    </header>

    <div class="grid-2">
      <form class="card form" @submit.prevent="onSubmit">
        <h2>{{ editingId ? "编辑团队" : "创建团队" }}</h2>
        <label>
          名称
          <input name="teamName" v-model="form.name" placeholder="例如：方案评审组" required />
        </label>
        <label>
          说明
          <textarea name="teamDescription" rows="3" v-model="form.description" placeholder="可选" />
        </label>
        <div>
          <p class="field-label">成员（按勾选顺序发言，至少两人）</p>
          <p v-if="agents.length < 2" class="muted">请先创建至少两个智能体。</p>
          <label v-for="agent in agents" :key="agent.id" class="checkbox">
            <input
              type="checkbox"
              :checked="form.memberIds.includes(agent.id)"
              @change="toggleMember(agent.id)"
            />
            {{ agent.name }}
          </label>
        </div>
        <ol v-if="selectedMembers.length" class="member-order">
          <li v-for="agent in selectedMembers" :key="agent.id">
            <span>{{ agent.name }}</span>
            <span class="row-actions">
              <button type="button" class="ghost" @click="moveMember(agent.id, -1)">上移</button>
              <button type="button" class="ghost" @click="moveMember(agent.id, 1)">下移</button>
            </span>
          </li>
        </ol>
        <p v-if="error" class="error">{{ error }}</p>
        <div class="actions">
          <button type="submit" :disabled="saving || form.memberIds.length < 2">
            {{ saving ? "保存中…" : editingId ? "保存修改" : "创建团队" }}
          </button>
          <button v-if="editingId" type="button" class="ghost" @click="resetForm">取消</button>
        </div>
      </form>

      <div class="card">
        <h2>已创建的团队</h2>
        <p v-if="teams.length === 0" class="muted">还没有团队。</p>
        <ul v-else class="list">
          <li v-for="team in teams" :key="team.id" class="list-item">
            <div>
              <strong>{{ team.name }}</strong>
              <p class="muted">
                成员：{{ team.members.map((item) => item.name).join(" → ") || "无" }}
              </p>
              <p class="muted clamp">{{ team.description || "未填写说明" }}</p>
            </div>
            <div class="row-actions">
              <button type="button" @click="emit('chat', team.id)">协同对话</button>
              <button type="button" class="ghost" @click="startEdit(team)">编辑</button>
              <button type="button" class="danger" @click="onDelete(team.id)">删除</button>
            </div>
          </li>
        </ul>
      </div>
    </div>
  </section>
</template>
