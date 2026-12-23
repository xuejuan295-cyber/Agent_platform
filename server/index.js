import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import express from "express";
import {
  db,
  newId,
  nowIso,
  publicAgent,
  publicConversation,
  publicMessage,
  publicModel,
} from "./db.js";
import {
  createChatCompletion,
  extractDelta,
  extractFullContent,
  iterateSse,
} from "./openai.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT || 3000);
const distDir = path.resolve(__dirname, "../dist");

const app = express();
app.disable("x-powered-by");
app.use(express.json({ limit: "1mb" }));

function httpError(status, message) {
  const error = new Error(message);
  error.status = status;
  return error;
}

function requireText(value, label, { allowEmpty = false, max = 4000 } = {}) {
  if (typeof value !== "string") {
    throw httpError(400, `${label}格式不正确`);
  }
  const trimmed = value.trim();
  if (!allowEmpty && !trimmed) {
    throw httpError(400, `${label}不能为空`);
  }
  if (trimmed.length > max) {
    throw httpError(400, `${label}过长`);
  }
  return trimmed;
}

function getModelRow(id) {
  return db.prepare("SELECT * FROM model_configs WHERE id = ?").get(id);
}

function getAgentRow(id) {
  return db
    .prepare(
      `SELECT agents.*, model_configs.display_name AS model_display_name
       FROM agents
       JOIN model_configs ON model_configs.id = agents.model_config_id
       WHERE agents.id = ?`,
    )
    .get(id);
}

function getConversationRow(id) {
  return db.prepare("SELECT * FROM conversations WHERE id = ?").get(id);
}

app.get("/api/health", (_req, res) => {
  res.json({ ok: true });
});

app.get("/api/models", (_req, res) => {
  const rows = db
    .prepare("SELECT * FROM model_configs ORDER BY updated_at DESC")
    .all();
  res.json(rows.map(publicModel));
});

