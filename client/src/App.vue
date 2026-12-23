<script setup>
import { ref } from "vue";
import ModelsPage from "./pages/ModelsPage.vue";
import AgentsPage from "./pages/AgentsPage.vue";
import KnowledgePage from "./pages/KnowledgePage.vue";
import TeamsPage from "./pages/TeamsPage.vue";
import ChatPage from "./pages/ChatPage.vue";

const page = ref("models");
const chatAgentId = ref("");
const chatTeamId = ref("");
const chatMode = ref("agent");

function openChat(id) {
  chatMode.value = "agent";
  chatAgentId.value = id;
  chatTeamId.value = "";
  page.value = "chat";
}

function openTeamChat(id) {
  chatMode.value = "team";
  chatTeamId.value = id;
  page.value = "chat";
}
</script>

<template>
  <div class="app">
    <aside class="sidebar">
      <div class="brand">
        <span class="logo">智</span>
        <div>
          <strong>智能体平台</strong>
          <p>自配 OpenAI 兼容模型</p>
        </div>
      </div>
      <nav>
        <button
          type="button"
          :class="page === 'models' ? 'nav active' : 'nav'"
          @click="page = 'models'"
        >
          模型配置
        </button>
        <button
          type="button"
          :class="page === 'agents' ? 'nav active' : 'nav'"
          @click="page = 'agents'"
        >
          智能体
        </button>
        <button
          type="button"
          :class="page === 'knowledge' ? 'nav active' : 'nav'"
          @click="page = 'knowledge'"
        >
          知识库
        </button>
        <button
          type="button"
          :class="page === 'teams' ? 'nav active' : 'nav'"
          @click="page = 'teams'"
        >
          智能体团队
        </button>
        <button
          type="button"
          :class="page === 'chat' ? 'nav active' : 'nav'"
          @click="page = 'chat'"
        >
          对话
        </button>
      </nav>
    </aside>
    <main>
      <ModelsPage v-if="page === 'models'" />
      <AgentsPage v-else-if="page === 'agents'" @chat="openChat" />
      <KnowledgePage v-else-if="page === 'knowledge'" />
      <TeamsPage v-else-if="page === 'teams'" @chat="openTeamChat" />
      <ChatPage
        v-else
        :selected-agent-id="chatAgentId"
        :selected-team-id="chatTeamId"
        :selected-mode="chatMode"
        @select-agent="chatAgentId = $event"
        @select-team="chatTeamId = $event"
        @select-mode="chatMode = $event"
      />
    </main>
  </div>
</template>
