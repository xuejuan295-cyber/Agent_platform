"""OpenAI-compatible chat completions client.

Never log request headers or bodies that may contain API keys.
"""

from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator

import httpx

_SENSITIVE = re.compile(r"sk-|api[_-]?key|bearer", re.IGNORECASE)


def chat_completions_url(base_url: str) -> str:
    trimmed = str(base_url or "").strip().rstrip("/")
    if not trimmed:
        raise ValueError("接口地址不能为空")
    return f"{trimmed}/chat/completions"


def sanitize_error(status: int, body_text: str) -> str:
    message = f"模型接口返回 {status}"
    try:
        parsed = json.loads(body_text)
        detail = None
        if isinstance(parsed, dict):
            error = parsed.get("error")
            if isinstance(error, dict):
                detail = error.get("message")
            elif isinstance(error, str):
                detail = error
            if not detail:
                detail = parsed.get("message")
        if isinstance(detail, str) and detail.strip():
            message = detail.strip()
    except (TypeError, ValueError, json.JSONDecodeError):
        if body_text and len(body_text) < 240 and not _SENSITIVE.search(body_text):
            message = body_text.strip()
    return message


async def create_chat_completion(
    *,
    base_url: str,
    api_key: str,
    model_id: str,
    messages: list[dict[str, Any]],
    stream: bool,
    client: httpx.AsyncClient,
    tools: list[dict[str, Any]] | None = None,
) -> httpx.Response:
    url = chat_completions_url(base_url)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "stream": bool(stream),
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    request = client.build_request(
        "POST",
        url,
        headers=headers,
        json=payload,
    )
    response = await client.send(request, stream=True)
    if response.status_code >= 400:
        body = (await response.aread()).decode("utf-8", errors="replace")
        await response.aclose()
        error = RuntimeError(sanitize_error(response.status_code, body))
        error.status = response.status_code  # type: ignore[attr-defined]
        raise error
    return response


async def iterate_sse(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    buffer = ""
    async for chunk in response.aiter_text():
        buffer += chunk
        parts = buffer.split("\n")
        buffer = parts.pop() if parts else ""
        for raw_line in parts:
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            if not data:
                continue
            try:
                parsed = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                yield parsed


def extract_delta(chunk: dict[str, Any]) -> str:
    choices = chunk.get("choices") or []
    if not choices:
        return ""
    choice = choices[0] or {}
    delta = choice.get("delta") or {}
    if isinstance(delta.get("content"), str):
        return delta["content"]
    message = choice.get("message") or {}
    if isinstance(message.get("content"), str):
        return message["content"]
    if isinstance(choice.get("text"), str):
        return choice["text"]
    return ""


def extract_full_content(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices:
        return ""
    choice = choices[0] or {}
    message = choice.get("message") or {}
    if isinstance(message.get("content"), str):
        return message["content"]
    if isinstance(choice.get("text"), str):
        return choice["text"]
    return ""


def extract_tool_calls(payload: dict[str, Any]) -> list[dict[str, Any]]:
    choices = payload.get("choices") or []
    if not choices:
        return []
    choice = choices[0] or {}
    message = choice.get("message") or {}
    raw_calls = message.get("tool_calls")
    if not isinstance(raw_calls, list):
        raw_calls = (choice.get("delta") or {}).get("tool_calls")
    if not isinstance(raw_calls, list):
        return []
    calls: list[dict[str, Any]] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = str(function.get("name") or item.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments") if "arguments" in function else item.get("arguments")
        parsed_args: dict[str, Any] = {}
        if isinstance(arguments, dict):
            parsed_args = arguments
        elif isinstance(arguments, str) and arguments.strip():
            try:
                loaded = json.loads(arguments)
                if isinstance(loaded, dict):
                    parsed_args = loaded
            except json.JSONDecodeError:
                parsed_args = {}
        calls.append(
            {
                "id": str(item.get("id") or f"call_{len(calls)+1}"),
                "name": name,
                "arguments": parsed_args,
                "rawArguments": arguments if isinstance(arguments, str) else json.dumps(parsed_args, ensure_ascii=False),
            }
        )
    return calls
