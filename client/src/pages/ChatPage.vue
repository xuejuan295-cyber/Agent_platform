<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { api, streamChat } from "../api.js";

const props = defineProps({
  selectedAgentId: { type: String, default: "" },
  selectedTeamId: { type: String, default: "" },
  selectedMode: { type: String, default: "agent" },
});
const emit = defineEmits(["select-agent", "select-team", "select-mode"]);

const agents = ref([]);
const teams = ref([]);
const conversations = ref([]);
const conversation = ref(null);
const draft = ref("");
const pending = ref("");
const pendingSpeaker = ref("");
const pendingTools = ref([]);
const pendingCitations = ref([]);
const liveMembers = ref([]);
const streaming = ref(false);
const error = ref("");

const mode = computed(() => props.selectedMode || "agent");
const agentId = computed(() => props.selectedAgentId || agents.value[0]?.id || "");
const teamId = computed(() => props.selectedTeamId || teams.value[0]?.id || "");
const currentAgent = computed(
  () => agents.value.find((item) => item.id === agentId.value) || null,
);
const currentTeam = computed(
  () => teams.value.find((item) => item.id === teamId.value) || null,
);
const canChat = computed(() =>
  mode.value === "team" ? Boolean(teamId.value) : Boolean(agentId.value),
);
const messages = computed(() => conversation.value?.messages || []);

function speakerLabel(message) {
  if (message.role === "user") return "我";
  return message.speakerName || currentAgent.value?.name || currentTeam.value?.name || "智能体";
}

async function reloadTargets() {
  const [nextAgents, nextTeams] = await Promise.all([api.listAgents(), api.listTeams()]);
  agents.value = nextAgents;
  teams.value = nextTeams;
  if (!props.selectedAgentId && nextAgents[0]) emit("select-agent", nextAgents[0].id);
  if (!props.selectedTeamId && nextTeams[0]) emit("select-team", nextTeams[0].id);
}

async function reloadConversations() {
  if (mode.value === "team") {
    if (!teamId.value) {
      conversations.value = [];
      return [];
    }
    const next = await api.listTeamConversations(teamId.value);
    conversations.value = next;
    return next;
  }
  if (!agentId.value) {
    conversations.value = [];
    return [];
  }
  const next = await api.listConversations(agentId.value);
  conversations.value = next;
  return next;
}

onMounted(() => {
  reloadTargets().catch((err) => {
    error.value = err.message;
  });
});

