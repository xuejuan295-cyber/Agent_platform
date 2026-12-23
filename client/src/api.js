async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, {
    ...options,
    headers,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "请求失败");
  }
  return data;
}

export const api = {
  listModels: () => request("/api/models"),
  createModel: (body) =>
    request("/api/models", { method: "POST", body: JSON.stringify(body) }),
  updateModel: (id, body) =>
    request(`/api/models/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteModel: (id) => request(`/api/models/${id}`, { method: "DELETE" }),

  listAgents: () => request("/api/agents"),
  createAgent: (body) =>
    request("/api/agents", { method: "POST", body: JSON.stringify(body) }),
  updateAgent: (id, body) =>
    request(`/api/agents/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteAgent: (id) => request(`/api/agents/${id}`, { method: "DELETE" }),

  listKnowledgeBases: () => request("/api/knowledge-bases"),
  createKnowledgeBase: (body) =>
    request("/api/knowledge-bases", { method: "POST", body: JSON.stringify(body) }),
  getKnowledgeBase: (id) => request(`/api/knowledge-bases/${id}`),
  updateKnowledgeBase: (id, body) =>
    request(`/api/knowledge-bases/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteKnowledgeBase: (id) =>
    request(`/api/knowledge-bases/${id}`, { method: "DELETE" }),
  pasteDocument: (kbId, body) =>
    request(`/api/knowledge-bases/${kbId}/documents`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadDocument: (kbId, formData) =>
    request(`/api/knowledge-bases/${kbId}/documents/upload`, {
      method: "POST",
      body: formData,
    }),
  deleteDocument: (id) =>
    request(`/api/knowledge-documents/${id}`, { method: "DELETE" }),

  listTeams: () => request("/api/teams"),
  createTeam: (body) =>
    request("/api/teams", { method: "POST", body: JSON.stringify(body) }),
  updateTeam: (id, body) =>
    request(`/api/teams/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteTeam: (id) => request(`/api/teams/${id}`, { method: "DELETE" }),

  listConversations: (agentId) => request(`/api/agents/${agentId}/conversations`),
  createConversation: (agentId) =>
    request(`/api/agents/${agentId}/conversations`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  listTeamConversations: (teamId) => request(`/api/teams/${teamId}/conversations`),
  createTeamConversation: (teamId) =>
    request(`/api/teams/${teamId}/conversations`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getConversation: (id) => request(`/api/conversations/${id}`),
  deleteConversation: (id) =>
    request(`/api/conversations/${id}`, { method: "DELETE" }),
};

export async function streamChat(conversationId, content, handlers) {
  const response = await fetch(`/api/conversations/${conversationId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || "发送失败");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";
    for (const block of chunks) {
      const lines = block.split("\n");
      let event = "message";
      let data = "";
      for (const line of lines) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (!data) continue;
      let parsed = {};
      try {
        parsed = JSON.parse(data);
      } catch {
        parsed = { message: data };
      }
      if (event === "user") handlers.onUser?.(parsed);
      if (event === "delta") handlers.onDelta?.(parsed);
      if (event === "tool") handlers.onTool?.(parsed);
      if (event === "citations") handlers.onCitations?.(parsed);
      if (event === "speaker") handlers.onSpeaker?.(parsed);
      if (event === "member_done") handlers.onMemberDone?.(parsed);
      if (event === "done") handlers.onDone?.(parsed);
      if (event === "error") handlers.onError?.(parsed);
    }
  }
}
