import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("MOCK_PORT") or 8787)

_MATH_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*([+\-*/%])\s*(-?\d+(?:\.\d+)?)"
)
_TIME_RE = re.compile(r"几点|时间|日期|time|date|现在", re.IGNORECASE)
_CALC_RE = re.compile(r"计算|算一下|等于|calculate|plus|加|减|乘|除", re.IGNORECASE)
_STATS_RE = re.compile(r"统计|字数|字符|text[_\s-]?stats", re.IGNORECASE)


def message_text(item) -> str:
    if not isinstance(item, dict):
        return ""
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return ""


def last_user_text(messages) -> str:
    if not isinstance(messages, list):
        return ""
    for item in reversed(messages):
        if isinstance(item, dict) and item.get("role") == "user":
            return message_text(item)
    return ""


def joined_context(messages) -> str:
    if not isinstance(messages, list):
        return ""
    return "\n".join(message_text(item) for item in messages if isinstance(item, dict))


def agent_name_from(messages) -> str:
    context = joined_context(messages)
    match = re.search(r"【智能体】\s*([^\n]+)", context)
    if match:
        return match.group(1).strip()
    return ""


def knowledge_source(messages) -> str:
    if not isinstance(messages, list):
        return ""
    for item in messages:
        if isinstance(item, dict) and item.get("role") == "system":
            text = message_text(item)
            if "【知识库检索】" in text:
                return text
    return ""


def knowledge_passages(messages) -> list[tuple[str, str]]:
    context = knowledge_source(messages)
    if "【知识库检索】" not in context:
        return []
    passages: list[tuple[str, str]] = []
    blocks = re.split(r"资料\d+｜", context)
    for block in blocks[1:]:
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if not lines:
            continue
        title = lines[0]
        body_lines = []
        for line in lines[1:]:
            if line.startswith("【") or line.startswith("资料") or line.startswith("你可以使用"):
                break
            body_lines.append(line)
        body = " ".join(body_lines).strip()
        if body:
            passages.append((title, body))
    return passages


def tool_names(tools) -> set[str]:
    names: set[str] = set()
    if not isinstance(tools, list):
        return names
    for item in tools:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else item
        name = str(function.get("name") or "").strip()
        if name:
            names.add(name)
    return names


def last_tool_result(messages) -> str:
    if not isinstance(messages, list):
        return ""
    for item in reversed(messages):
        if isinstance(item, dict) and item.get("role") == "tool":
            return message_text(item)
        if isinstance(item, dict) and item.get("role") == "user":
            break
    return ""


def choose_tool_call(messages, tools) -> dict | None:
    names = tool_names(tools)
    if not names:
        return None
    if isinstance(messages, list) and messages:
        last = messages[-1]
        if isinstance(last, dict) and last.get("role") == "tool":
            return None
    user_text = last_user_text(messages).strip()
    if "get_current_time" in names and _TIME_RE.search(user_text):
        return {"name": "get_current_time", "arguments": {}}
    if "calculate" in names and (_CALC_RE.search(user_text) or _MATH_RE.search(user_text)):
        match = _MATH_RE.search(user_text)
        expression = match.group(0) if match else "1+1"
        return {"name": "calculate", "arguments": {"expression": expression}}
    if "text_stats" in names and _STATS_RE.search(user_text):
        return {"name": "text_stats", "arguments": {"text": user_text}}
    return None


def reply_for(messages, model: str) -> str:
    agent = agent_name_from(messages)
    prefix = f"【{agent}】" if agent else ""
    tool_result = last_tool_result(messages)
    if tool_result:
        return f"{prefix}这是本地模拟模型「{model or 'mock'}」根据工具结果给出的回答：{tool_result}"

    passages = knowledge_passages(messages)
    user_text = last_user_text(messages).strip() or "你好"
    if passages:
        title, body = passages[0]
        return (
            f"{prefix}这是本地模拟模型「{model or 'mock'}」的回复。"
            f"根据知识库《{title}》中的段落：「{body}」。"
            f"针对问题「{user_text}」，以上资料可作为依据。"
        )

    if agent:
        return (
            f"{prefix}这是本地模拟模型「{model or 'mock'}」的回复。"
            f"我是团队成员「{agent}」，已收到：{user_text}"
        )
    return f"这是本地模拟模型「{model or 'mock'}」的回复。我已收到：{user_text}"


def tool_call_payload(call: dict, completion_id: str, model: str) -> dict:
    arguments = call.get("arguments") or {}
    return {
        "id": completion_id,
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call_mock_{int(time.time() * 1000)}",
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(arguments, ensure_ascii=False),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
    }


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Avoid logging Authorization headers or request bodies.
        return

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/v1/models", "/models"):
            self._send_json(200, {"object": "list", "data": [{"id": "mock-model", "object": "model"}]})
            return
        if path == "/health":
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": {"message": "Not found"}})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/v1/chat/completions", "/chat/completions"):
            self._send_json(404, {"error": {"message": "Not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            self._send_json(400, {"error": {"message": "Invalid JSON"}})
            return
        if not isinstance(payload, dict):
            payload = {}

        model = payload.get("model") or "mock-model"
        messages = payload.get("messages")
        tools = payload.get("tools")
        completion_id = f"chatcmpl-mock-{int(time.time() * 1000)}"
        tool_call = choose_tool_call(messages, tools)

        if tool_call:
            tool_payload = tool_call_payload(tool_call, completion_id, model)
            if payload.get("stream"):
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self._cors()
                self.end_headers()
                chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "choices": [
                        {
                            "index": 0,
                            "delta": tool_payload["choices"][0]["message"],
                            "finish_reason": "tool_calls",
                        }
                    ],
                }
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            self._send_json(200, tool_payload)
            return

        content = reply_for(messages, model)

        if payload.get("stream"):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._cors()
            self.end_headers()

            def write_chunk(data: dict):
                line = f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
                self.wfile.write(line)
                self.wfile.flush()

            write_chunk(
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "choices": [
                        {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
                    ],
                }
            )
            for char in content:
                write_chunk(
                    {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "choices": [
                            {"index": 0, "delta": {"content": char}, "finish_reason": None}
                        ],
                    }
                )
                time.sleep(0.008)
            write_chunk(
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
            )
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self._send_json(
            200,
            {
                "id": completion_id,
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
            },
        )


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), MockHandler)
    print(f"本地 OpenAI 兼容模拟服务已启动：http://127.0.0.1:{PORT}/v1", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