watch(
  [mode, agentId, teamId],
  async () => {
    conversation.value = null;
    liveMembers.value = [];
    try {
      const list = await reloadConversations();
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
  if (!canChat.value) return;
  error.value = "";
  const created =
    mode.value === "team"
      ? await api.createTeamConversation(teamId.value)
      : await api.createConversation(agentId.value);
  await reloadConversations();
  conversation.value = { ...created, messages: [] };
}

function resetPending() {
  pending.value = "";
  pendingSpeaker.value = "";
  pendingTools.value = [];
  pendingCitations.value = [];
}

async function sendMessage() {
  const content = draft.value.trim();
  if (!content || streaming.value || !canChat.value) return;

  error.value = "";
  draft.value = "";
  streaming.value = true;
  resetPending();
  liveMembers.value = [];

  try {
    let active = conversation.value;
    if (!active) {
      active =
        mode.value === "team"
          ? await api.createTeamConversation(teamId.value)
          : await api.createConversation(agentId.value);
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
      onSpeaker: (payload) => {
        pendingSpeaker.value = payload.name || "";
        pending.value = "";
        pendingTools.value = [];
        pendingCitations.value = [];
      },
      onTool: (payload) => {
        pendingTools.value = [...pendingTools.value, payload];
      },
      onCitations: (payload) => {
        pendingCitations.value = payload.items || [];
        if (payload.speakerName) pendingSpeaker.value = payload.speakerName;
      },
      onDelta: (payload) => {
        pending.value += payload.content || "";
      },
      onMemberDone: (payload) => {
        liveMembers.value = [
          ...liveMembers.value,
          {
            id: payload.id,
            role: "assistant",
            content: payload.content,
            speakerName: payload.speakerName,
            tools: payload.tools || [],
            citations: payload.citations || [],
          },
        ];
        resetPending();
      },
      onDone: () => {
        resetPending();
      },
      onError: (payload) => {
        error.value = payload.message || "模型调用失败";
      },
    });

    conversation.value = await api.getConversation(active.id);
    liveMembers.value = [];
    await reloadConversations();
  } catch (err) {
    error.value = err.message;
  } finally {
    streaming.value = false;
    resetPending();
  }
}
</script>

<template>
  <section class="page chat-page">
    <header class="page-header">
      <div>
        <h1>对话</h1>
        <p>可以和单个智能体聊天，也可以让团队按顺序协同回答。工具调用和知识库引用会显示在回复下方。</p>
      </div>
    </header>

    <div class="chat-layout">
      <aside class="card chat-side">
        <label>
          对话对象
          <select :value="mode" @change="emit('select-mode', $event.target.value)">
            <option value="agent">单个智能体</option>
            <option value="team">智能体团队</option>
          </select>
        </label>
        <label v-if="mode === 'agent'">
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
        <label v-else>
          团队
          <select :value="teamId" @change="emit('select-team', $event.target.value)">
            <option value="">请选择</option>
            <option v-for="team in teams" :key="team.id" :value="team.id">
              {{ team.name }}
            </option>
          </select>
        </label>
        <p v-if="mode === 'agent' && currentAgent" class="muted">
          当前模型：{{ currentAgent.modelDisplayName }}
          · 工具：{{ currentAgent.toolsEnabled ? "开" : "关" }}
          · 知识库：{{ currentAgent.knowledgeBaseName || "未绑定" }}
        </p>
        <p v-else-if="mode === 'team' && currentTeam" class="muted">
          成员：{{ currentTeam.members.map((item) => item.name).join(" → ") }}
        </p>
        <button type="button" :disabled="!canChat" @click="newConversation">新对话</button>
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
          <p v-if="messages.length === 0 && liveMembers.length === 0 && !pending" class="muted empty-chat">
            发送一条消息开始对话。
          </p>
          <div
            v-for="message in messages"
            :key="message.id"
            :class="`bubble ${message.role}`"
            :data-role="message.role"
            :data-speaker="message.speakerName || ''"
          >
            <span class="role">{{ speakerLabel(message) }}</span>
            <p>{{ message.content }}</p>
            <div v-if="message.tools?.length" class="trace" data-testid="tool-trace">
              <strong>已调用工具</strong>
              <div v-for="(tool, index) in message.tools" :key="`${message.id}-tool-${index}`" class="trace-item">
                <span>{{ tool.label || tool.name }}（{{ tool.name }}）</span>
                <p v-if="tool.arguments && Object.keys(tool.arguments).length" class="muted">
                  参数：{{ JSON.stringify(tool.arguments) }}
                </p>
                <p>结果：{{ tool.result }}</p>
              </div>
            </div>
            <div v-if="message.citations?.length" class="trace citation" data-testid="citation-trace">
              <strong>引用的知识库段落</strong>
              <div
                v-for="(item, index) in message.citations"
                :key="`${message.id}-cite-${index}`"
                class="trace-item"
              >
                <span>《{{ item.documentTitle }}》</span>
                <p>{{ item.content }}</p>
              </div>
            </div>
          </div>
          <div
            v-for="message in liveMembers"
            :key="`live-${message.id}`"
            class="bubble assistant"
            data-role="assistant"
            :data-speaker="message.speakerName || ''"
          >
            <span class="role">{{ message.speakerName || "智能体" }}</span>
            <p>{{ message.content }}</p>
            <div v-if="message.tools?.length" class="trace">
              <strong>已调用工具</strong>
              <div v-for="(tool, index) in message.tools" :key="`live-tool-${index}`" class="trace-item">
                <span>{{ tool.label || tool.name }}（{{ tool.name }}）</span>
                <p>结果：{{ tool.result }}</p>
              </div>
            </div>
            <div v-if="message.citations?.length" class="trace citation">
              <strong>引用的知识库段落</strong>
              <div v-for="(item, index) in message.citations" :key="`live-cite-${index}`" class="trace-item">
                <span>《{{ item.documentTitle }}》</span>
                <p>{{ item.content }}</p>
              </div>
            </div>
          </div>
          <div
            v-if="pending || pendingTools.length || pendingCitations.length"
            class="bubble assistant"
            data-role="assistant"
          >
            <span class="role">{{ pendingSpeaker || currentAgent?.name || "智能体" }}</span>
            <p v-if="pending">{{ pending }}</p>
            <div v-if="pendingTools.length" class="trace" data-testid="tool-trace">
              <strong>已调用工具</strong>
              <div v-for="(tool, index) in pendingTools" :key="`pending-tool-${index}`" class="trace-item">
                <span>{{ tool.label || tool.name }}（{{ tool.name }}）</span>
                <p>结果：{{ tool.result }}</p>
              </div>
            </div>
            <div v-if="pendingCitations.length" class="trace citation" data-testid="citation-trace">
              <strong>引用的知识库段落</strong>
              <div v-for="(item, index) in pendingCitations" :key="`pending-cite-${index}`" class="trace-item">
                <span>《{{ item.documentTitle }}》</span>
                <p>{{ item.content }}</p>
              </div>
            </div>
          </div>
        </div>
        <p v-if="error" class="error">{{ error }}</p>
        <form class="composer" @submit.prevent="sendMessage">
          <textarea
            name="message"
            rows="3"
            v-model="draft"
            :placeholder="canChat ? '输入消息，按发送开始对话' : '请先创建智能体或团队'"
            :disabled="!canChat || streaming"
          />
          <button type="submit" :disabled="!canChat || streaming || !draft.trim()">
            {{ streaming ? "生成中…" : "发送" }}
          </button>
        </form>
      </div>
    </div>
  </section>
</template>
