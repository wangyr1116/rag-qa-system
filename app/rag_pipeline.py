from contextlib import nullcontext
from app.prompts import build_qa_prompt
from app.llm_client import LLMClient
from app.citations import find_valid_citations
from time import perf_counter
from app.fusion import fuse_rankings
from app.reranker import rerank_candidates
class RAGPipeline:
    def __init__(self, vector_store, llm_client=None, *, version_stores=None, default_version=None, reranker=None, cache=None):
        self.vector_store = vector_store
        self.llm_client = llm_client
        self.version_stores = version_stores or {}
        if default_version is not None and default_version not in self.version_stores:
            raise ValueError(f"Unknown default version: {default_version}")
        self.default_version = default_version
        self.reranker = reranker
        self.cache = cache

    def retrieve(
        self,
        question: str,
        top_k: int = 3,
        *,
        version: str | None = None,
        filters: dict | None = None,
    ) -> list:
        selected_version = self.default_version if version is None else version
        store = self.vector_store
        if selected_version is not None:
            store = self.version_stores.get(selected_version)
            if store is None:
                return []
        options = {"filters": filters} if filters else {}
        with getattr(store, "lock", nullcontext()):
            key = None
            if self.cache is not None:
                key = self.cache.key(store.generation, question, top_k, selected_version,
                                     filters, self.reranker is not None)
                cached = self.cache.get(key)
                if cached is not None:
                    return cached
            rankings = {
                "vector": store.search(question, top_k=10, **options),
                "lexical": store.search_lexical(question, top_k=10, **options),
            }
            if self.reranker is None:
                results = fuse_rankings(rankings, top_k=top_k)
            else:
                candidates = fuse_rankings(rankings, top_k=max(10, top_k))
                results = rerank_candidates(self.reranker, question, candidates, top_k) if candidates else []
            if key is not None:
                self.cache.set(key, results)
            return results

    def prepare(
        self,
        question: str,
        top_k: int = 3,
        *,
        version: str | None = None,
        filters: dict | None = None,
    ) -> dict:
        results = self.retrieve(
            question, top_k=top_k, version=version, filters=filters
        )
        contexts = [
            (
                f"[source: {item['source']}, "
                f"chunk_id: {item['chunk_id']}]\n"
                f"{item['chunk']}"
            )
            for item in results
        ]
        prompt = build_qa_prompt(question, contexts)
        return {"question": question, "sources": results, "prompt": prompt}

    def ask(
        self,
        question: str,
        top_k: int = 3,
        *,
        version: str | None = None,
        filters: dict | None = None,
    ) -> dict:
        started = perf_counter()
        prepared = self.prepare(
            question, top_k=top_k, version=version, filters=filters
        )
        prepared_at = perf_counter()
        if self.llm_client is None:
            self.llm_client = LLMClient()
        answer = self.llm_client.generate(prepared["prompt"])
        generated_at = perf_counter()
        citations = find_valid_citations(
            answer,
            prepared["sources"],
        )
        timings_ms = {
            "prepare": round((prepared_at - started) * 1000, 1),
            "generation": round((generated_at - prepared_at) * 1000, 1),
            "total": round((perf_counter() - started) * 1000, 1),
        }
        return {
            "question": question,
            "answer": answer,
            "sources": prepared["sources"],
            "citations": citations,
            "timings_ms": timings_ms,
        }
