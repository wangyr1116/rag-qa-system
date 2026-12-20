from __future__ import annotations

import hashlib
import json
import sqlite3
from threading import RLock
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.chunker import chunk_document


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_doc_id(source: str) -> str:
    return "doc_" + hashlib.sha1(source.encode("utf-8")).hexdigest()[:16]


class KnowledgeRepository:
    """SQLite 文档/chunk 元数据事实源。

    FAISS 与 BM25 都是可从本表重建的派生索引，因此这里不尝试做跨存储分布式事务；
    文档替换在一个 SQLite 事务内完成，进程崩溃后可依据本表重建内存索引。
    """

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL UNIQUE,
                    title TEXT,
                    version TEXT,
                    domain TEXT,
                    source_type TEXT,
                    source_url TEXT,
                    content_hash TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(doc_id, chunk_index)
                );

                CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id);
                CREATE INDEX IF NOT EXISTS idx_documents_filters
                    ON documents(domain, version, source_type, status);
                """
            )

    @staticmethod
    def _document_row_to_dict(row: sqlite3.Row) -> dict:
        return {key: row[key] for key in row.keys()}

    def get_document(self, doc_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
        return self._document_row_to_dict(row) if row else None

    def get_document_by_source(self, source: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE source = ?", (source,)
            ).fetchone()
        return self._document_row_to_dict(row) if row else None

    def list_documents(self, *, include_deleted: bool = False) -> list[dict]:
        sql = "SELECT * FROM documents"
        if not include_deleted:
            sql += " WHERE status = 'active'"
        sql += " ORDER BY source"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._document_row_to_dict(row) for row in rows]

    def replace_document(
        self,
        *,
        source: str,
        content: str,
        chunks: list[str],
        title: str | None = None,
        version: str | None = None,
        domain: str | None = None,
        source_type: str | None = None,
        source_url: str | None = None,
        force: bool = False,
    ) -> dict:
        if not source or not source.strip():
            raise ValueError("source 不能为空")
        if not content.strip():
            raise ValueError("文档内容不能为空")
        if not chunks:
            raise ValueError("切块结果不能为空")

        doc_id = stable_doc_id(source)
        content_hash = sha256_text(content)
        now = utc_now()
        existing = self.get_document_by_source(source)

        if (
            not force
            and existing
            and existing["doc_id"] == doc_id
            and existing["content_hash"] == content_hash
            and existing["status"] == "active"
            and existing["chunk_count"] == len(chunks)
            and all(existing[k] == v for k, v in {"title": title, "version": version, "domain": domain, "source_type": source_type, "source_url": source_url}.items())
        ):
            return {**existing, "changed": False}

        metadata_base = {
            "doc_id": doc_id,
            "source": source,
            "title": title,
            "version": version,
            "domain": domain,
            "source_type": source_type,
            "source_url": source_url,
        }

        with self.connect() as conn:
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            if existing:
                conn.execute(
                    """
                    UPDATE documents
                    SET title=?, version=?, domain=?, source_type=?, source_url=?,
                        content_hash=?, status='active', chunk_count=?, updated_at=?
                    WHERE doc_id=?
                    """,
                    (
                        title,
                        version,
                        domain,
                        source_type,
                        source_url,
                        content_hash,
                        len(chunks),
                        now,
                        doc_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO documents (
                        doc_id, source, title, version, domain, source_type,
                        source_url, content_hash, status, chunk_count,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
                    """,
                    (
                        doc_id,
                        source,
                        title,
                        version,
                        domain,
                        source_type,
                        source_url,
                        content_hash,
                        len(chunks),
                        now,
                        now,
                    ),
                )

            for index, chunk in enumerate(chunks):
                chunk_hash = sha256_text(chunk)[:12]
                chunk_id = f"{doc_id}:{index:04d}:{chunk_hash}"
                metadata = {
                    **metadata_base,
                    "chunk_id": chunk_id,
                    "chunk_index": index,
                    "content_hash": chunk_hash,
                    "updated_at": now,
                }
                conn.execute(
                    """
                    INSERT INTO chunks (
                        chunk_id, doc_id, chunk_index, content,
                        content_hash, metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk_id,
                        doc_id,
                        index,
                        chunk,
                        chunk_hash,
                        json.dumps(metadata, ensure_ascii=False),
                        now,
                    ),
                )

        saved = self.get_document(doc_id)
        assert saved is not None
        return {**saved, "changed": True}

    def delete_document(self, doc_id: str) -> bool:
        existing = self.get_document(doc_id)
        if existing is None or existing["status"] == "deleted":
            return False
        with self.connect() as conn:
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            conn.execute(
                "UPDATE documents SET status='deleted', chunk_count=0, updated_at=? WHERE doc_id=?",
                (utc_now(), doc_id),
            )
        return True

    def active_chunks(self) -> list[dict]:
        sql = """
            SELECT c.chunk_id, c.doc_id, c.chunk_index, c.content,
                   c.metadata_json, d.source, d.title, d.version, d.domain,
                   d.source_type, d.source_url, d.content_hash AS document_hash,
                   d.updated_at
            FROM chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE d.status = 'active'
            ORDER BY d.source, c.chunk_index
        """
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()

        result = []
        for row in rows:
            metadata = json.loads(row["metadata_json"])
            metadata.update(
                {
                    "doc_id": row["doc_id"],
                    "title": row["title"],
                    "version": row["version"],
                    "domain": row["domain"],
                    "source_type": row["source_type"],
                    "source_url": row["source_url"],
                    "document_hash": row["document_hash"],
                    "updated_at": row["updated_at"],
                }
            )
            result.append(
                {
                    "chunk_id": row["chunk_id"],
                    "doc_id": row["doc_id"],
                    "chunk_index": row["chunk_index"],
                    "content": row["content"],
                    "source": row["source"],
                    "metadata": metadata,
                }
            )
        return result


class KnowledgeService:
    def __init__(
        self,
        repository: KnowledgeRepository,
        vector_store,
        *,
        chunk_strategy: str = "fixed",
        chunk_size: int = 150,
        chunk_overlap: int = 30,
    ):
        self.repo = repository
        self.store = vector_store
        self.lock = RLock()
        if hasattr(self.store, "lock"):
            self.store.lock = self.lock
        self.chunk_strategy = chunk_strategy
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def _chunk(self, content: str) -> list[str]:
        count_tokens = None
        max_tokens = None
        model = getattr(self.store, "model", None)
        tokenizer = getattr(model, "tokenizer", None)
        if tokenizer is not None and hasattr(model, "max_seq_length"):
            def count_tokens(text: str) -> int:
                return len(tokenizer.encode(text, truncation=False))

            max_tokens = model.max_seq_length
        return chunk_document(
            content,
            strategy=self.chunk_strategy,
            chunk_size=self.chunk_size,
            overlap=self.chunk_overlap,
            count_tokens=count_tokens,
            max_tokens=max_tokens,
        )

    def rebuild_index(self) -> int:
        with self.lock:
            try:
                return self._rebuild_index()
            except Exception:
                # A failed rebuild must never serve previous evidence as current.
                self.store.generation = uuid4().hex
                self.store.index = None
                self.store.lexical_index = None
                raise

    def _rebuild_index(self) -> int:
        records = self.repo.active_chunks()
        if not records:
            # 保留空 store 状态；首次写入前检索会得到明确的“索引未构建”。
            self.store.generation = uuid4().hex
            self.store.index = None
            self.store.lexical_index = None
            self.store.text_chunks = []
            self.store.sources = []
            self.store.chunk_ids = []
            self.store.metadatas = []
            return 0

        self.store.build_index(
            [item["content"] for item in records],
            [item["source"] for item in records],
            chunk_ids=[item["chunk_id"] for item in records],
            metadatas=[item["metadata"] for item in records],
        )
        return len(records)

    def ingest_content(
        self,
        *,
        source: str,
        content: str,
        title: str | None = None,
        version: str | None = None,
        domain: str | None = None,
        source_type: str | None = None,
        source_url: str | None = None,
        force: bool = False,
    ) -> dict:
        with self.lock:
            chunks = self._chunk(content)
            document = self.repo.replace_document(
                source=source,
                content=content,
                chunks=chunks,
                title=title,
                version=version,
                domain=domain,
                source_type=source_type,
                source_url=source_url,
                force=force,
            )
            # 即使内容未变化也重建一次，保证 API 进程内索引与 SQLite 一致。
            chunk_count = self.rebuild_index()
            return {**document, "indexed_chunk_count": chunk_count}

    def ingest_file(
        self,
        path: str | Path,
        *,
        source: str | None = None,
        **metadata,
    ) -> dict:
        file_path = Path(path)
        content = file_path.read_text(encoding="utf-8")
        return self.ingest_content(source=source or str(file_path), content=content, **metadata)

    def delete_document(self, doc_id: str) -> bool:
        with self.lock:
            deleted = self.repo.delete_document(doc_id)
            if deleted:
                self.rebuild_index()
            return deleted
