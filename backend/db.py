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
    """
)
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
    return {
        "id": row["id"],
        "name": row["name"],
        "systemPrompt": row["system_prompt"],
        "modelConfigId": row["model_config_id"],
        "modelDisplayName": row["model_display_name"] if "model_display_name" in row.keys() else None,
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_conversation(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "agentId": row["agent_id"],
        "title": row["title"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def public_message(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "conversationId": row["conversation_id"],
        "role": row["role"],
        "content": row["content"],
        "createdAt": row["created_at"],
    }
