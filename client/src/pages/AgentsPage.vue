<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api.js";

const emit = defineEmits(["chat"]);

const emptyAgentForm = {
  name: "",
  systemPrompt: "你是一个乐于助人的智能助手。",
  modelConfigId: "",
};

const models = ref([]);
const agents = ref([]);
const form = reactive({ ...emptyAgentForm });
const editingId = ref(null);
const error = ref("");
const saving = ref(false);

async function reload() {
  const [nextModels, nextAgents] = await Promise.all([api.listModels(), api.listAgents()]);
  models.value = nextModels;
  agents.value = nextAgents;
  if (!form.modelConfigId) {
    form.modelConfigId = nextModels[0]?.id || "";
  }
}

onMounted(() => {
  reload().catch((err) => {
    error.value = err.message;
  });
});

function startEdit(agent) {
  editingId.value = agent.id;
  form.name = agent.name;
  form.systemPrompt = agent.systemPrompt;
  form.modelConfigId = agent.modelConfigId;
  error.value = "";
}

function resetForm() {
  editingId.value = null;
  form.name = emptyAgentForm.name;
  form.systemPrompt = emptyAgentForm.systemPrompt;
  form.modelConfigId = models.value[0]?.id || "";
}

async function onSubmit() {
  saving.value = true;
  error.value = "";
  try {
    if (editingId.value) {
      await api.updateAgent(editingId.value, { ...form });
    } else {
      await api.createAgent({ ...form });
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
  if (!window.confirm("删除智能体会同时删除它的对话，确定继续吗？")) return;
  error.value = "";
  try {
    await api.deleteAgent(id);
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
        <h1>智能体</h1>
        <p>为每个智能体设置名称、系统提示词，并选择一个已配置的模型。</p>
      </div>
    </header>

    <div class="grid-2">
      <form class="card form" @submit.prevent="onSubmit">
        <h2>{{ editingId ? "编辑智能体" : "创建智能体" }}</h2>
        <label>
          名称
          <input name="agentName" v-model="form.name" placeholder="例如：客服助手" required />
        </label>
        <label>
          使用模型
          <select name="modelConfigId" v-model="form.modelConfigId" required>
            <option value="">请选择模型</option>
            <option v-for="model in models" :key="model.id" :value="model.id">
              {{ model.displayName }}（{{ model.modelId }}）
            </option>
          </select>
        </label>
        <label>
          系统提示词
          <textarea
            name="systemPrompt"
            rows="8"
            v-model="form.systemPrompt"
            placeholder="描述这个智能体的角色和行为"
          />
        </label>
        <p v-if="error" class="error">{{ error }}</p>
        <div class="actions">
          <button type="submit" :disabled="saving || models.length === 0">
            {{ saving ? "保存中…" : editingId ? "保存修改" : "创建智能体" }}
          </button>
          <button v-if="editingId" type="button" class="ghost" @click="resetForm">取消</button>
        </div>
        <p v-if="models.length === 0" class="muted">请先在「模型配置」里添加一个模型。</p>
      </form>

      <div class="card">
        <h2>已创建的智能体</h2>
        <p v-if="agents.length === 0" class="muted">还没有智能体。</p>
        <ul v-else class="list">
          <li v-for="agent in agents" :key="agent.id" class="list-item">
            <div>
              <strong>{{ agent.name }}</strong>
              <p class="muted">模型：{{ agent.modelDisplayName }}</p>
              <p class="muted clamp">{{ agent.systemPrompt || "未设置系统提示词" }}</p>
            </div>
            <div class="row-actions">
              <button type="button" @click="emit('chat', agent.id)">对话</button>
              <button type="button" class="ghost" @click="startEdit(agent)">编辑</button>
              <button type="button" class="danger" @click="onDelete(agent.id)">删除</button>
            </div>
          </li>
        </ul>
      </div>
    </div>
  </section>
</template>
