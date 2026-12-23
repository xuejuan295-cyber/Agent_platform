import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR") or Path.cwd() / "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "platform.db"

_connection = sqlite3.connect(DB_PATH, check_same_thread=False)
_connection.row_factory = sqlite3.Row
_connection.execute("PRAGMA foreign_keys = ON")
_connection.execute("PRAGMA journal_mode = WAL")
_connection.executescript(
    """
    CREATE TABLE IF NOT EXISTS model_configs (
      id TEXT PRIMARY KEY,
      display_name TEXT NOT NULL,
      base_url TEXT NOT NULL,
      api_key TEXT NOT NULL DEFAULT '',
      model_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS agents (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      system_prompt TEXT NOT NULL DEFAULT '',
      model_config_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      FOREIGN KEY (model_config_id) REFERENCES model_configs(id)
    );

    CREATE TABLE IF NOT EXISTS conversations (
      id TEXT PRIMARY KEY,
      agent_id TEXT NOT NULL,
      title TEXT NOT NULL,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS messages (
      id TEXT PRIMARY KEY,
      conversation_id TEXT NOT NULL,
      role TEXT NOT NULL,
      content TEXT NOT NULL,
      created_at TEXT NOT NULL,
      FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS knowledge_bases (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      description TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS knowledge_documents (
      id TEXT PRIMARY KEY,
      knowledge_base_id TEXT NOT NULL,
      title TEXT NOT NULL,
      source_type TEXT NOT NULL,
      filename TEXT NOT NULL DEFAULT '',
      content TEXT NOT NULL,
      created_at TEXT NOT NULL,
      FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS knowledge_chunks (
      id TEXT PRIMARY KEY,
      document_id TEXT NOT NULL,
      knowledge_base_id TEXT NOT NULL,
      chunk_index INTEGER NOT NULL,
      content TEXT NOT NULL,
      created_at TEXT NOT NULL,
      FOREIGN KEY (document_id) REFERENCES knowledge_documents(id) ON DELETE CASCADE,
      FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS teams (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      description TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS team_members (
      team_id TEXT NOT NULL,
      agent_id TEXT NOT NULL,
      position INTEGER NOT NULL,
      PRIMARY KEY (team_id, agent_id),
      FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE,
      FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE
    );
    """
)


def _columns(table: str) -> set[str]:
    return {row[1] for row in _connection.execute(f"PRAGMA table_info({table})")}


def _ensure_column(table: str, column: str, definition: str) -> None:
    if column not in _columns(table):
        _connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


_ensure_column("agents", "knowledge_base_id", "TEXT")
_ensure_column("agents", "tools_enabled", "INTEGER NOT NULL DEFAULT 1")
_ensure_column("conversations", "team_id", "TEXT")
_ensure_column("messages", "meta_json", "TEXT NOT NULL DEFAULT '{}'")
_connection.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id() -> str:
    return str(uuid.uuid4())


def execute(sql: str, params=()):
    cursor = _connection.execute(sql, params)
    _connection.commit()
    return cursor


def query(sql: str, params=()):
    return _connection.execute(sql, params).fetchall()


def query_one(sql: str, params=()):
    return _connection.execute(sql, params).fetchone()


def parse_meta(row) -> dict:
    raw = "{}"
    if row is not None and "meta_json" in row.keys():
        raw = row["meta_json"] or "{}"
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def public_model(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "displayName": row["display_name"],
        "baseUrl": row["base_url"],
        "modelId": row["model_id"],
        "apiKeySet": bool(row["api_key"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_agent(row):
    if row is None:
        return None
    keys = row.keys()
    tools_enabled = True
    if "tools_enabled" in keys:
        tools_enabled = bool(row["tools_enabled"])
    knowledge_base_id = row["knowledge_base_id"] if "knowledge_base_id" in keys else None
    knowledge_base_name = None
    if "knowledge_base_name" in keys:
        knowledge_base_name = row["knowledge_base_name"]
    return {
        "id": row["id"],
        "name": row["name"],
        "systemPrompt": row["system_prompt"],
        "modelConfigId": row["model_config_id"],
        "modelDisplayName": row["model_display_name"] if "model_display_name" in keys else None,
        "knowledgeBaseId": knowledge_base_id or "",
        "knowledgeBaseName": knowledge_base_name,
        "toolsEnabled": tools_enabled,
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_conversation(row):
    if row is None:
        return None
    keys = row.keys()
    return {
        "id": row["id"],
        "agentId": row["agent_id"],
        "teamId": row["team_id"] if "team_id" in keys else None,
        "title": row["title"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_message(row):
    if row is None:
        return None
    meta = parse_meta(row)
    return {
        "id": row["id"],
        "conversationId": row["conversation_id"],
        "role": row["role"],
        "content": row["content"],
        "createdAt": row["created_at"],
        "speakerName": meta.get("speakerName") or "",
        "speakerAgentId": meta.get("speakerAgentId") or "",
        "tools": meta.get("tools") or [],
        "citations": meta.get("citations") or [],
    }


def public_knowledge_base(row):
    if row is None:
        return None
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "documentCount": row["document_count"] if "document_count" in keys else 0,
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_document(row, *, include_content: bool = False):
    if row is None:
        return None
    content = row["content"] or ""
    payload = {
        "id": row["id"],
        "knowledgeBaseId": row["knowledge_base_id"],
        "title": row["title"],
        "sourceType": row["source_type"],
        "filename": row["filename"],
        "charCount": len(content),
        "preview": content[:180],
        "createdAt": row["created_at"],
    }
    if include_content:
        payload["content"] = content
    return payload


def public_team(row, members=None):
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "members": members or [],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def team_members(team_id: str) -> list[dict]:
    rows = query(
        """
        SELECT team_members.agent_id, team_members.position, agents.name
        FROM team_members
        JOIN agents ON agents.id = team_members.agent_id
        WHERE team_members.team_id = ?
        ORDER BY team_members.position ASC
        """,
        (team_id,),
    )
    return [
        {"agentId": row["agent_id"], "name": row["name"], "position": row["position"]}
        for row in rows
    ]
