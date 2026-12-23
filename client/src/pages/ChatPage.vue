<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { api, streamChat } from "../api.js";

const props = defineProps({
  selectedAgentId: { type: String, default: "" },
});
const emit = defineEmits(["select-agent"]);

const agents = ref([]);
const conversations = ref([]);
const conversation = ref(null);
const draft = ref("");
const pending = ref("");
const streaming = ref(false);
const error = ref("");

const agentId = computed(() => props.selectedAgentId || agents.value[0]?.id || "");
const currentAgent = computed(
  () => agents.value.find((item) => item.id === agentId.value) || null,
);
const messages = computed(() => conversation.value?.messages || []);

async function reloadAgents() {
  const next = await api.listAgents();
  agents.value = next;
  if (!props.selectedAgentId && next[0]) emit("select-agent", next[0].id);
}

async function reloadConversations(nextAgentId) {
  if (!nextAgentId) {
    conversations.value = [];
    return [];
  }
  const next = await api.listConversations(nextAgentId);
  conversations.value = next;
  return next;
}

onMounted(() => {
  reloadAgents().catch((err) => {
    error.value = err.message;
  });
});

watch(
  agentId,
  async (nextAgentId) => {
    if (!nextAgentId) return;
    conversation.value = null;
    try {
      const list = await reloadConversations(nextAgentId);
      if (list[0]) {
        conversation.value = await api.getConversation(list[0].id);
      }
    } catch (err) {
      error.value = err.message;
    }
  },
  { immediate: true },
);

async function openConversation(id) {
  error.value = "";
  conversation.value = await api.getConversation(id);
}

async function newConversation() {
  if (!agentId.value) return;
  error.value = "";
  const created = await api.createConversation(agentId.value);
  await reloadConversations(agentId.value);
  conversation.value = { ...created, messages: [] };
}

async function sendMessage() {
  const content = draft.value.trim();
  if (!content || streaming.value || !agentId.value) return;

  error.value = "";
  draft.value = "";
  streaming.value = true;
  pending.value = "";

  try {
    let active = conversation.value;
    if (!active) {
      active = await api.createConversation(agentId.value);
      active = { ...active, messages: [] };
      conversation.value = active;
    }

    await streamChat(active.id, content, {
      onUser: (payload) => {
        const current = conversation.value || active;
        conversation.value = {
          ...current,
          title: payload.title || current?.title,
          messages: [
            ...(current.messages || []),
            { id: payload.id, role: "user", content: payload.content },
          ],
        };
      },
      onDelta: (payload) => {
        pending.value += payload.content || "";
      },
      onDone: () => {
        pending.value = "";
      },
      onError: (payload) => {
        error.value = payload.message || "模型调用失败";
      },
    });

    conversation.value = await api.getConversation(active.id);
    await reloadConversations(agentId.value);
  } catch (err) {
    error.value = err.message;
  } finally {
    streaming.value = false;
    pending.value = "";
  }
}
</script>

<template>
  <section class="page chat-page">
    <header class="page-header">
      <div>
        <h1>对话</h1>
        <p>选择智能体后发送消息。若接口支持流式输出，回复会逐步显示。</p>
      </div>
    </header>

    <div class="chat-layout">
      <aside class="card chat-side">
        <label>
          智能体
          <select
            :value="agentId"
            @change="emit('select-agent', $event.target.value)"
          >
            <option value="">请选择</option>
            <option v-for="agent in agents" :key="agent.id" :value="agent.id">
              {{ agent.name }}
            </option>
          </select>
        </label>
        <p v-if="currentAgent" class="muted">当前模型：{{ currentAgent.modelDisplayName }}</p>
        <button type="button" :disabled="!agentId" @click="newConversation">新对话</button>
        <ul class="list compact">
          <li v-for="item in conversations" :key="item.id">
            <button
              type="button"
              :class="conversation?.id === item.id ? 'conv active' : 'conv'"
              @click="openConversation(item.id)"
            >
              {{ item.title }}
            </button>
          </li>
        </ul>
      </aside>

      <div class="card chat-main">
        <div class="messages" data-testid="chat-messages">
          <p v-if="messages.length === 0 && !pending" class="muted empty-chat">
            发送一条消息开始对话。
          </p>
          <div
            v-for="message in messages"
            :key="message.id"
            :class="`bubble ${message.role}`"
            :data-role="message.role"
          >
            <span class="role">{{ message.role === "user" ? "我" : currentAgent?.name || "智能体" }}</span>
            <p>{{ message.content }}</p>
          </div>
          <div v-if="pending" class="bubble assistant" data-role="assistant">
            <span class="role">{{ currentAgent?.name || "智能体" }}</span>
            <p>{{ pending }}</p>
          </div>
        </div>
        <p v-if="error" class="error">{{ error }}</p>
        <form class="composer" @submit.prevent="sendMessage">
          <textarea
            name="message"
            rows="3"
            v-model="draft"
            :placeholder="agentId ? '输入消息，按发送开始对话' : '请先创建智能体'"
            :disabled="!agentId || streaming"
          />
          <button type="submit" :disabled="!agentId || streaming || !draft.trim()">
            {{ streaming ? "生成中…" : "发送" }}
          </button>
        </form>
      </div>
    </div>
  </section>
</template>
