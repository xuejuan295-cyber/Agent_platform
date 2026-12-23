import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend import db
from backend.chat_engine import generate_chat_events
from backend.rag import chunk_text

PORT = int(os.environ.get("PORT") or 3000)
DIST_DIR = Path(__file__).resolve().parent.parent / "dist"
MAX_DOCUMENT_CHARS = 200_000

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


def require_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if value in (0, 1, "0", "1", "true", "false", "True", "False"):
        return value in (1, "1", "true", "True")
    raise HttpError(400, "开关格式不正确")


def get_model_row(model_id: str):
    return db.query_one("SELECT * FROM model_configs WHERE id = ?", (model_id,))


def get_agent_row(agent_id: str):
    return db.query_one(
        """
        SELECT agents.*, model_configs.display_name AS model_display_name,
               knowledge_bases.name AS knowledge_base_name
        FROM agents
        JOIN model_configs ON model_configs.id = agents.model_config_id
        LEFT JOIN knowledge_bases ON knowledge_bases.id = agents.knowledge_base_id
        WHERE agents.id = ?
        """,
        (agent_id,),
    )


def get_conversation_row(conversation_id: str):
    return db.query_one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))


def get_knowledge_base_row(kb_id: str):
    return db.query_one(
        """
        SELECT knowledge_bases.*,
               (SELECT COUNT(*) FROM knowledge_documents WHERE knowledge_base_id = knowledge_bases.id) AS document_count
        FROM knowledge_bases
        WHERE id = ?
        """,
        (kb_id,),
    )


def get_team_row(team_id: str):
    return db.query_one("SELECT * FROM teams WHERE id = ?", (team_id,))


