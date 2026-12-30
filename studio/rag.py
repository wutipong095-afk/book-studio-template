"""Local-first Mini RAG engine with Thai/English hybrid search and optional Gemini Q&A."""

from __future__ import annotations

import math
import os
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv

from studio.config import BookConfig
from studio.parser import Document, WorkspaceIndex, strip_markdown_to_plain


@dataclass
class SearchHit:
    chunk_id: int
    rel_path: str
    title: str
    section: str
    fmt: str
    heading: str
    snippet: str
    score: float


def tokenize_hybrid(text: str) -> list[str]:
    """Tokenize English words + Thai/Unicode character 3-grams for accurate Thai & English search."""
    lowered = text.lower()
    # Extract alphanumeric words and contiguous Thai blocks
    words = re.findall(r"[a-z0-9_]+|[\u0E00-\u0E7F]+", lowered)
    tokens: list[str] = []
    for w in words:
        if re.match(r"^[a-z0-9_]+$", w):
            if len(w) >= 2:
                tokens.append(w)
        else:
            # Thai block: add full block + overlapping 3-grams (and 2-grams for short words)
            tokens.append(w)
            n = 3 if len(w) >= 3 else 2
            for i in range(max(1, len(w) - n + 1)):
                gram = w[i : i + n]
                if len(gram) >= 2:
                    tokens.append(gram)
    return tokens


def chunk_document(doc: Document, chunk_size: int = 450, overlap: int = 80) -> list[dict[str, str]]:
    """Split a document into heading-aware overlapping chunks."""
    chunks: list[dict[str, str]] = []
    current_heading = doc.title
    buffer_lines: list[str] = []

    def _flush() -> None:
        raw_block = "\n".join(buffer_lines).strip()
        if not raw_block:
            return
        plain = strip_markdown_to_plain(raw_block)
        if not plain:
            return
        if len(plain) <= chunk_size:
            chunks.append({"heading": current_heading, "content": plain})
        else:
            step = max(50, chunk_size - overlap)
            for start in range(0, len(plain), step):
                piece = plain[start : start + chunk_size].strip()
                if piece:
                    chunks.append({"heading": current_heading, "content": piece})
                if start + chunk_size >= len(plain):
                    break

    if doc.infobox:
        info_text = " | ".join(f"{k}: {v}" for k, v in doc.infobox.items())
        chunks.append({"heading": f"{doc.title} (Infobox)", "content": info_text})

    for line in doc.body_markdown.splitlines():
        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line.strip())
        if heading_match:
            _flush()
            buffer_lines.clear()
            current_heading = heading_match.group(2).strip()
        else:
            buffer_lines.append(line)
    _flush()

    if not chunks and doc.plain_text:
        chunks.append({"heading": doc.title, "content": doc.plain_text[:chunk_size]})

    return chunks


