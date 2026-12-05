from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager
from app.document_loader import load_text_files
from app.chunker import chunk_document
from app.vector_store import VectorStore
from app.rag_pipeline import RAGPipeline
from app.reranker import MODEL_NAME, build_reranker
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    version_paths, default_version = resolve_version_paths()
    chunking = CHUNKING
    if version_paths and "RAG_CHUNKING" not in os.environ:
        chunking = "markdown_tokens"
    store = VectorStore()
    version_stores = {}
    if default_version is None:
        document_stats = build_document_index(store, SOURCE_PATHS, chunking)
    else:
        document_stats = []
        for version, paths in version_paths.items():
            version_store = store if version == default_version else VectorStore(model=store.model)
            version_stores[version] = version_store
            document_stats.extend(build_document_index(version_store, paths, chunking, version))
    app.state.chunking = chunking
    app.state.document_stats = {
        "document_count": len(document_stats),
        "chunk_count": sum(item["chunk_count"] for item in document_stats),
        "documents": document_stats,
    }
    reranker = build_reranker() if os.getenv("RAG_RERANK") == "1" else None
    app.state.pipeline = RAGPipeline(
        store, version_stores=version_stores, default_version=default_version, reranker=reranker,
    )
    app.state.model = store.model
    app.state.index = store.index
    print("RAG 初始化完成")
    yield


app = FastAPI(title="RAG QA System", lifespan=lifespan)


class QueryRequest(BaseModel):
    question: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)
    version: str | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/config")
def config():
    pipeline = app.state.pipeline
    result = {
        "sources": [document["source"] for document in app.state.document_stats["documents"]],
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
            "dimension": app.state.index.d,
        }
    }
    if pipeline.default_version is not None:
        result["versions"] = list(pipeline.version_stores)
        result["default_version"] = pipeline.default_version
    return result

@app.get("/documents")
def documents():
    return app.state.document_stats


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
    )


@app.post("/query")
def query(request: QueryRequest):
    try:
        return app.state.pipeline.ask(
            question=request.question,
            top_k=request.top_k,
            version=request.version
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
