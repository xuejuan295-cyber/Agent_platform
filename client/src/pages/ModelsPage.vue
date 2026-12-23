<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api.js";

const emptyModelForm = {
  displayName: "",
  baseUrl: "https://api.openai.com/v1",
  apiKey: "",
  modelId: "",
};

const models = ref([]);
const form = reactive({ ...emptyModelForm });
const editingId = ref(null);
const error = ref("");
const saving = ref(false);

async function reload() {
  models.value = await api.listModels();
}

onMounted(() => {
  reload().catch((err) => {
    error.value = err.message;
  });
});

function startEdit(model) {
  editingId.value = model.id;
  form.displayName = model.displayName;
  form.baseUrl = model.baseUrl;
  form.apiKey = "";
  form.modelId = model.modelId;
  error.value = "";
}

function resetForm() {
  editingId.value = null;
  form.displayName = emptyModelForm.displayName;
  form.baseUrl = emptyModelForm.baseUrl;
  form.apiKey = emptyModelForm.apiKey;
  form.modelId = emptyModelForm.modelId;
}

async function onSubmit() {
  saving.value = true;
  error.value = "";
  try {
    if (editingId.value) {
      await api.updateModel(editingId.value, { ...form });
    } else {
      await api.createModel({ ...form });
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
  if (!window.confirm("确定删除这个模型配置吗？")) return;
  error.value = "";
  try {
    await api.deleteModel(id);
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
        <h1>模型配置</h1>
        <p>自行添加 OpenAI 兼容接口。密钥只保存在服务器，不会返回到浏览器。</p>
      </div>
    </header>

    <div class="grid-2">
      <form class="card form" @submit.prevent="onSubmit">
        <h2>{{ editingId ? "编辑模型" : "添加模型" }}</h2>
        <label>
          显示名称
          <input
            name="displayName"
            v-model="form.displayName"
            placeholder="例如：本地模拟模型"
            required
          />
        </label>
        <label>
          接口地址
          <input
            name="baseUrl"
            v-model="form.baseUrl"
            placeholder="https://api.openai.com/v1"
            required
          />
        </label>
        <label>
          API 密钥
          <input
            name="apiKey"
            type="password"
            v-model="form.apiKey"
            :placeholder="editingId ? '留空则保持原密钥' : '没有密钥可留空'"
            autocomplete="off"
          />
        </label>
        <label>
          模型 ID
          <input
            name="modelId"
            v-model="form.modelId"
            placeholder="例如：gpt-4o-mini 或 mock-model"
            required
          />
        </label>
        <p v-if="error" class="error">{{ error }}</p>
        <div class="actions">
          <button type="submit" :disabled="saving">
            {{ saving ? "保存中…" : editingId ? "保存修改" : "保存模型" }}
          </button>
          <button v-if="editingId" type="button" class="ghost" @click="resetForm">
            取消
          </button>
        </div>
      </form>

      <div class="card">
        <h2>已保存的模型</h2>
        <p v-if="models.length === 0" class="muted">还没有模型。先添加一个 OpenAI 兼容接口。</p>
        <ul v-else class="list">
          <li v-for="model in models" :key="model.id" class="list-item" data-testid="saved-model">
            <div>
              <strong>{{ model.displayName }}</strong>
              <p class="muted">{{ model.modelId }} · {{ model.baseUrl }}</p>
              <p class="muted">密钥：{{ model.apiKeySet ? "已保存在服务器" : "未设置" }}</p>
            </div>
            <div class="row-actions">
              <button type="button" class="ghost" @click="startEdit(model)">编辑</button>
              <button type="button" class="danger" @click="onDelete(model.id)">删除</button>
            </div>
          </li>
        </ul>
      </div>
    </div>
  </section>
</template>
