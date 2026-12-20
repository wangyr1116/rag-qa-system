from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager
from app.document_loader import load_text_files
from app.chunker import chunk_document
from app.vector_store import VectorStore
from app.rag_pipeline import RAGPipeline
from app.retrieval_cache import RetrievalCache
from app.reranker import MODEL_NAME, build_reranker
from app.knowledge import KnowledgeRepository, KnowledgeService
from app.trace_context import instrument_fastapi
from pathlib import Path
import os
from fastapi.responses import FileResponse
from app.settings import (
    CHUNKING,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    SOURCE_PATHS,
    resolve_version_paths,
)
from openai import (
    APITimeoutError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)

def build_document_index(store, source_paths, chunking, version=None):
    documents = load_text_files(source_paths)
    def count_tokens(text: str) -> int:
        token_ids = store.model.tokenizer.encode(
            text,
            truncation=False,
        )
        return len(token_ids)
    all_chunks = []
    all_sources = []
    document_stats = []

    for source, text in documents:
        document_chunks = chunk_document(
            text,
            strategy=chunking,
            chunk_size=CHUNK_SIZE,
            overlap=CHUNK_OVERLAP,
            count_tokens=count_tokens,
            max_tokens=store.model.max_seq_length
        )

        all_chunks.extend(document_chunks)
        all_sources.extend([source] * len(document_chunks))
        stats = {"source": source, "chunk_count": len(document_chunks)}
        if version is not None:
            stats["version"] = version
        document_stats.append(stats)
    store.build_index(all_chunks, sources=all_sources)
    return document_stats


def infer_document_metadata(source: str) -> dict:
    normalized = source.replace("\\", "/").lower()
    if normalized.endswith("local_refund_runbook.md"):
        return {
            "title": "本地退款沙箱排障手册",
            "domain": "refund",
            "source_type": "local_runbook",
            "version": "local-current",
        }
    if normalized.endswith("external_refund_sources.md"):
        return {
            "title": "外部公开支付文档摘录与边界",
            "domain": "refund",
            "source_type": "external_sources",
            "version": "external-research",
        }
    if normalized.endswith("rag_operations.txt"):
        return {
            "title": "RAG 元数据与检索质量说明",
            "domain": "rag",
            "source_type": "operations_note",
            "version": "local-current",
        }
    return {
        "title": Path(source).stem,
        "domain": "general",
        "source_type": "sample",
        "version": "local-current",
    }


def build_knowledge_index(store, chunking: str):
    """启用 SQLite 元数据事实源；首次启动从既有文本语料受控导入。"""
    db_path = os.getenv("RAG_KNOWLEDGE_DB", "data/m5_knowledge.db")
    repository = KnowledgeRepository(db_path)
    service = KnowledgeService(
        repository,
        store,
        chunk_strategy=chunking,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
    )

    if not repository.list_documents(include_deleted=True):
        documents = load_text_files(SOURCE_PATHS)
        for source, text in documents:
            chunks = service._chunk(text)
            repository.replace_document(
                source=source,
                content=text,
                chunks=chunks,
                **infer_document_metadata(source),
            )

    chunk_count = service.rebuild_index()
    document_stats = [
        {
            "source": doc["source"],
            "title": doc["title"],
            "version": doc["version"],
            "domain": doc["domain"],
            "source_type": doc["source_type"],
            "source_url": doc["source_url"],
            "chunk_count": doc["chunk_count"],
            "updated_at": doc["updated_at"],
        }
        for doc in repository.list_documents()
    ]
    return service, document_stats, chunk_count


@asynccontextmanager
async def lifespan(app: FastAPI):
    version_paths, default_version = resolve_version_paths()
    chunking = CHUNKING
    if version_paths and "RAG_CHUNKING" not in os.environ:
        chunking = "markdown_tokens"
    store = VectorStore()
    version_stores = {}
    knowledge_service = None
    knowledge_enabled = (
        os.getenv("RAG_KNOWLEDGE_PERSIST", "").strip() == "1"
        or os.getenv("RAG_CORPUS", "").strip() == "refund"
    )
    if default_version is not None:
        document_stats = []
        for version, paths in version_paths.items():
            version_store = store if version == default_version else VectorStore(model=store.model)
            version_stores[version] = version_store
            document_stats.extend(build_document_index(version_store, paths, chunking, version))
    elif knowledge_enabled:
        knowledge_service, document_stats, _ = build_knowledge_index(store, chunking)
    else:
        document_stats = build_document_index(store, SOURCE_PATHS, chunking)
    app.state.knowledge_service = knowledge_service
    app.state.chunking = chunking
    app.state.document_stats = {
        "document_count": len(document_stats),
        "chunk_count": sum(item["chunk_count"] for item in document_stats),
        "documents": document_stats,
    }
    reranker = build_reranker() if os.getenv("RAG_RERANK") == "1" else None
    app.state.pipeline = RAGPipeline(
        store, version_stores=version_stores, default_version=default_version, reranker=reranker, cache=RetrievalCache.from_env(),
    )
    app.state.model = store.model
    app.state.index = store.index
    print("RAG 初始化完成")
    yield


app = FastAPI(title="RAG QA System", lifespan=lifespan)
instrument_fastapi(app)


