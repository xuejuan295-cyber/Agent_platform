import json
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend import db
from backend.openai_client import (
    create_chat_completion,
    extract_delta,
    extract_full_content,
    iterate_sse,
)

PORT = int(os.environ.get("PORT") or 3000)
DIST_DIR = Path(__file__).resolve().parent.parent / "dist"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def require_text(value: Any, label: str, *, allow_empty: bool = False, max_len: int = 4000) -> str:
    if not isinstance(value, str):
        raise HttpError(400, f"{label}格式不正确")
    trimmed = value.strip()
    if not allow_empty and not trimmed:
        raise HttpError(400, f"{label}不能为空")
    if len(trimmed) > max_len:
        raise HttpError(400, f"{label}过长")
    return trimmed


def get_model_row(model_id: str):
    return db.query_one("SELECT * FROM model_configs WHERE id = ?", (model_id,))


def get_agent_row(agent_id: str):
    return db.query_one(
        """
        SELECT agents.*, model_configs.display_name AS model_display_name
        FROM agents
        JOIN model_configs ON model_configs.id = agents.model_config_id
        WHERE agents.id = ?
        """,
        (agent_id,),
    )


def get_conversation_row(conversation_id: str):
    return db.query_one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))


def write_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def read_json(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


@app.exception_handler(HttpError)
async def http_error_handler(_request: Request, error: HttpError):
    return JSONResponse(status_code=error.status, content={"error": error.message})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, _error: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "请求格式不正确"})


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, error: Exception):
    print("server error", type(error).__name__)
    return JSONResponse(status_code=500, content={"error": "服务器内部错误"})


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/models")
async def list_models():
    rows = db.query("SELECT * FROM model_configs ORDER BY updated_at DESC")
    return [db.public_model(row) for row in rows]


@app.post("/api/models")
async def create_model(request: Request):
    body = await read_json(request)
    display_name = require_text(body.get("displayName"), "显示名称", max_len=80)
    base_url = require_text(body.get("baseUrl"), "接口地址", max_len=500)
    model_id = require_text(body.get("modelId"), "模型 ID", max_len=120)
    api_key = require_text(body.get("apiKey") or "", "API 密钥", allow_empty=True, max_len=500)
    model_row_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO model_configs (id, display_name, base_url, api_key, model_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (model_row_id, display_name, base_url, api_key, model_id, ts, ts),
    )
    return JSONResponse(status_code=201, content=db.public_model(get_model_row(model_row_id)))


@app.put("/api/models/{model_id}")
async def update_model(model_id: str, request: Request):
    existing = get_model_row(model_id)
    if existing is None:
        raise HttpError(404, "模型配置不存在")
    body = await read_json(request)
    display_name = require_text(body.get("displayName"), "显示名称", max_len=80)
    base_url = require_text(body.get("baseUrl"), "接口地址", max_len=500)
    next_model_id = require_text(body.get("modelId"), "模型 ID", max_len=120)
    incoming_key = body.get("apiKey")
    api_key = existing["api_key"]
    if isinstance(incoming_key, str) and incoming_key.strip():
        api_key = incoming_key.strip()
        if len(api_key) > 500:
            raise HttpError(400, "API 密钥过长")
    db.execute(
        """
        UPDATE model_configs
        SET display_name = ?, base_url = ?, api_key = ?, model_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (display_name, base_url, api_key, next_model_id, db.now_iso(), existing["id"]),
    )
    return db.public_model(get_model_row(existing["id"]))


@app.delete("/api/models/{model_id}")
async def delete_model(model_id: str):
    existing = get_model_row(model_id)
    if existing is None:
        raise HttpError(404, "模型配置不存在")
    used = db.query_one(
        "SELECT COUNT(*) AS count FROM agents WHERE model_config_id = ?",
        (existing["id"],),
    )
    if used and used["count"] > 0:
        raise HttpError(409, "仍有智能体使用该模型，请先更换或删除这些智能体")
    db.execute("DELETE FROM model_configs WHERE id = ?", (existing["id"],))
    return {"ok": True}


@app.get("/api/agents")
async def list_agents():
    rows = db.query(
        """
        SELECT agents.*, model_configs.display_name AS model_display_name
        FROM agents
        JOIN model_configs ON model_configs.id = agents.model_config_id
        ORDER BY agents.updated_at DESC
        """
    )
    return [db.public_agent(row) for row in rows]


@app.post("/api/agents")
async def create_agent(request: Request):
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    system_prompt = require_text(
        body.get("systemPrompt") if isinstance(body.get("systemPrompt"), str) else "",
        "系统提示词",
        allow_empty=True,
        max_len=8000,
    )
    model_config_id = require_text(body.get("modelConfigId"), "模型", max_len=80)
    if get_model_row(model_config_id) is None:
        raise HttpError(400, "所选模型不存在")
    agent_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO agents (id, name, system_prompt, model_config_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (agent_id, name, system_prompt, model_config_id, ts, ts),
    )
    return JSONResponse(status_code=201, content=db.public_agent(get_agent_row(agent_id)))


@app.put("/api/agents/{agent_id}")
async def update_agent(agent_id: str, request: Request):
    existing = get_agent_row(agent_id)
    if existing is None:
        raise HttpError(404, "智能体不存在")
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    system_prompt = require_text(
        body.get("systemPrompt") if isinstance(body.get("systemPrompt"), str) else "",
        "系统提示词",
        allow_empty=True,
        max_len=8000,
    )
    model_config_id = require_text(body.get("modelConfigId"), "模型", max_len=80)
    if get_model_row(model_config_id) is None:
        raise HttpError(400, "所选模型不存在")
    db.execute(
        """
        UPDATE agents
        SET name = ?, system_prompt = ?, model_config_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (name, system_prompt, model_config_id, db.now_iso(), existing["id"]),
    )
    return db.public_agent(get_agent_row(existing["id"]))


