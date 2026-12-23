"""Local document chunking and keyword retrieval. No extra vector service."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

CHUNK_SIZE = 420
CHUNK_OVERLAP = 60


def chunk_text(text: str) -> list[str]:
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", cleaned) if part.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs or [cleaned]:
        if len(paragraph) <= CHUNK_SIZE:
            pieces.append(paragraph)
            continue
        start = 0
        while start < len(paragraph):
            end = min(len(paragraph), start + CHUNK_SIZE)
            pieces.append(paragraph[start:end].strip())
            if end >= len(paragraph):
                break
            start = max(end - CHUNK_OVERLAP, start + 1)
    return [piece for piece in pieces if piece]


def tokenize(text: str) -> list[str]:
    lowered = (text or "").lower()
    latin = re.findall(r"[a-z0-9_]+", lowered)
    chars = re.findall(r"[\u4e00-\u9fff]", lowered)
    bigrams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
    return latin + chars + bigrams


def score_chunk(query: str, chunk: str) -> float:
    query_tokens = tokenize(query)
    if not query_tokens:
        return 0.0
    chunk_counts = Counter(tokenize(chunk))
    if not chunk_counts:
        return 0.0
    overlap = 0.0
    query_counts = Counter(query_tokens)
    for token, count in query_counts.items():
        if token in chunk_counts:
            overlap += min(count, chunk_counts[token]) * (2.0 if len(token) > 1 else 0.35)
    return overlap


def retrieve(query: str, chunks: list[dict[str, Any]], *, limit: int = 3) -> list[dict[str, Any]]:
    ranked: list[tuple[float, dict[str, Any]]] = []
    for chunk in chunks:
        score = score_chunk(query, chunk.get("content") or "")
        if score <= 0:
            continue
        ranked.append((score, chunk))
    ranked.sort(key=lambda item: item[0], reverse=True)
    results = []
    for score, chunk in ranked[:limit]:
        results.append(
            {
                "documentId": chunk.get("document_id"),
                "documentTitle": chunk.get("document_title") or "未命名文档",
                "chunkId": chunk.get("id"),
                "content": chunk.get("content") or "",
                "score": round(score, 3),
            }
        )
    return results


def format_knowledge_block(passages: list[dict[str, Any]]) -> str:
    if not passages:
        return ""
    lines = [
        "【知识库检索】",
        "下面是从已绑定知识库检索到的资料。回答时请依据这些资料，并明确引用其中的原文。",
    ]
    for index, passage in enumerate(passages, start=1):
        title = passage.get("documentTitle") or "未命名文档"
        content = (passage.get("content") or "").strip()
        lines.append(f"资料{index}｜{title}")
        lines.append(content)
    return "\n".join(lines)