class QueryRequest(BaseModel):
    question: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)
    version: str | None = None
    domain: str | None = None
    source_type: str | None = None
    source: str | None = None
    metadata_filters: dict[str, str] | None = None


class KnowledgeDocumentRequest(BaseModel):
    source: str = Field(min_length=1)
    content: str = Field(min_length=1)
    title: str | None = None
    version: str | None = None
    domain: str | None = None
    source_type: str | None = None
    source_url: str | None = None
    force: bool = False


def extract_filters(request: QueryRequest) -> dict:
    filters = dict(request.metadata_filters or {})
    for key in ("domain", "source_type", "source"):
        value = getattr(request, key)
        if value:
            filters[key] = value
    return {key: value for key, value in filters.items() if value}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/config")
def config():
    pipeline = app.state.pipeline
    result = {
        "sources": [document["source"] for document in documents()["documents"]],
        "chunking": app.state.chunking,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "retrieval": {
            "strategy": "hybrid_rrf_rerank" if pipeline.reranker is not None else "hybrid_rrf",
            "rerank_model": MODEL_NAME if pipeline.reranker is not None else None,
            "candidate_k_per_channel": 10,
            "rrf_constant": 60,
            "default_top_k": 3,
        },
        "embedding": {
            "max_seq_length": app.state.model.max_seq_length,
            "dimension": app.state.model.get_sentence_embedding_dimension(),
        }
    }
    if pipeline.default_version is not None:
        result["versions"] = list(pipeline.version_stores)
        result["default_version"] = pipeline.default_version
    result["knowledge_persistence"] = {
        "enabled": app.state.knowledge_service is not None,
        "db_path": os.getenv("RAG_KNOWLEDGE_DB", "data/m5_knowledge.db"),
        "metadata_fields": [
            "doc_id", "title", "version", "domain", "source_type", "source_url", "updated_at"
        ],
    }
    return result

@app.get("/documents")
def documents():
    service = app.state.knowledge_service
    if service is not None:
        docs = service.repo.list_documents()
        return {"document_count": len(docs), "chunk_count": sum(doc["chunk_count"] for doc in docs), "documents": docs}
    return app.state.document_stats


def require_knowledge_service():
    service = getattr(app.state, "knowledge_service", None)
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="当前运行模式未启用 SQLite 知识库持久化；请使用 RAG_CORPUS=refund 或 RAG_KNOWLEDGE_PERSIST=1 启动。",
        )
    return service


@app.get("/knowledge/documents")
def knowledge_documents():
    service = require_knowledge_service()
    return {"documents": service.repo.list_documents()}


@app.post("/knowledge/documents")
def upsert_knowledge_document(request: KnowledgeDocumentRequest):
    service = require_knowledge_service()
    try:
        document = service.ingest_content(**request.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    app.state.document_stats = {
        "document_count": len(service.repo.list_documents()),
        "chunk_count": sum(doc["chunk_count"] for doc in service.repo.list_documents()),
        "documents": [
            {
                "source": doc["source"],
                "title": doc["title"],
                "version": doc["version"],
                "domain": doc["domain"],
                "source_type": doc["source_type"],
                "chunk_count": doc["chunk_count"],
                "updated_at": doc["updated_at"],
            }
            for doc in service.repo.list_documents()
        ],
    }
    return document


@app.delete("/knowledge/documents/{doc_id}")
def delete_knowledge_document(doc_id: str):
    service = require_knowledge_service()
    deleted = service.delete_document(doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="文档不存在或已删除")
    return {"deleted": True, "doc_id": doc_id}


@app.post("/knowledge/reindex")
def reindex_knowledge():
    service = require_knowledge_service()
    chunk_count = service.rebuild_index()
    return {"reindexed": True, "chunk_count": chunk_count}


@app.get("/")
def root():
    page = Path(__file__).resolve().parent / "static" / "index.html"
    return FileResponse(page)

@app.post("/search")
def search(request: QueryRequest):
    results = app.state.pipeline.retrieve(
        question=request.question,
        top_k=request.top_k,
        version=request.version,
        filters=extract_filters(request),
    )

    return {
        "question": request.question,
        "results": results,
        "requested_top_k":request.top_k,
        "returned_count":len(results),
    }


@app.post("/prepare")
def prepare(request: QueryRequest):
    return app.state.pipeline.prepare(
        question=request.question,
        top_k=request.top_k,
        version=request.version,
        filters=extract_filters(request),
    )


@app.post("/query")
def query(request: QueryRequest):
    try:
        return app.state.pipeline.ask(
            question=request.question,
            top_k=request.top_k,
            version=request.version,
            filters=extract_filters(request),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=503,
            detail=str(error),
        ) from error
    except APITimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="生成服务响应超时，请稍后重试",
        ) from error
    except APIConnectionError as error:
        raise HTTPException(
            status_code=503,
            detail="暂时无法连接生成服务，请稍后重试",
        ) from error
    except RateLimitError as error:
        raise HTTPException(
            status_code=503,
            detail="生成服务当前受限，请稍后重试",
        ) from error
    except APIStatusError as error:
        raise HTTPException(
            status_code=502,
            detail="生成服务返回错误，请检查服务配置或稍后重试",
        ) from error
