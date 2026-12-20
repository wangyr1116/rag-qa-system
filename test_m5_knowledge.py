import math

from app.knowledge import KnowledgeRepository, KnowledgeService
from app.vector_store import VectorStore, tokenize_text


class FakeTokenizer:
    max_seq_length = 512

    def encode(self, text, truncation=False):
        return [index + 1 for index, _ in enumerate(tokenize_text(text)[: self.max_seq_length])]

    def __call__(self, texts, padding=False, truncation=False):
        return {"input_ids": [self.encode(text) for text in texts]}


class FakeEmbeddingModel:
    max_seq_length = 512

    def __init__(self):
        self.tokenizer = FakeTokenizer()

    def encode(self, texts, convert_to_numpy=True):
        if isinstance(texts, str):
            texts = [texts]
        vectors = []
        for text in texts:
            counts = [0.0] * 32
            for token in tokenize_text(text):
                bucket = hash(token) % len(counts)
                counts[bucket] += 1.0
            norm = math.sqrt(sum(value * value for value in counts)) or 1.0
            vectors.append([value / norm for value in counts])
        return vectors


def build_service(tmp_path, strategy="paragraph"):
    repo = KnowledgeRepository(tmp_path / "knowledge.db")
    store = VectorStore(model=FakeEmbeddingModel())
    service = KnowledgeService(
        repo,
        store,
        chunk_strategy=strategy,
        chunk_size=120,
        chunk_overlap=20,
    )
    return repo, store, service


def test_tokenizer_supports_chinese_error_codes():
    tokens = tokenize_text("REFUND_AMOUNT_EXCEEDED 超额退款")
    assert "refund_amount_exceeded" in tokens
    assert "超额" in tokens
    assert "退" in tokens


def test_duplicate_content_is_not_rechunked(tmp_path):
    repo, store, service = build_service(tmp_path)
    content = "# 退款规则\n\n超额退款返回 REFUND_AMOUNT_EXCEEDED。"

    first = service.ingest_content(
        source="runbook.md",
        content=content,
        domain="refund",
        source_type="runbook",
    )
    second = service.ingest_content(
        source="runbook.md",
        content=content,
        domain="refund",
        source_type="runbook",
    )

    assert first["changed"] is True
    assert second["changed"] is False
    assert first["chunk_count"] == second["chunk_count"]
    assert len(store.text_chunks) == first["chunk_count"]


def test_document_update_replaces_old_chunks(tmp_path):
    repo, store, service = build_service(tmp_path)
    service.ingest_content(
        source="policy.md",
        content="旧规则：超时后可以直接生成新的幂等键再次退款。",
        domain="refund",
    )

    updated = service.ingest_content(
        source="policy.md",
        content="新规则：超时后必须使用原幂等键查询，禁止生成新键。",
        domain="refund",
    )

    assert updated["changed"] is True
    results = store.search_lexical("新的幂等键查询", top_k=5)
    assert results
    assert all("直接生成新的幂等键再次退款" not in item["chunk"] for item in results)
    assert any("禁止生成新键" in item["chunk"] for item in results)
    assert repo.active_chunks()[0]["metadata"]["doc_id"] == updated["doc_id"]


def test_delete_document_removes_searchable_chunks(tmp_path):
    repo, store, service = build_service(tmp_path)
    document = service.ingest_content(
        source="delete-me.md",
        content="ORDER_NOT_FOUND 表示订单不存在，请核对环境和订单号。",
        domain="refund",
    )

    assert service.delete_document(document["doc_id"]) is True
    assert repo.active_chunks() == []
    assert store.text_chunks == []
    assert repo.get_document(document["doc_id"])["status"] == "deleted"


def test_metadata_filter_only_returns_requested_domain(tmp_path):
    _, store, service = build_service(tmp_path)
    service.ingest_content(
        source="refund.md",
        content="REFUND_RESULT_UNKNOWN 表示退款结果未知，应先按原幂等键查询。",
        domain="refund",
        source_type="runbook",
    )
    service.ingest_content(
        source="rag.md",
        content="RAG retrieval should preserve source metadata and chunk ids.",
        domain="rag",
        source_type="note",
    )

    refund_results = store.search_lexical("幂等键查询", top_k=10, filters={"domain": "refund"})
    assert refund_results
    assert all(item["domain"] == "refund" for item in refund_results)
    assert all(item["metadata"]["source_type"] == "runbook" for item in refund_results)

    rag_results = store.search("source metadata", top_k=10, filters={"domain": "rag"})
    assert rag_results
    assert all(item["domain"] == "rag" for item in rag_results)


def test_index_rebuilds_from_sqlite_after_restart(tmp_path):
    db_path = tmp_path / "knowledge.db"
    repo = KnowledgeRepository(db_path)
    first_service = KnowledgeService(
        repo, VectorStore(model=FakeEmbeddingModel()), chunk_strategy="paragraph"
    )
    first_service.ingest_content(
        source="restart.md",
        content="INVALID_ORDER_STATUS 表示当前订单状态不允许退款。",
        domain="refund",
    )

    restarted_repo = KnowledgeRepository(db_path)
    restarted_store = VectorStore(model=FakeEmbeddingModel())
    restarted_service = KnowledgeService(
        restarted_repo, restarted_store, chunk_strategy="paragraph"
    )
    chunk_count = restarted_service.rebuild_index()

    assert chunk_count >= 1
    results = restarted_store.search_lexical("INVALID_ORDER_STATUS", top_k=3)
    assert results
    assert results[0]["source"] == "restart.md"
    assert results[0]["chunk_id"].startswith("doc_")


def test_metadata_only_update_and_empty_search(tmp_path):
    repo, store, service = build_service(tmp_path)
    first = service.ingest_content(source="policy.md", content="refund status", domain="old")
    updated = service.ingest_content(source="policy.md", content="refund status", domain="new")
    assert updated["changed"]
    assert not store.search("refund", filters={"domain": "old"})
    assert store.search("refund", filters={"domain": "new"})
    assert service.delete_document(first["doc_id"])
    assert not service.delete_document(first["doc_id"])
    assert repo.list_documents(include_deleted=True)
    assert not store.search("refund")
    assert not store.search_lexical("refund")


def test_redis_cache_generation_and_failure(tmp_path):
    from app.retrieval_cache import RetrievalCache
    from app.rag_pipeline import RAGPipeline

    class FakeRedis:
        def __init__(self):
            self.values = {}
            self.failed = False
        def get(self, key):
            if self.failed:
                raise ConnectionError("offline")
            return self.values.get(key)
        def set(self, key, value, ex):
            if self.failed:
                raise ConnectionError("offline")
            assert ex == 120
            self.values[key] = value

    _, store, service = build_service(tmp_path)
    client = FakeRedis()
    pipeline = RAGPipeline(store, cache=RetrievalCache(client))
    service.ingest_content(source="policy.md", content="refund old rule")
    first = pipeline.retrieve("refund")
    assert first and pipeline.retrieve("refund") == first
    assert len(client.values) == 1
    service.ingest_content(source="policy.md", content="refund new rule")
    updated = pipeline.retrieve("refund")
    assert "new rule" in updated[0]["chunk"]
    assert len(client.values) == 2
    client.failed = True
    assert pipeline.retrieve("refund") == updated
    assert service.delete_document(service.repo.list_documents()[0]["doc_id"])
    assert pipeline.retrieve("refund") == []
