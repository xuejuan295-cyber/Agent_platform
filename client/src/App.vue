<script setup>
import { ref } from "vue";
import ModelsPage from "./pages/ModelsPage.vue";
import AgentsPage from "./pages/AgentsPage.vue";
import ChatPage from "./pages/ChatPage.vue";

const page = ref("models");
const chatAgentId = ref("");

function openChat(id) {
  chatAgentId.value = id;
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
      <ChatPage
        v-else
        :selected-agent-id="chatAgentId"
        @select-agent="chatAgentId = $event"
      />
    </main>
  </div>
</template>
