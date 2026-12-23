/**
 * OpenAI-compatible chat completions client.
 * Never log request headers or bodies that may contain API keys.
 */

export function chatCompletionsUrl(baseUrl) {
  const trimmed = String(baseUrl || "").trim().replace(/\/+$/, "");
  if (!trimmed) {
    throw new Error("接口地址不能为空");
  }
  return `${trimmed}/chat/completions`;
}

function sanitizeError(status, bodyText) {
  let message = `模型接口返回 ${status}`;
  try {
    const parsed = JSON.parse(bodyText);
    const detail =
      parsed?.error?.message ||
      parsed?.message ||
      parsed?.error ||
      null;
    if (typeof detail === "string" && detail.trim()) {
      message = detail.trim();
    }
  } catch {
    if (bodyText && bodyText.length < 240 && !/sk-|api[_-]?key|bearer/i.test(bodyText)) {
      message = bodyText.trim();
    }
  }
  return message;
}

export async function createChatCompletion({
  baseUrl,
  apiKey,
  modelId,
  messages,
  stream,
  signal,
}) {
  const url = chatCompletionsUrl(baseUrl);
  const headers = {
    "Content-Type": "application/json",
  };
  if (apiKey) {
    headers.Authorization = `Bearer ${apiKey}`;
  }

  const response = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify({
      model: modelId,
      messages,
      stream: Boolean(stream),
    }),
    signal,
  });

  if (!response.ok) {
    const text = await response.text();
    const error = new Error(sanitizeError(response.status, text));
    error.status = response.status;
    throw error;
  }

  return response;
}

export async function* iterateSse(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n");
    buffer = parts.pop() ?? "";
    for (const rawLine of parts) {
      const line = rawLine.trim();
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data || data === "[DONE]") continue;
      try {
        yield JSON.parse(data);
      } catch {
        // Ignore malformed chunks from a compatible endpoint.
      }
    }
  }
}

export function extractDelta(chunk) {
  const choice = chunk?.choices?.[0];
  if (!choice) return "";
  if (typeof choice.delta?.content === "string") return choice.delta.content;
  if (typeof choice.message?.content === "string") return choice.message.content;
  if (typeof choice.text === "string") return choice.text;
  return "";
}

export function extractFullContent(payload) {
  const choice = payload?.choices?.[0];
  if (!choice) return "";
  if (typeof choice.message?.content === "string") return choice.message.content;
  if (typeof choice.text === "string") return choice.text;
  return "";
}