def write_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def read_json(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def optional_knowledge_base_id(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise HttpError(400, "知识库格式不正确")
    trimmed = value.strip()
    if not trimmed:
        return None
    if get_knowledge_base_row(trimmed) is None:
        raise HttpError(400, "所选知识库不存在")
    return trimmed


def parse_member_ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise HttpError(400, "团队成员格式不正确")
    member_ids: list[str] = []
    for item in value:
        agent_id = require_text(item, "团队成员", max_len=80)
        if agent_id in member_ids:
            raise HttpError(400, "团队成员不能重复")
        if get_agent_row(agent_id) is None:
            raise HttpError(400, "团队成员中有不存在的智能体")
        member_ids.append(agent_id)
    if len(member_ids) < 2:
        raise HttpError(400, "团队至少需要两名智能体")
    if len(member_ids) > 8:
        raise HttpError(400, "团队最多八名智能体")
    return member_ids


def replace_team_members(team_id: str, member_ids: list[str]) -> None:
    db.execute("DELETE FROM team_members WHERE team_id = ?", (team_id,))
    for index, agent_id in enumerate(member_ids):
        db.execute(
            "INSERT INTO team_members (team_id, agent_id, position) VALUES (?, ?, ?)",
            (team_id, agent_id, index),
        )


def store_document(kb_id: str, title: str, content: str, source_type: str, filename: str = "") -> dict:
    chunks = chunk_text(content)
    if not chunks:
        raise HttpError(400, "文档内容不能为空")
    document_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO knowledge_documents
          (id, knowledge_base_id, title, source_type, filename, content, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (document_id, kb_id, title, source_type, filename, content, ts),
    )
    for index, chunk in enumerate(chunks):
        db.execute(
            """
            INSERT INTO knowledge_chunks
              (id, document_id, knowledge_base_id, chunk_index, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (db.new_id(), document_id, kb_id, index, chunk, ts),
        )
    db.execute(
        "UPDATE knowledge_bases SET updated_at = ? WHERE id = ?",
        (ts, kb_id),
    )
    row = db.query_one("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,))
    return db.public_document(row)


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
        SELECT agents.*, model_configs.display_name AS model_display_name,
               knowledge_bases.name AS knowledge_base_name
        FROM agents
        JOIN model_configs ON model_configs.id = agents.model_config_id
        LEFT JOIN knowledge_bases ON knowledge_bases.id = agents.knowledge_base_id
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
    knowledge_base_id = optional_knowledge_base_id(body.get("knowledgeBaseId"))
    tools_enabled = 1 if require_bool(body.get("toolsEnabled"), True) else 0
    agent_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO agents
          (id, name, system_prompt, model_config_id, knowledge_base_id, tools_enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (agent_id, name, system_prompt, model_config_id, knowledge_base_id, tools_enabled, ts, ts),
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
    knowledge_base_id = optional_knowledge_base_id(body.get("knowledgeBaseId"))
    tools_enabled = 1 if require_bool(body.get("toolsEnabled"), True) else 0
    db.execute(
        """
        UPDATE agents
        SET name = ?, system_prompt = ?, model_config_id = ?, knowledge_base_id = ?,
            tools_enabled = ?, updated_at = ?
        WHERE id = ?
        """,
        (name, system_prompt, model_config_id, knowledge_base_id, tools_enabled, db.now_iso(), existing["id"]),
    )
    return db.public_agent(get_agent_row(existing["id"]))


@app.delete("/api/agents/{agent_id}")
async def delete_agent(agent_id: str):
    existing = get_agent_row(agent_id)
    if existing is None:
        raise HttpError(404, "智能体不存在")
    db.execute("DELETE FROM conversations WHERE agent_id = ?", (existing["id"],))
    db.execute("DELETE FROM team_members WHERE agent_id = ?", (existing["id"],))
    db.execute("DELETE FROM agents WHERE id = ?", (existing["id"],))
    return {"ok": True}


@app.get("/api/knowledge-bases")
async def list_knowledge_bases():
    rows = db.query(
        """
        SELECT knowledge_bases.*,
               (SELECT COUNT(*) FROM knowledge_documents WHERE knowledge_base_id = knowledge_bases.id) AS document_count
        FROM knowledge_bases
        ORDER BY updated_at DESC
        """
    )
    return [db.public_knowledge_base(row) for row in rows]


@app.post("/api/knowledge-bases")
async def create_knowledge_base(request: Request):
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    description = require_text(
        body.get("description") if isinstance(body.get("description"), str) else "",
        "说明",
        allow_empty=True,
        max_len=500,
    )
    kb_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO knowledge_bases (id, name, description, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (kb_id, name, description, ts, ts),
    )
    return JSONResponse(status_code=201, content=db.public_knowledge_base(get_knowledge_base_row(kb_id)))


@app.get("/api/knowledge-bases/{kb_id}")
async def get_knowledge_base(kb_id: str):
    kb = get_knowledge_base_row(kb_id)
    if kb is None:
        raise HttpError(404, "知识库不存在")
    documents = db.query(
        "SELECT * FROM knowledge_documents WHERE knowledge_base_id = ? ORDER BY created_at DESC",
        (kb_id,),
    )
    return {
        **db.public_knowledge_base(kb),
        "documents": [db.public_document(row) for row in documents],
    }


@app.put("/api/knowledge-bases/{kb_id}")
async def update_knowledge_base(kb_id: str, request: Request):
    existing = get_knowledge_base_row(kb_id)
    if existing is None:
        raise HttpError(404, "知识库不存在")
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    description = require_text(
        body.get("description") if isinstance(body.get("description"), str) else "",
        "说明",
        allow_empty=True,
        max_len=500,
    )
    db.execute(
        "UPDATE knowledge_bases SET name = ?, description = ?, updated_at = ? WHERE id = ?",
        (name, description, db.now_iso(), kb_id),
    )
    return db.public_knowledge_base(get_knowledge_base_row(kb_id))


@app.delete("/api/knowledge-bases/{kb_id}")
async def delete_knowledge_base(kb_id: str):
    existing = get_knowledge_base_row(kb_id)
    if existing is None:
        raise HttpError(404, "知识库不存在")
    db.execute("UPDATE agents SET knowledge_base_id = NULL WHERE knowledge_base_id = ?", (kb_id,))
    db.execute("DELETE FROM knowledge_chunks WHERE knowledge_base_id = ?", (kb_id,))
    db.execute("DELETE FROM knowledge_documents WHERE knowledge_base_id = ?", (kb_id,))
    db.execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
    return {"ok": True}


@app.post("/api/knowledge-bases/{kb_id}/documents")
async def paste_document(kb_id: str, request: Request):
    if get_knowledge_base_row(kb_id) is None:
        raise HttpError(404, "知识库不存在")
    body = await read_json(request)
    title = require_text(body.get("title"), "标题", max_len=120)
    content = require_text(body.get("content"), "文档内容", max_len=MAX_DOCUMENT_CHARS)
    return JSONResponse(
        status_code=201,
        content=store_document(kb_id, title, content, "paste"),
    )


@app.post("/api/knowledge-bases/{kb_id}/documents/upload")
async def upload_document(
    kb_id: str,
    file: UploadFile = File(...),
    title: str = Form(""),
):
    if get_knowledge_base_row(kb_id) is None:
        raise HttpError(404, "知识库不存在")
    filename = (file.filename or "upload.txt").strip() or "upload.txt"
    suffix = Path(filename).suffix.lower()
    if suffix not in {".txt", ".md", ".csv", ".json"}:
        raise HttpError(400, "仅支持上传 txt、md、csv 或 json 文本文件")
    raw = await file.read()
    if len(raw) > MAX_DOCUMENT_CHARS * 4:
        raise HttpError(400, "文件过大")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise HttpError(400, "文件需要是 UTF-8 文本") from error
    content = require_text(content, "文档内容", max_len=MAX_DOCUMENT_CHARS)
    doc_title = title.strip() or Path(filename).stem or "上传文档"
    if len(doc_title) > 120:
        doc_title = doc_title[:120]
    return JSONResponse(
        status_code=201,
        content=store_document(kb_id, doc_title, content, "upload", filename),
    )


@app.delete("/api/knowledge-documents/{document_id}")
async def delete_document(document_id: str):
    existing = db.query_one("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,))
    if existing is None:
        raise HttpError(404, "文档不存在")
    db.execute("DELETE FROM knowledge_chunks WHERE document_id = ?", (document_id,))
    db.execute("DELETE FROM knowledge_documents WHERE id = ?", (document_id,))
    db.execute(
        "UPDATE knowledge_bases SET updated_at = ? WHERE id = ?",
        (db.now_iso(), existing["knowledge_base_id"]),
    )
    return {"ok": True}


@app.get("/api/teams")
async def list_teams():
    rows = db.query("SELECT * FROM teams ORDER BY updated_at DESC")
    return [db.public_team(row, db.team_members(row["id"])) for row in rows]


@app.post("/api/teams")
async def create_team(request: Request):
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    description = require_text(
        body.get("description") if isinstance(body.get("description"), str) else "",
        "说明",
        allow_empty=True,
        max_len=500,
    )
    member_ids = parse_member_ids(body.get("memberIds"))
    team_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        "INSERT INTO teams (id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (team_id, name, description, ts, ts),
    )
    replace_team_members(team_id, member_ids)
    return JSONResponse(
        status_code=201,
        content=db.public_team(get_team_row(team_id), db.team_members(team_id)),
    )


@app.put("/api/teams/{team_id}")
async def update_team(team_id: str, request: Request):
    existing = get_team_row(team_id)
    if existing is None:
        raise HttpError(404, "团队不存在")
    body = await read_json(request)
    name = require_text(body.get("name"), "名称", max_len=80)
    description = require_text(
        body.get("description") if isinstance(body.get("description"), str) else "",
        "说明",
        allow_empty=True,
        max_len=500,
    )
    member_ids = parse_member_ids(body.get("memberIds"))
    db.execute(
        "UPDATE teams SET name = ?, description = ?, updated_at = ? WHERE id = ?",
        (name, description, db.now_iso(), team_id),
    )
    replace_team_members(team_id, member_ids)
    return db.public_team(get_team_row(team_id), db.team_members(team_id))


@app.delete("/api/teams/{team_id}")
async def delete_team(team_id: str):
    existing = get_team_row(team_id)
    if existing is None:
        raise HttpError(404, "团队不存在")
    conversations = db.query("SELECT id FROM conversations WHERE team_id = ?", (team_id,))
    for row in conversations:
        db.execute("DELETE FROM messages WHERE conversation_id = ?", (row["id"],))
        db.execute("DELETE FROM conversations WHERE id = ?", (row["id"],))
    db.execute("DELETE FROM team_members WHERE team_id = ?", (team_id,))
    db.execute("DELETE FROM teams WHERE id = ?", (team_id,))
    return {"ok": True}


@app.get("/api/agents/{agent_id}/conversations")
async def list_conversations(agent_id: str):
    if get_agent_row(agent_id) is None:
        raise HttpError(404, "智能体不存在")
    rows = db.query(
        """
        SELECT * FROM conversations
        WHERE agent_id = ? AND (team_id IS NULL OR team_id = '')
        ORDER BY updated_at DESC
        """,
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
        INSERT INTO conversations (id, agent_id, team_id, title, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?, ?)
        """,
        (conversation_id, agent["id"], title, ts, ts),
    )
    return JSONResponse(
        status_code=201,
        content=db.public_conversation(get_conversation_row(conversation_id)),
    )


@app.get("/api/teams/{team_id}/conversations")
async def list_team_conversations(team_id: str):
    if get_team_row(team_id) is None:
        raise HttpError(404, "团队不存在")
    rows = db.query(
        "SELECT * FROM conversations WHERE team_id = ? ORDER BY updated_at DESC",
        (team_id,),
    )
    return [db.public_conversation(row) for row in rows]


@app.post("/api/teams/{team_id}/conversations")
async def create_team_conversation(team_id: str, request: Request):
    team = get_team_row(team_id)
    if team is None:
        raise HttpError(404, "团队不存在")
    members = db.team_members(team_id)
    if len(members) < 2:
        raise HttpError(400, "团队至少需要两名智能体")
    body = await read_json(request)
    title = "新对话"
    if isinstance(body.get("title"), str) and body["title"].strip():
        title = body["title"].strip()[:80]
    conversation_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO conversations (id, agent_id, team_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (conversation_id, members[0]["agentId"], team_id, title, ts, ts),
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
    payload = {
        **db.public_conversation(conversation),
        "messages": [db.public_message(row) for row in messages],
    }
    team_id = conversation["team_id"] if "team_id" in conversation.keys() else None
    if team_id:
        team = get_team_row(team_id)
        payload["team"] = db.public_team(team, db.team_members(team_id)) if team else None
    return payload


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

    team_id = conversation["team_id"] if "team_id" in conversation.keys() else None
    if team_id:
        if get_team_row(team_id) is None:
            raise HttpError(400, "团队不存在")
    else:
        agent = get_agent_row(conversation["agent_id"])
        model = get_model_row(agent["model_config_id"]) if agent else None
        if agent is None or model is None:
            raise HttpError(400, "智能体或模型配置缺失")

    user_message_id = db.new_id()
    ts = db.now_iso()
    db.execute(
        """
        INSERT INTO messages (id, conversation_id, role, content, created_at, meta_json)
        VALUES (?, ?, 'user', ?, ?, '{}')
        """,
        (user_message_id, conversation["id"], content, ts),
    )

    title = content[:24] if conversation["title"] == "新对话" else conversation["title"]
    db.execute(
        "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
        (title, ts, conversation["id"]),
    )

    async def event_stream():
        async for event in generate_chat_events(
            conversation=conversation,
            user_content=content,
            user_message_id=user_message_id,
            title=title,
            write_sse=write_sse,
            disconnected=request.is_disconnected,
        ):
            yield event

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
