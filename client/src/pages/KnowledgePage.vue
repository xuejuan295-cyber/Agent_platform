<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api.js";

const bases = ref([]);
const selectedId = ref("");
const detail = ref(null);
const form = reactive({ name: "", description: "" });
const paste = reactive({ title: "", content: "" });
const uploadTitle = ref("");
const fileInput = ref(null);
const error = ref("");
const saving = ref(false);

async function reloadList(keepSelection = true) {
  bases.value = await api.listKnowledgeBases();
  if (!keepSelection || !bases.value.some((item) => item.id === selectedId.value)) {
    selectedId.value = bases.value[0]?.id || "";
  }
  if (selectedId.value) {
    detail.value = await api.getKnowledgeBase(selectedId.value);
  } else {
    detail.value = null;
  }
}

onMounted(() => {
  reloadList(false).catch((err) => {
    error.value = err.message;
  });
});

async function selectBase(id) {
  error.value = "";
  selectedId.value = id;
  detail.value = await api.getKnowledgeBase(id);
}

async function createBase() {
  saving.value = true;
  error.value = "";
  try {
    const created = await api.createKnowledgeBase({ ...form });
    form.name = "";
    form.description = "";
    selectedId.value = created.id;
    await reloadList();
  } catch (err) {
    error.value = err.message;
  } finally {
    saving.value = false;
  }
}

async function removeBase(id) {
  if (!window.confirm("删除知识库会同时删除其中的文档，确定继续吗？")) return;
  error.value = "";
  try {
    await api.deleteKnowledgeBase(id);
    await reloadList(false);
  } catch (err) {
    error.value = err.message;
  }
}

async function pasteDocument() {
  if (!selectedId.value) return;
  saving.value = true;
  error.value = "";
  try {
    await api.pasteDocument(selectedId.value, { ...paste });
    paste.title = "";
    paste.content = "";
    await reloadList();
  } catch (err) {
    error.value = err.message;
  } finally {
    saving.value = false;
  }
}

async function uploadDocument() {
  const file = fileInput.value?.files?.[0];
  if (!selectedId.value || !file) {
    error.value = "请选择要上传的文件";
    return;
  }
  saving.value = true;
  error.value = "";
  try {
    const data = new FormData();
    data.append("file", file);
    data.append("title", uploadTitle.value);
    await api.uploadDocument(selectedId.value, data);
    uploadTitle.value = "";
    if (fileInput.value) fileInput.value.value = "";
    await reloadList();
  } catch (err) {
    error.value = err.message;
  } finally {
    saving.value = false;
  }
}

async function removeDocument(id) {
  if (!window.confirm("确定删除这篇文档吗？")) return;
  error.value = "";
  try {
    await api.deleteDocument(id);
    await reloadList();
  } catch (err) {
    error.value = err.message;
  }
}
</script>

<template>
  <section class="page">
    <header class="page-header">
      <div>
        <h1>知识库</h1>
        <p>粘贴或上传文档。绑定到智能体后，对话会检索相关段落并展示引用。</p>
      </div>
    </header>

    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid-2">
      <form class="card form" @submit.prevent="createBase">
        <h2>新建知识库</h2>
        <label>
          名称
          <input name="kbName" v-model="form.name" placeholder="例如：产品手册" required />
        </label>
        <label>
          说明
          <textarea name="kbDescription" rows="3" v-model="form.description" placeholder="可选" />
        </label>
        <button type="submit" :disabled="saving">创建知识库</button>
      </form>

      <div class="card">
        <h2>已有知识库</h2>
        <p v-if="bases.length === 0" class="muted">还没有知识库。</p>
        <ul v-else class="list">
          <li v-for="item in bases" :key="item.id" class="list-item">
            <div>
              <strong>{{ item.name }}</strong>
              <p class="muted">{{ item.documentCount }} 篇文档</p>
              <p class="muted clamp">{{ item.description || "未填写说明" }}</p>
            </div>
            <div class="row-actions">
              <button type="button" @click="selectBase(item.id)">打开</button>
              <button type="button" class="danger" @click="removeBase(item.id)">删除</button>
            </div>
          </li>
        </ul>
      </div>
    </div>

    <div v-if="detail" class="card kb-detail">
      <h2>{{ detail.name }}</h2>
      <div class="grid-2">
        <form class="form" @submit.prevent="pasteDocument">
          <h3>粘贴文档</h3>
          <label>
            标题
            <input name="docTitle" v-model="paste.title" placeholder="例如：部署说明" required />
          </label>
          <label>
            内容
            <textarea
              name="docContent"
              rows="8"
              v-model="paste.content"
              placeholder="把文档正文粘贴到这里"
              required
            />
          </label>
          <button type="submit" :disabled="saving">保存到知识库</button>
        </form>

        <form class="form" @submit.prevent="uploadDocument">
          <h3>上传文档</h3>
          <label>
            标题（可选）
            <input name="uploadTitle" v-model="uploadTitle" placeholder="默认使用文件名" />
          </label>
          <label>
            文件
            <input
              ref="fileInput"
              name="uploadFile"
              type="file"
              accept=".txt,.md,.csv,.json,text/plain,text/markdown"
            />
          </label>
          <p class="muted">支持 UTF-8 的 txt、md、csv、json。</p>
          <button type="submit" :disabled="saving">上传文件</button>
        </form>
      </div>

      <h3>文档列表</h3>
      <p v-if="!detail.documents?.length" class="muted">这个知识库还没有文档。</p>
      <ul v-else class="list">
        <li v-for="doc in detail.documents" :key="doc.id" class="list-item">
          <div>
            <strong>{{ doc.title }}</strong>
            <p class="muted">
              {{ doc.sourceType === "upload" ? "上传" : "粘贴" }}
              · {{ doc.charCount }} 字
              <span v-if="doc.filename"> · {{ doc.filename }}</span>
            </p>
            <p class="muted clamp">{{ doc.preview }}</p>
          </div>
          <button type="button" class="danger" @click="removeDocument(doc.id)">删除</button>
        </li>
      </ul>
    </div>
  </section>
</template>
