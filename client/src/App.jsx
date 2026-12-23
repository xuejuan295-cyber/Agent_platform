import { useEffect, useMemo, useState } from "react";
import { api, streamChat } from "./api.js";

const emptyModelForm = {
  displayName: "",
  baseUrl: "https://api.openai.com/v1",
  apiKey: "",
  modelId: "",
};

const emptyAgentForm = {
  name: "",
  systemPrompt: "你是一个乐于助人的智能助手。",
  modelConfigId: "",
};

function ModelsPage() {
  const [models, setModels] = useState([]);
  const [form, setForm] = useState(emptyModelForm);
  const [editingId, setEditingId] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function reload() {
    setModels(await api.listModels());
  }

  useEffect(() => {
    reload().catch((err) => setError(err.message));
  }, []);

  function startEdit(model) {
    setEditingId(model.id);
    setForm({
      displayName: model.displayName,
      baseUrl: model.baseUrl,
      apiKey: "",
      modelId: model.modelId,
    });
    setError("");
  }

  function resetForm() {
    setEditingId(null);
    setForm(emptyModelForm);
  }

  async function onSubmit(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      if (editingId) {
        await api.updateModel(editingId, form);
      } else {
        await api.createModel(form);
      }
      resetForm();
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(id) {
    if (!window.confirm("确定删除这个模型配置吗？")) return;
    setError("");
    try {
      await api.deleteModel(id);
      if (editingId === id) resetForm();
      await reload();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <h1>模型配置</h1>
          <p>自行添加 OpenAI 兼容接口。密钥只保存在服务器，不会返回到浏览器。</p>
        </div>
      </header>

      <div className="grid-2">
        <form className="card form" onSubmit={onSubmit}>
          <h2>{editingId ? "编辑模型" : "添加模型"}</h2>
          <label>
            显示名称
            <input
              name="displayName"
              value={form.displayName}
              onChange={(e) => setForm({ ...form, displayName: e.target.value })}
              placeholder="例如：本地模拟模型"
              required
            />
          </label>
          <label>
            接口地址
            <input
              name="baseUrl"
              value={form.baseUrl}
              onChange={(e) => setForm({ ...form, baseUrl: e.target.value })}
              placeholder="https://api.openai.com/v1"
              required
            />
          </label>
          <label>
            API 密钥
            <input
              name="apiKey"
              type="password"
              value={form.apiKey}
              onChange={(e) => setForm({ ...form, apiKey: e.target.value })}
              placeholder={editingId ? "留空则保持原密钥" : "没有密钥可留空"}
              autoComplete="off"
            />
          </label>
          <label>
            模型 ID
            <input
              name="modelId"
              value={form.modelId}
              onChange={(e) => setForm({ ...form, modelId: e.target.value })}
              placeholder="例如：gpt-4o-mini 或 mock-model"
              required
            />
          </label>
          {error ? <p className="error">{error}</p> : null}
          <div className="actions">
            <button type="submit" disabled={saving}>
              {saving ? "保存中…" : editingId ? "保存修改" : "保存模型"}
            </button>
            {editingId ? (
              <button type="button" className="ghost" onClick={resetForm}>
                取消
              </button>
            ) : null}
          </div>
        </form>

        <div className="card">
          <h2>已保存的模型</h2>
          {models.length === 0 ? (
            <p className="muted">还没有模型。先添加一个 OpenAI 兼容接口。</p>
          ) : (
            <ul className="list">
              {models.map((model) => (
                <li key={model.id} className="list-item" data-testid="saved-model">
                  <div>
                    <strong>{model.displayName}</strong>
                    <p className="muted">
                      {model.modelId} · {model.baseUrl}
                    </p>
                    <p className="muted">
                      密钥：{model.apiKeySet ? "已保存在服务器" : "未设置"}
                    </p>
                  </div>
                  <div className="row-actions">
                    <button type="button" className="ghost" onClick={() => startEdit(model)}>
                      编辑
                    </button>
                    <button type="button" className="danger" onClick={() => onDelete(model.id)}>
                      删除
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}

function AgentsPage({ onChat }) {
  const [models, setModels] = useState([]);
  const [agents, setAgents] = useState([]);
  const [form, setForm] = useState(emptyAgentForm);
  const [editingId, setEditingId] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function reload() {
    const [nextModels, nextAgents] = await Promise.all([
      api.listModels(),
      api.listAgents(),
    ]);
    setModels(nextModels);
    setAgents(nextAgents);
    setForm((current) => ({
      ...current,
      modelConfigId: current.modelConfigId || nextModels[0]?.id || "",
    }));
  }

  useEffect(() => {
    reload().catch((err) => setError(err.message));
  }, []);

  function startEdit(agent) {
    setEditingId(agent.id);
    setForm({
      name: agent.name,
      systemPrompt: agent.systemPrompt,
      modelConfigId: agent.modelConfigId,
    });
    setError("");
  }

  function resetForm() {
    setEditingId(null);
    setForm({
      ...emptyAgentForm,
      modelConfigId: models[0]?.id || "",
    });
  }

  async function onSubmit(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      if (editingId) {
        await api.updateAgent(editingId, form);
      } else {
        await api.createAgent(form);
      }
      resetForm();
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(id) {
    if (!window.confirm("删除智能体会同时删除它的对话，确定继续吗？")) return;
    setError("");
    try {
      await api.deleteAgent(id);
      if (editingId === id) resetForm();
      await reload();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <h1>智能体</h1>
          <p>为每个智能体设置名称、系统提示词，并选择一个已配置的模型。</p>
        </div>
      </header>

      <div className="grid-2">
        <form className="card form" onSubmit={onSubmit}>
          <h2>{editingId ? "编辑智能体" : "创建智能体"}</h2>
          <label>
            名称
            <input
              name="agentName"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="例如：客服助手"
              required
            />
          </label>
          <label>
            使用模型
            <select
              name="modelConfigId"
              value={form.modelConfigId}
              onChange={(e) => setForm({ ...form, modelConfigId: e.target.value })}
              required
            >
              <option value="">请选择模型</option>
              {models.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.displayName}（{model.modelId}）
                </option>
              ))}
            </select>
          </label>
          <label>
            系统提示词
            <textarea
              name="systemPrompt"
              rows={8}
              value={form.systemPrompt}
              onChange={(e) => setForm({ ...form, systemPrompt: e.target.value })}
              placeholder="描述这个智能体的角色和行为"
            />
          </label>
          {error ? <p className="error">{error}</p> : null}
          <div className="actions">
            <button type="submit" disabled={saving || models.length === 0}>
              {saving ? "保存中…" : editingId ? "保存修改" : "创建智能体"}
            </button>
            {editingId ? (
              <button type="button" className="ghost" onClick={resetForm}>
                取消
              </button>
            ) : null}
          </div>
          {models.length === 0 ? (
            <p className="muted">请先在「模型配置」里添加一个模型。</p>
          ) : null}
        </form>

        <div className="card">
          <h2>已创建的智能体</h2>
          {agents.length === 0 ? (
            <p className="muted">还没有智能体。</p>
          ) : (
            <ul className="list">
              {agents.map((agent) => (
                <li key={agent.id} className="list-item">
                  <div>
                    <strong>{agent.name}</strong>
                    <p className="muted">模型：{agent.modelDisplayName}</p>
                    <p className="muted clamp">{agent.systemPrompt || "未设置系统提示词"}</p>
                  </div>
                  <div className="row-actions">
                    <button type="button" onClick={() => onChat(agent.id)}>
                      对话
                    </button>
                    <button type="button" className="ghost" onClick={() => startEdit(agent)}>
                      编辑
                    </button>
                    <button type="button" className="danger" onClick={() => onDelete(agent.id)}>
                      删除
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}

function ChatPage({ selectedAgentId, onSelectAgent }) {
  const [agents, setAgents] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [conversation, setConversation] = useState(null);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState("");

  const agentId = selectedAgentId || agents[0]?.id || "";
  const currentAgent = useMemo(
    () => agents.find((item) => item.id === agentId) || null,
    [agents, agentId],
  );

  async function reloadAgents() {
    const next = await api.listAgents();
    setAgents(next);
    if (!selectedAgentId && next[0]) onSelectAgent(next[0].id);
  }

  async function reloadConversations(nextAgentId) {
    if (!nextAgentId) {
      setConversations([]);
      return [];
    }
    const next = await api.listConversations(nextAgentId);
    setConversations(next);
    return next;
  }

  useEffect(() => {
    reloadAgents().catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!agentId) return;
    setConversation(null);
    reloadConversations(agentId)
      .then(async (list) => {
        if (list[0]) {
          setConversation(await api.getConversation(list[0].id));
        }
      })
      .catch((err) => setError(err.message));
  }, [agentId]);

  async function openConversation(id) {
    setError("");
    setConversation(await api.getConversation(id));
  }

  async function newConversation() {
    if (!agentId) return;
    setError("");
    const created = await api.createConversation(agentId);
    await reloadConversations(agentId);
    setConversation({ ...created, messages: [] });
  }

  async function sendMessage(event) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || streaming || !agentId) return;

    setError("");
    setDraft("");
    setStreaming(true);
    setPending("");

    try {
      let active = conversation;
      if (!active) {
        active = await api.createConversation(agentId);
        active = { ...active, messages: [] };
        setConversation(active);
      }

      await streamChat(active.id, content, {
        onUser: (payload) => {
          setConversation((current) => ({
            ...(current || active),
            title: payload.title || current?.title,
            messages: [
              ...((current || active).messages || []),
              { id: payload.id, role: "user", content: payload.content },
            ],
          }));
        },
        onDelta: (payload) => {
          setPending((text) => text + (payload.content || ""));
        },
        onDone: () => {
          setPending("");
        },
        onError: (payload) => {
          setError(payload.message || "模型调用失败");
        },
      });

      const refreshed = await api.getConversation(active.id);
      setConversation(refreshed);
      await reloadConversations(agentId);
    } catch (err) {
      setError(err.message);
    } finally {
      setStreaming(false);
      setPending("");
    }
  }

  const messages = conversation?.messages || [];

  return (
    <section className="page chat-page">
      <header className="page-header">
        <div>
          <h1>对话</h1>
          <p>选择智能体后发送消息。若接口支持流式输出，回复会逐步显示。</p>
        </div>
      </header>

      <div className="chat-layout">
        <aside className="card chat-side">
          <label>
            智能体
            <select
              value={agentId}
              onChange={(e) => onSelectAgent(e.target.value)}
            >
              <option value="">请选择</option>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </label>
          {currentAgent ? (
            <p className="muted">当前模型：{currentAgent.modelDisplayName}</p>
          ) : null}
          <button type="button" onClick={newConversation} disabled={!agentId}>
            新对话
          </button>
          <ul className="list compact">
            {conversations.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className={
                    conversation?.id === item.id ? "conv active" : "conv"
                  }
                  onClick={() => openConversation(item.id)}
                >
                  {item.title}
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <div className="card chat-main">
          <div className="messages" data-testid="chat-messages">
            {messages.length === 0 && !pending ? (
              <p className="muted empty-chat">发送一条消息开始对话。</p>
            ) : null}
            {messages.map((message) => (
              <div
                key={message.id}
                className={`bubble ${message.role}`}
                data-role={message.role}
              >
                <span className="role">
                  {message.role === "user" ? "我" : currentAgent?.name || "智能体"}
                </span>
                <p>{message.content}</p>
              </div>
            ))}
            {pending ? (
              <div className="bubble assistant" data-role="assistant">
                <span className="role">{currentAgent?.name || "智能体"}</span>
                <p>{pending}</p>
              </div>
            ) : null}
          </div>
          {error ? <p className="error">{error}</p> : null}
          <form className="composer" onSubmit={sendMessage}>
            <textarea
              name="message"
              rows={3}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={agentId ? "输入消息，按发送开始对话" : "请先创建智能体"}
              disabled={!agentId || streaming}
            />
            <button type="submit" disabled={!agentId || streaming || !draft.trim()}>
              {streaming ? "生成中…" : "发送"}
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}

export default function App() {
  const [page, setPage] = useState("models");
  const [chatAgentId, setChatAgentId] = useState("");

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">智</span>
          <div>
            <strong>智能体平台</strong>
            <p>自配 OpenAI 兼容模型</p>
          </div>
        </div>
        <nav>
          <button
            type="button"
            className={page === "models" ? "nav active" : "nav"}
            onClick={() => setPage("models")}
          >
            模型配置
          </button>
          <button
            type="button"
            className={page === "agents" ? "nav active" : "nav"}
            onClick={() => setPage("agents")}
          >
            智能体
          </button>
          <button
            type="button"
            className={page === "chat" ? "nav active" : "nav"}
            onClick={() => setPage("chat")}
          >
            对话
          </button>
        </nav>
      </aside>
      <main>
        {page === "models" ? <ModelsPage /> : null}
        {page === "agents" ? (
          <AgentsPage
            onChat={(id) => {
              setChatAgentId(id);
              setPage("chat");
            }}
          />
        ) : null}
        {page === "chat" ? (
          <ChatPage selectedAgentId={chatAgentId} onSelectAgent={setChatAgentId} />
        ) : null}
      </main>
    </div>
  );
}