app.post("/api/models", (req, res, next) => {
  try {
    const displayName = requireText(req.body?.displayName, "显示名称", { max: 80 });
    const baseUrl = requireText(req.body?.baseUrl, "接口地址", { max: 500 });
    const modelId = requireText(req.body?.modelId, "模型 ID", { max: 120 });
    const apiKey = requireText(req.body?.apiKey ?? "", "API 密钥", {
      allowEmpty: true,
      max: 500,
    });
    const id = newId();
    const ts = nowIso();
    db.prepare(
      `INSERT INTO model_configs (id, display_name, base_url, api_key, model_id, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
    ).run(id, displayName, baseUrl, apiKey, modelId, ts, ts);
    res.status(201).json(publicModel(getModelRow(id)));
  } catch (error) {
    next(error);
  }
});

app.put("/api/models/:id", (req, res, next) => {
  try {
    const existing = getModelRow(req.params.id);
    if (!existing) throw httpError(404, "模型配置不存在");
    const displayName = requireText(req.body?.displayName, "显示名称", { max: 80 });
    const baseUrl = requireText(req.body?.baseUrl, "接口地址", { max: 500 });
    const modelId = requireText(req.body?.modelId, "模型 ID", { max: 120 });
    const incomingKey = req.body?.apiKey;
    let apiKey = existing.api_key;
    if (typeof incomingKey === "string" && incomingKey.trim()) {
      apiKey = incomingKey.trim();
      if (apiKey.length > 500) throw httpError(400, "API 密钥过长");
    }
    db.prepare(
      `UPDATE model_configs
       SET display_name = ?, base_url = ?, api_key = ?, model_id = ?, updated_at = ?
       WHERE id = ?`,
    ).run(displayName, baseUrl, apiKey, modelId, nowIso(), existing.id);
    res.json(publicModel(getModelRow(existing.id)));
  } catch (error) {
    next(error);
  }
});

app.delete("/api/models/:id", (req, res, next) => {
  try {
    const existing = getModelRow(req.params.id);
    if (!existing) throw httpError(404, "模型配置不存在");
    const used = db
      .prepare("SELECT COUNT(*) AS count FROM agents WHERE model_config_id = ?")
      .get(existing.id);
    if (used.count > 0) {
      throw httpError(409, "仍有智能体使用该模型，请先更换或删除这些智能体");
    }
    db.prepare("DELETE FROM model_configs WHERE id = ?").run(existing.id);
    res.json({ ok: true });
  } catch (error) {
    next(error);
  }
});

app.get("/api/agents", (_req, res) => {
  const rows = db
    .prepare(
      `SELECT agents.*, model_configs.display_name AS model_display_name
       FROM agents
       JOIN model_configs ON model_configs.id = agents.model_config_id
       ORDER BY agents.updated_at DESC`,
    )
    .all();
  res.json(rows.map(publicAgent));
});

app.post("/api/agents", (req, res, next) => {
  try {
    const name = requireText(req.body?.name, "名称", { max: 80 });
    const systemPrompt = requireText(req.body?.systemPrompt ?? "", "系统提示词", {
      allowEmpty: true,
      max: 8000,
    });
    const modelConfigId = requireText(req.body?.modelConfigId, "模型", { max: 80 });
    if (!getModelRow(modelConfigId)) throw httpError(400, "所选模型不存在");
    const id = newId();
    const ts = nowIso();
    db.prepare(
      `INSERT INTO agents (id, name, system_prompt, model_config_id, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?)`,
    ).run(id, name, systemPrompt, modelConfigId, ts, ts);
    res.status(201).json(publicAgent(getAgentRow(id)));
  } catch (error) {
    next(error);
  }
});

app.put("/api/agents/:id", (req, res, next) => {
  try {
    const existing = getAgentRow(req.params.id);
    if (!existing) throw httpError(404, "智能体不存在");
    const name = requireText(req.body?.name, "名称", { max: 80 });
    const systemPrompt = requireText(req.body?.systemPrompt ?? "", "系统提示词", {
      allowEmpty: true,
      max: 8000,
    });
    const modelConfigId = requireText(req.body?.modelConfigId, "模型", { max: 80 });
    if (!getModelRow(modelConfigId)) throw httpError(400, "所选模型不存在");
    db.prepare(
      `UPDATE agents
       SET name = ?, system_prompt = ?, model_config_id = ?, updated_at = ?
       WHERE id = ?`,
    ).run(name, systemPrompt, modelConfigId, nowIso(), existing.id);
    res.json(publicAgent(getAgentRow(existing.id)));
  } catch (error) {
    next(error);
  }
});

app.delete("/api/agents/:id", (req, res, next) => {
  try {
    const existing = getAgentRow(req.params.id);
    if (!existing) throw httpError(404, "智能体不存在");
    db.prepare("DELETE FROM conversations WHERE agent_id = ?").run(existing.id);
    db.prepare("DELETE FROM agents WHERE id = ?").run(existing.id);
    res.json({ ok: true });
  } catch (error) {
    next(error);
  }
});

app.get("/api/agents/:id/conversations", (req, res, next) => {
  try {
    if (!getAgentRow(req.params.id)) throw httpError(404, "智能体不存在");
    const rows = db
      .prepare(
        "SELECT * FROM conversations WHERE agent_id = ? ORDER BY updated_at DESC",
      )
      .all(req.params.id);
    res.json(rows.map(publicConversation));
  } catch (error) {
    next(error);
  }
});

app.post("/api/agents/:id/conversations", (req, res, next) => {
  try {
    const agent = getAgentRow(req.params.id);
    if (!agent) throw httpError(404, "智能体不存在");
    const title =
      typeof req.body?.title === "string" && req.body.title.trim()
        ? req.body.title.trim().slice(0, 80)
        : "新对话";
    const id = newId();
    const ts = nowIso();
    db.prepare(
      `INSERT INTO conversations (id, agent_id, title, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?)`,
    ).run(id, agent.id, title, ts, ts);
    res.status(201).json(publicConversation(getConversationRow(id)));
  } catch (error) {
    next(error);
  }
});

app.get("/api/conversations/:id", (req, res, next) => {
  try {
    const conversation = getConversationRow(req.params.id);
    if (!conversation) throw httpError(404, "对话不存在");
    const messages = db
      .prepare(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
      )
      .all(conversation.id);
    res.json({
      ...publicConversation(conversation),
      messages: messages.map(publicMessage),
    });
  } catch (error) {
    next(error);
  }
});

app.delete("/api/conversations/:id", (req, res, next) => {
  try {
    const conversation = getConversationRow(req.params.id);
    if (!conversation) throw httpError(404, "对话不存在");
    db.prepare("DELETE FROM messages WHERE conversation_id = ?").run(conversation.id);
    db.prepare("DELETE FROM conversations WHERE id = ?").run(conversation.id);
    res.json({ ok: true });
  } catch (error) {
    next(error);
  }
});

function writeSse(res, event, data) {
  res.write(`event: ${event}\n`);
  res.write(`data: ${JSON.stringify(data)}\n\n`);
}

app.post("/api/conversations/:id/chat", async (req, res, next) => {
  const conversation = getConversationRow(req.params.id);
  if (!conversation) {
    next(httpError(404, "对话不存在"));
    return;
  }

  let content;
  try {
    content = requireText(req.body?.content, "消息", { max: 8000 });
  } catch (error) {
    next(error);
    return;
  }

  const agent = getAgentRow(conversation.agent_id);
  const model = agent ? getModelRow(agent.model_config_id) : null;
  if (!agent || !model) {
    next(httpError(400, "智能体或模型配置缺失"));
    return;
  }

  const userMessageId = newId();
  const ts = nowIso();
  db.prepare(
    `INSERT INTO messages (id, conversation_id, role, content, created_at)
     VALUES (?, ?, 'user', ?, ?)`,
  ).run(userMessageId, conversation.id, content, ts);

  const title =
    conversation.title === "新对话"
      ? content.slice(0, 24)
      : conversation.title;
  db.prepare(
    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
  ).run(title, ts, conversation.id);

  const history = db
    .prepare(
      "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
    )
    .all(conversation.id);

  const messages = [];
  if (agent.system_prompt) {
    messages.push({ role: "system", content: agent.system_prompt });
  }
  for (const item of history) {
    messages.push({ role: item.role, content: item.content });
  }

  res.status(200);
  res.setHeader("Content-Type", "text/event-stream; charset=utf-8");
  res.setHeader("Cache-Control", "no-cache, no-transform");
  res.setHeader("Connection", "keep-alive");
  res.flushHeaders?.();

  writeSse(res, "user", {
    id: userMessageId,
    role: "user",
    content,
    title,
  });

  const abort = new AbortController();
  res.on("close", () => {
    if (!res.writableEnded) abort.abort();
  });

  let assistantText = "";
  try {
    let streamed = false;
    try {
      const response = await createChatCompletion({
        baseUrl: model.base_url,
        apiKey: model.api_key,
        modelId: model.model_id,
        messages,
        stream: true,
        signal: abort.signal,
      });
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("text/event-stream") || response.body) {
        streamed = true;
        for await (const chunk of iterateSse(response)) {
          const delta = extractDelta(chunk);
          if (!delta) continue;
          assistantText += delta;
          writeSse(res, "delta", { content: delta });
        }
      }
    } catch (streamError) {
      if (abort.signal.aborted) throw streamError;
      streamed = false;
    }

    if (!streamed || !assistantText) {
      const response = await createChatCompletion({
        baseUrl: model.base_url,
        apiKey: model.api_key,
        modelId: model.model_id,
        messages,
        stream: false,
        signal: abort.signal,
      });
      const payload = await response.json();
      assistantText = extractFullContent(payload);
      if (assistantText) {
        writeSse(res, "delta", { content: assistantText });
      }
    }

    if (!assistantText) {
      throw new Error("模型没有返回内容");
    }

    const assistantId = newId();
    db.prepare(
      `INSERT INTO messages (id, conversation_id, role, content, created_at)
       VALUES (?, ?, 'assistant', ?, ?)`,
    ).run(assistantId, conversation.id, assistantText, nowIso());
    db.prepare("UPDATE conversations SET updated_at = ? WHERE id = ?").run(
      nowIso(),
      conversation.id,
    );
    writeSse(res, "done", { id: assistantId, content: assistantText });
    res.end();
  } catch (error) {
    if (!abort.signal.aborted) {
      const message =
        error?.name === "AbortError"
          ? "请求已取消"
          : error?.message || "调用模型失败";
      writeSse(res, "error", { message });
      res.end();
    }
  }
});

if (fs.existsSync(distDir)) {
  app.use(express.static(distDir));
  app.use((req, res, next) => {
    if (req.method !== "GET" || req.path.startsWith("/api/")) {
      next();
      return;
    }
    res.sendFile(path.join(distDir, "index.html"));
  });
}

app.use((error, _req, res, _next) => {
  const status = error.status || 500;
  const message =
    status >= 500 ? "服务器内部错误" : error.message || "请求失败";
  if (status >= 500) {
    console.error("server error", error.message);
  }
  res.status(status).json({ error: message });
});

app.listen(PORT, "0.0.0.0", () => {
  console.log(`智能体平台已启动：http://127.0.0.1:${PORT}`);
});