class MiniRAG:
    """Lightweight SQLite-backed Mini RAG with TF-IDF hybrid retrieval and optional Gemini synthesis."""

    def __init__(self, config: BookConfig, workspace: WorkspaceIndex) -> None:
        self.config = config
        self.workspace = workspace
        load_dotenv(self.config.root / ".env")
        self.db_path = self.config.index_db
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rel_path TEXT NOT NULL,
                    title TEXT NOT NULL,
                    section TEXT NOT NULL,
                    fmt TEXT NOT NULL,
                    heading TEXT NOT NULL,
                    content TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def rebuild_index(self) -> dict[str, int]:
        """Re-index all documents from manuscript/ and wiki/ into SQLite."""
        self.workspace.refresh()
        doc_count = 0
        chunk_count = 0
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks")
            for doc in self.workspace.documents.values():
                doc_count += 1
                for ch in chunk_document(
                    doc,
                    chunk_size=self.config.chunk_size,
                    overlap=self.config.chunk_overlap,
                ):
                    conn.execute(
                        """
                        INSERT INTO chunks (rel_path, title, section, fmt, heading, content)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            doc.rel_path,
                            doc.title,
                            doc.section,
                            doc.fmt,
                            ch["heading"],
                            ch["content"],
                        ),
                    )
                    chunk_count += 1
            conn.commit()
        return {"documents": doc_count, "chunks": chunk_count}

    def _ensure_indexed(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM chunks").fetchone()
            if not row or row["c"] == 0:
                self.rebuild_index()

    def search(
        self,
        query: str,
        top_k: int | None = None,
        section: str | None = None,
    ) -> list[SearchHit]:
        """Hybrid local search using Thai/English TF-IDF cosine similarity + exact substring boost."""
        query = query.strip()
        if not query:
            return []
        self._ensure_indexed()
        k = top_k or self.config.top_k

        with self._connect() as conn:
            if section in {"manuscript", "wiki"}:
                rows = conn.execute(
                    "SELECT * FROM chunks WHERE section = ?", (section,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM chunks").fetchall()

        if not rows:
            return []

        q_tokens = tokenize_hybrid(query)
        if not q_tokens:
            return []
        q_counts = Counter(q_tokens)

        # Build corpus TF and DF
        doc_counters: list[Counter[str]] = []
        df: Counter[str] = Counter()
        for r in rows:
            combined = f"{r['title']} {r['heading']} {r['content']}"
            toks = tokenize_hybrid(combined)
            c = Counter(toks)
            doc_counters.append(c)
            for term in c.keys():
                df[term] += 1

        total_docs = len(rows)
        q_lower = query.lower()
        scored: list[SearchHit] = []

        # Query vector norm
        q_weights: dict[str, float] = {}
        for term, tf in q_counts.items():
            idf = math.log((total_docs + 1) / (df.get(term, 0) + 1)) + 1.0
            q_weights[term] = (1.0 + math.log(tf)) * idf
        q_norm = math.sqrt(sum(w * w for w in q_weights.values())) or 1.0

        for row, c in zip(rows, doc_counters):
            dot = 0.0
            d_norm_sq = 0.0
            for term, tf in c.items():
                idf = math.log((total_docs + 1) / (df.get(term, 0) + 1)) + 1.0
                w = (1.0 + math.log(tf)) * idf
                d_norm_sq += w * w
                if term in q_weights:
                    dot += w * q_weights[term]

            cosine = dot / ((math.sqrt(d_norm_sq) or 1.0) * q_norm)

            # Exact substring & title boost
            boost = 0.0
            content_lower = row["content"].lower()
            title_lower = row["title"].lower()
            heading_lower = row["heading"].lower()
            if q_lower in content_lower:
                boost += 0.35
            if q_lower in title_lower or q_lower in heading_lower:
                boost += 0.25

            score = round(cosine + boost, 4)
            if score > 0.02:
                snippet = row["content"]
                if len(snippet) > 280:
                    snippet = snippet[:277].rstrip() + "..."
                scored.append(
                    SearchHit(
                        chunk_id=row["id"],
                        rel_path=row["rel_path"],
                        title=row["title"],
                        section=row["section"],
                        fmt=row["fmt"],
                        heading=row["heading"],
                        snippet=snippet,
                        score=score,
                    )
                )

        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:k]

    def ask(self, question: str, top_k: int | None = None, use_ai: bool = True) -> dict[str, Any]:
        """Answer a question using retrieved local chunks (+ optional Gemini API synthesis)."""
        hits = self.search(question, top_k=top_k)
        sources = [
            {
                "rel_path": h.rel_path,
                "title": h.title,
                "section": h.section,
                "fmt": h.fmt,
                "heading": h.heading,
                "snippet": h.snippet,
                "score": h.score,
            }
            for h in hits
        ]

        if not hits:
            return {
                "mode": "local",
                "answer": "ไม่พบข้อมูลที่เกี่ยวข้องในต้นฉบับหรือฐานความรู้ Wiki",
                "sources": [],
            }

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if use_ai and api_key:
            try:
                from google import genai  # type: ignore

                context_block = "\n\n".join(
                    f"[Source {i + 1}: {h.title} ({h.rel_path} > {h.heading})]\n{h.snippet}"
                    for i, h in enumerate(hits)
                )
                prompt = (
                    "คุณคือผู้ช่วยเขียนหนังสือ ตอบคำถามต่อไปนี้โดยอ้างอิงจากบริบทในหนังสือและ Wiki ที่ให้มาเท่านั้น "
                    "ระบุแหล่งที่มาเป็นชื่อไฟล์หรือหัวข้อให้ชัดเจน ตอบกระชับเป็นภาษาเดียวกับคำถาม\n\n"
                    f"บริบท:\n{context_block}\n\n"
                    f"คำถาม: {question}"
                )
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=self.config.gemini_model,
                    contents=prompt,
                )
                return {
                    "mode": f"gemini ({self.config.gemini_model})",
                    "answer": (response.text or "").strip(),
                    "sources": sources,
                }
            except Exception as exc:
                # Graceful fallback to local mode
                fallback_note = f"(ไม่สามารถเชื่อมต่อ Gemini API ได้: {exc} — แสดงผลจาก Local Mini RAG แทน)\n\n"
                return {
                    "mode": "local-fallback",
                    "answer": fallback_note + self._format_local_summary(hits),
                    "sources": sources,
                }

        return {
            "mode": "local",
            "answer": self._format_local_summary(hits),
            "sources": sources,
        }

    @staticmethod
    def _format_local_summary(hits: list[SearchHit]) -> str:
        lines = ["พบเนื้อหาที่เกี่ยวข้องจากคลังหนังสือและ Wiki (Local Mini RAG):"]
        for i, h in enumerate(hits, 1):
            lines.append(f"{i}. [{h.title} — {h.heading}] ({h.rel_path}): {h.snippet}")
        return "\n".join(lines)
