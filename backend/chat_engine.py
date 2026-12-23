"""Run one chat turn: optional knowledge retrieval, tool calls, and team turns."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Callable

import httpx

from backend import db
from backend.openai_client import (
    create_chat_completion,
    extract_delta,
    extract_full_content,
    extract_tool_calls,
    iterate_sse,
)
from backend.rag import format_knowledge_block, retrieve
from backend.tools import openai_tools, run_tool, tool_label

MAX_TOOL_ROUNDS = 4
WriteSse = Callable[[str, dict[str, Any]], str]


def _row_get(row, key: str, default=None):
    if row is None:
        return default
    if key in row.keys():
        return row[key]
    return default


def load_agent(agent_id: str):
    return db.query_one(
        """
        SELECT agents.*, model_configs.display_name AS model_display_name,
               model_configs.base_url, model_configs.api_key, model_configs.model_id,
               knowledge_bases.name AS knowledge_base_name
        FROM agents
        JOIN model_configs ON model_configs.id = agents.model_config_id
        LEFT JOIN knowledge_bases ON knowledge_bases.id = agents.knowledge_base_id
        WHERE agents.id = ?
        """,
        (agent_id,),
    )


def retrieve_for_agent(agent, query: str) -> list[dict[str, Any]]:
    knowledge_base_id = _row_get(agent, "knowledge_base_id")
    if not knowledge_base_id:
        return []
    rows = db.query(
        """
        SELECT knowledge_chunks.id, knowledge_chunks.document_id, knowledge_chunks.content,
               knowledge_documents.title AS document_title
        FROM knowledge_chunks
        JOIN knowledge_documents ON knowledge_documents.id = knowledge_chunks.document_id
        WHERE knowledge_chunks.knowledge_base_id = ?
        """,
        (knowledge_base_id,),
    )
    chunks = [
        {
            "id": row["id"],
            "document_id": row["document_id"],
            "content": row["content"],
            "document_title": row["document_title"],
        }
        for row in rows
    ]
    return retrieve(query, chunks, limit=3)


def history_messages(conversation_id: str) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
        (conversation_id,),
    )
    messages: list[dict[str, Any]] = []
    for row in rows:
        meta = db.parse_meta(row)
        content = row["content"]
        speaker = meta.get("speakerName")
        if row["role"] == "assistant" and speaker:
            content = f"【{speaker}】{content}"
        messages.append({"role": row["role"], "content": content})
    return messages


def build_system_prompt(agent, *, team_name: str = "", extra_instruction: str = "") -> str:
    parts = [f"【智能体】{agent['name']}"]
    if team_name:
        parts.append(
            f"你正在团队「{team_name}」中协同完成用户请求。"
            "请基于自己的角色发言，并参考其他成员已经给出的内容。"
        )
    prompt = (agent["system_prompt"] or "").strip()
    if prompt:
        parts.append(prompt)
    if extra_instruction:
        parts.append(extra_instruction)
    if bool(_row_get(agent, "tools_enabled", 1)):
        parts.append(
            "你可以使用提供的工具：get_current_time（当前时间）、"
            "calculate（计算器）、text_stats（文本统计）。需要事实或计算时先调用工具。"
        )
    return "\n".join(parts)


async def _read_json_response(response: httpx.Response) -> dict[str, Any]:
    try:
        payload_text = (await response.aread()).decode("utf-8", errors="replace")
    finally:
        await response.aclose()
    try:
        payload = json.loads(payload_text) if payload_text else {}
    except json.JSONDecodeError:
        payload = {}
    return payload if isinstance(payload, dict) else {}


async def complete_once(
    *,
    client: httpx.AsyncClient,
    agent,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    stream: bool,
) -> tuple[dict[str, Any], httpx.Response | None]:
    response = await create_chat_completion(
        base_url=agent["base_url"],
        api_key=agent["api_key"],
        model_id=agent["model_id"],
        messages=messages,
        stream=stream,
        client=client,
        tools=tools,
    )
    if stream:
        return {}, response
    payload = await _read_json_response(response)
    return payload, None


class SseBuffer:
    def __init__(self, write_sse: WriteSse):
        self.write_sse = write_sse
        self.events: list[str] = []

    def emit(self, event: str, data: dict[str, Any]) -> str:
        text = self.write_sse(event, data)
        self.events.append(text)
        return text

    def drain(self) -> list[str]:
        items = self.events
        self.events = []
        return items


async def run_agent_turn_streaming(
    *,
    client: httpx.AsyncClient,
    agent,
    messages: list[dict[str, Any]],
    buffer: SseBuffer,
    disconnected: Callable[[], Any],
    allow_stream: bool,
) -> tuple[str, list[dict[str, Any]]]:
    tools_enabled = bool(_row_get(agent, "tools_enabled", 1))
    tools = openai_tools() if tools_enabled else None
    working = list(messages)
    tool_runs: list[dict[str, Any]] = []
    use_tools = bool(tools)

    if use_tools:
        try:
            finished = False
            for _round in range(MAX_TOOL_ROUNDS):
                if await disconnected():
                    return "", tool_runs
                payload, _ = await complete_once(
                    client=client,
                    agent=agent,
                    messages=working,
                    tools=tools,
                    stream=False,
                )
                calls = extract_tool_calls(payload)
                if not calls:
                    content = extract_full_content(payload)
                    if content:
                        buffer.emit("delta", {"content": content})
                        return content, tool_runs
                    finished = True
                    break
                assistant_tool_calls = []
                working.append(
                    {
                        "role": "assistant",
                        "content": extract_full_content(payload) or None,
                        "tool_calls": [],
                    }
                )
                for call in calls:
                    result = ""
                    error_text = ""
                    try:
                        result = run_tool(call["name"], call["arguments"])
                    except Exception as error:  # noqa: BLE001
                        error_text = str(error) or "工具执行失败"
                        result = error_text
                    record = {
                        "name": call["name"],
                        "label": tool_label(call["name"]),
                        "arguments": call["arguments"],
                        "result": result,
                        "ok": not error_text,
                    }
                    tool_runs.append(record)
                    buffer.emit("tool", record)
                    assistant_tool_calls.append(
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["rawArguments"],
                            },
                        }
                    )
                    working.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": result,
                        }
                    )
                working[-len(calls) - 1]["tool_calls"] = assistant_tool_calls
            if not finished and tool_runs:
                payload, _ = await complete_once(
                    client=client,
                    agent=agent,
                    messages=working,
                    tools=tools,
                    stream=False,
                )
                content = extract_full_content(payload)
                if content:
                    buffer.emit("delta", {"content": content})
                    return content, tool_runs
        except Exception as error:
            status = getattr(error, "status", None)
            if status not in (400, 404, 422):
                raise
            use_tools = False
            tool_runs = []
            working = list(messages)

    assistant_text = ""
    if allow_stream:
        try:
            _payload, response = await complete_once(
                client=client,
                agent=agent,
                messages=working,
                tools=None,
                stream=True,
            )
            assert response is not None
            try:
                async for chunk in iterate_sse(response):
                    if await disconnected():
                        return assistant_text, tool_runs
                    delta = extract_delta(chunk)
                    if not delta:
                        continue
                    assistant_text += delta
                    buffer.emit("delta", {"content": delta})
            finally:
                await response.aclose()
        except Exception:
            assistant_text = assistant_text or ""

    if not assistant_text:
        payload, _ = await complete_once(
            client=client,
            agent=agent,
            messages=working,
            tools=None,
            stream=False,
        )
        assistant_text = extract_full_content(payload)
        if assistant_text:
            buffer.emit("delta", {"content": assistant_text})

    return assistant_text, tool_runs


def save_assistant_message(
    conversation_id: str,
    content: str,
    *,
    speaker_name: str = "",
    speaker_agent_id: str = "",
    tools: list[dict[str, Any]] | None = None,
    citations: list[dict[str, Any]] | None = None,
) -> str:
    message_id = db.new_id()
    meta = {
        "speakerName": speaker_name,
        "speakerAgentId": speaker_agent_id,
        "tools": tools or [],
        "citations": citations or [],
    }
    db.execute(
        """
        INSERT INTO messages (id, conversation_id, role, content, created_at, meta_json)
        VALUES (?, ?, 'assistant', ?, ?, ?)
        """,
        (message_id, conversation_id, content, db.now_iso(), json.dumps(meta, ensure_ascii=False)),
    )
    db.execute(
        "UPDATE conversations SET updated_at = ? WHERE id = ?",
        (db.now_iso(), conversation_id),
    )
    return message_id


async def generate_chat_events(
    *,
    conversation,
    user_content: str,
    user_message_id: str,
    title: str,
    write_sse: WriteSse,
    disconnected: Callable[[], Any],
) -> AsyncIterator[str]:
    buffer = SseBuffer(write_sse)
    yield write_sse(
        "user",
        {
            "id": user_message_id,
            "role": "user",
            "content": user_content,
            "title": title,
        },
    )

    timeout = httpx.Timeout(90.0, connect=15.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            team_id = _row_get(conversation, "team_id")
            if team_id:
                team = db.query_one("SELECT * FROM teams WHERE id = ?", (team_id,))
                members = db.team_members(team_id)
                if team is None or len(members) < 2:
                    raise RuntimeError("团队不存在或成员不足")
                last_id = ""
                last_content = ""
                for member in members:
                    if await disconnected():
                        return
                    agent = load_agent(member["agentId"])
                    if agent is None:
                        raise RuntimeError(f"团队成员「{member['name']}」不可用")
                    citations = retrieve_for_agent(agent, user_content)
                    knowledge_block = format_knowledge_block(citations)
                    if citations:
                        buffer.emit("citations", {"items": citations, "speakerName": agent["name"]})
                    system = build_system_prompt(
                        agent,
                        team_name=team["name"],
                        extra_instruction=knowledge_block,
                    )
                    messages = [{"role": "system", "content": system}]
                    messages.extend(history_messages(conversation["id"]))
                    buffer.emit(
                        "speaker",
                        {"name": agent["name"], "agentId": agent["id"]},
                    )
                    for event in buffer.drain():
                        yield event
                    content, tool_runs = await run_agent_turn_streaming(
                        client=client,
                        agent=agent,
                        messages=messages,
                        buffer=buffer,
                        disconnected=disconnected,
                        allow_stream=True,
                    )
                    for event in buffer.drain():
                        yield event
                    if not content:
                        raise RuntimeError(f"「{agent['name']}」没有返回内容")
                    last_id = save_assistant_message(
                        conversation["id"],
                        content,
                        speaker_name=agent["name"],
                        speaker_agent_id=agent["id"],
                        tools=tool_runs,
                        citations=citations,
                    )
                    last_content = content
                    yield write_sse(
                        "member_done",
                        {
                            "id": last_id,
                            "content": content,
                            "speakerName": agent["name"],
                            "speakerAgentId": agent["id"],
                            "tools": tool_runs,
                            "citations": citations,
                        },
                    )
                yield write_sse("done", {"id": last_id, "content": last_content})
                return

            agent = load_agent(conversation["agent_id"])
            if agent is None:
                raise RuntimeError("智能体或模型配置缺失")
            citations = retrieve_for_agent(agent, user_content)
            knowledge_block = format_knowledge_block(citations)
            if citations:
                yield write_sse("citations", {"items": citations})
            system = build_system_prompt(agent, extra_instruction=knowledge_block)
            messages: list[dict[str, Any]] = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.extend(history_messages(conversation["id"]))
            content, tool_runs = await run_agent_turn_streaming(
                client=client,
                agent=agent,
                messages=messages,
                buffer=buffer,
                disconnected=disconnected,
                allow_stream=True,
            )
            for event in buffer.drain():
                yield event
            if not content:
                raise RuntimeError("模型没有返回内容")
            assistant_id = save_assistant_message(
                conversation["id"],
                content,
                speaker_name=agent["name"],
                speaker_agent_id=agent["id"],
                tools=tool_runs,
                citations=citations,
            )
            yield write_sse(
                "done",
                {
                    "id": assistant_id,
                    "content": content,
                    "speakerName": agent["name"],
                    "tools": tool_runs,
                    "citations": citations,
                },
            )
    except Exception as error:
        if await disconnected():
            return
        message = str(error) or "调用模型失败"
        yield write_sse("error", {"message": message})