@app.delete("/api/agents/{agent_id}")
async def delete_agent(agent_id: str):
    existing = get_agent_row(agent_id)
    if existing is None:
        raise HttpError(404, "智能体不存在")
    db.execute("DELETE FROM conversations WHERE agent_id = ?", (existing["id"],))
    db.execute("DELETE FROM agents WHERE id = ?", (existing["id"],))
    return {"ok": True}


@app.get("/api/agents/{agent_id}/conversations")
async def list_conversations(agent_id: str):
    if get_agent_row(agent_id) is None:
        raise HttpError(404, "智能体不存在")
    rows = db.query(
        "SELECT * FROM conversations WHERE agent_id = ? ORDER BY updated_at DESC",
        (agent_id,),
    )
    return [db.public_conversation(row) for row in rows]


@app.post("/api/agents/{agent_id}/conversations")
async def create_conversation(agent_id: str, request: Request):
    agent = get_agent_row(agent_id)
    if agent is None:
        raise HttpError(404, "智能体不存在")
    body = await read_json(request)
    title = "新对话"
    if isinstance(body.get("title"), str) and body["title"].strip():
        title = body["title"].strip()[:80]
    conversation_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO conversations (id, agent_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (conversation_id, agent["id"], title, ts, ts),
    )
    return JSONResponse(
        status_code=201,
        content=db.public_conversation(get_conversation_row(conversation_id)),
    )


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    conversation = get_conversation_row(conversation_id)
    if conversation is None:
        raise HttpError(404, "对话不存在")
    messages = db.query(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
        (conversation["id"],),
    )
    return {
        **db.public_conversation(conversation),
        "messages": [db.public_message(row) for row in messages],
    }


@app.delete("/api/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str):
    conversation = get_conversation_row(conversation_id)
    if conversation is None:
        raise HttpError(404, "对话不存在")
    db.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation["id"],))
    db.execute("DELETE FROM conversations WHERE id = ?", (conversation["id"],))
    return {"ok": True}


@app.post("/api/conversations/{conversation_id}/chat")
async def chat(conversation_id: str, request: Request):
    conversation = get_conversation_row(conversation_id)
    if conversation is None:
        raise HttpError(404, "对话不存在")

    body = await read_json(request)
    content = require_text(body.get("content"), "消息", max_len=8000)

    agent = get_agent_row(conversation["agent_id"])
    model = get_model_row(agent["model_config_id"]) if agent else None
    if agent is None or model is None:
        raise HttpError(400, "智能体或模型配置缺失")

    user_message_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO messages (id, conversation_id, role, content, created_at)
        VALUES (?, ?, 'user', ?, ?)
        """,
        (user_message_id, conversation["id"], content, ts),
    )

    title = content[:24] if conversation["title"] == "新对话" else conversation["title"]
    db.execute(
        "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
        (title, ts, conversation["id"]),
    )

    history = db.query(
        "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
        (conversation["id"],),
    )
    messages: list[dict[str, str]] = []
    if agent["system_prompt"]:
        messages.append({"role": "system", "content": agent["system_prompt"]})
    for item in history:
        messages.append({"role": item["role"], "content": item["content"]})

    async def event_stream():
        yield write_sse(
            "user",
            {
                "id": user_message_id,
                "role": "user",
                "content": content,
                "title": title,
            },
        )

        assistant_text = ""
        timeout = httpx.Timeout(60.0, connect=15.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                try:
                    response = await create_chat_completion(
                        base_url=model["base_url"],
                        api_key=model["api_key"],
                        model_id=model["model_id"],
                        messages=messages,
                        stream=True,
                        client=client,
                    )
                    try:
                        async for chunk in iterate_sse(response):
                            if await request.is_disconnected():
                                return
                            delta = extract_delta(chunk)
                            if not delta:
                                continue
                            assistant_text += delta
                            yield write_sse("delta", {"content": delta})
                    finally:
                        await response.aclose()
                except Exception:
                    assistant_text = assistant_text or ""

                if not assistant_text:
                    response = await create_chat_completion(
                        base_url=model["base_url"],
                        api_key=model["api_key"],
                        model_id=model["model_id"],
                        messages=messages,
                        stream=False,
                        client=client,
                    )
                    try:
                        payload_text = (await response.aread()).decode("utf-8", errors="replace")
                    finally:
                        await response.aclose()
                    payload = json.loads(payload_text) if payload_text else {}
                    if not isinstance(payload, dict):
                        payload = {}
                    assistant_text = extract_full_content(payload)
                    if assistant_text:
                        yield write_sse("delta", {"content": assistant_text})

            if not assistant_text:
                raise RuntimeError("模型没有返回内容")

            assistant_id = db.new_id()
            db.execute(
                """
                INSERT INTO messages (id, conversation_id, role, content, created_at)
                VALUES (?, ?, 'assistant', ?, ?)
                """,
                (assistant_id, conversation["id"], assistant_text, db.now_iso()),
            )
            db.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (db.now_iso(), conversation["id"]),
            )
            yield write_sse("done", {"id": assistant_id, "content": assistant_text})
        except Exception as error:
            if await request.is_disconnected():
                return
            message = str(error) or "调用模型失败"
            yield write_sse("error", {"message": message})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
        },
    )


if DIST_DIR.exists():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            raise HttpError(404, "接口不存在")
        candidate = DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST_DIR / "index.html")


def main():
    import uvicorn

    print(f"智能体平台已启动：http://127.0.0.1:{PORT}", flush=True)
    uvicorn.run(
        "backend.app:app",
        host="0.0.0.0",
        port=PORT,
        log_level="info",
        access_log=True,
    )


if __name__ == "__main__":
    main()
