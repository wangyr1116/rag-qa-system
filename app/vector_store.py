import re
from threading import RLock
from uuid import uuid4

import numpy as np
import faiss
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer


def tokenize_text(text: str) -> list[str]:
    """英文/数字按词切分，中文补充单字和相邻二元组。

    教学退款语料包含大量中文错误码和业务词。仅使用 ``\\w+`` 时，连续中文会被
    当成一个很长的 token，BM25 几乎无法按错误码、订单状态等局部词命中。
    """
    lowered = text.lower()
    tokens = re.findall(r"[a-z0-9_]+", lowered)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    for run in cjk_runs:
        tokens.extend(list(run))
        if len(run) >= 2:
            tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    return tokens


class VectorStore:
    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2", *, model=None):
        self.lock = RLock()
        self.generation = uuid4().hex
        self.model = model if model is not None else SentenceTransformer(model_name)
        self.index = None
        self.text_chunks: list[str] = []
        self.sources: list[str] = []
        self.chunk_ids: list[str | int] = []
        self.metadatas: list[dict] = []
        self.lexical_index = None

    def validate_chunk_lengths(self, chunks: list[str]) -> None:
        encoded = self.model.tokenizer(
            chunks,
            padding=False,
            truncation=False,
        )
        limit = self.model.max_seq_length
        oversized = []

        for index, token_ids in enumerate(encoded["input_ids"]):
            token_count = len(token_ids)
            if token_count > limit:
                oversized.append((index, token_count))

        if oversized:
            examples = oversized[:5]
            raise ValueError(
                f"有 {len(oversized)} 个文本块超过 {limit} token；"
                f"前5个块的编号与长度：{examples}。请先调整切块。"
            )

    def build_index(
        self,
        chunks: list[str],
        sources: list[str],
        *,
        chunk_ids: list[str | int] | None = None,
        metadatas: list[dict] | None = None,
    ) -> None:
        if not chunks:
            raise ValueError("chunks cannot be empty")
        if len(chunks) != len(sources):
            raise ValueError("chunks and sources must have the same length")
        if chunk_ids is not None and len(chunk_ids) != len(chunks):
            raise ValueError("chunk_ids and chunks must have the same length")
        if metadatas is not None and len(metadatas) != len(chunks):
            raise ValueError("metadatas and chunks must have the same length")

        self.validate_chunk_lengths(chunks)
        self.text_chunks = chunks
        self.sources = sources
        self.chunk_ids = list(chunk_ids) if chunk_ids is not None else list(range(len(chunks)))
        self.metadatas = [dict(item or {}) for item in (metadatas or [{} for _ in chunks])]

        embeddings = np.asarray(
            self.model.encode(chunks, convert_to_numpy=True), dtype="float32"
        )
        dimension = embeddings.shape[1]
        self.index = faiss.IndexFlatL2(dimension)
        self.index.add(embeddings)

        tokenized = [tokenize_text(chunk) for chunk in chunks]
        self.lexical_index = BM25Okapi(tokenized)
        self.generation = uuid4().hex

    @staticmethod
    def _metadata_matches(metadata: dict, filters: dict | None) -> bool:
        if not filters:
            return True
        for key, expected in filters.items():
            if expected is None or expected == "":
                continue
            if metadata.get(key) != expected:
                return False
        return True

    def _result_item(self, index: int, score_name: str, score: float) -> dict:
        metadata = dict(self.metadatas[index]) if index < len(self.metadatas) else {}
        return {
            "chunk_id": self.chunk_ids[index],
            "chunk": self.text_chunks[index],
            "source": self.sources[index],
            score_name: float(score),
            "metadata": metadata,
            # 常用字段提升到顶层，保持旧调用方和评测脚本可读。
            "version": metadata.get("version"),
            "domain": metadata.get("domain"),
            "source_type": metadata.get("source_type"),
        }

    def search(
        self,
        query: str,
        top_k: int = 3,
        *,
        filters: dict | None = None,
    ) -> list[dict]:
        if self.index is None:
            return []
        if top_k <= 0:
            return []

        query_embedding = np.asarray(
            self.model.encode([query], convert_to_numpy=True), dtype="float32"
        )
        total = len(self.text_chunks)
        # FAISS 不直接执行 JSON metadata 过滤。教学库很小，先扩大候选集再过滤；
        # 这不是百万级向量库的过滤下推方案，README/面试说明中必须明确规模边界。
        candidate_k = total if filters else min(total, max(top_k, top_k * 10))
        distances, indices = self.index.search(query_embedding, candidate_k)

        results = []
        for distance, idx in zip(distances[0], indices[0], strict=True):
            if not (0 <= idx < total):
                continue
            if not self._metadata_matches(self.metadatas[idx], filters):
                continue
            results.append(self._result_item(int(idx), "score", distance))
            if len(results) >= top_k:
                break
        return results

    def search_lexical(
        self,
        query: str,
        top_k: int = 10,
        *,
        filters: dict | None = None,
    ) -> list[dict]:
        if self.lexical_index is None:
            return []
        if top_k <= 0:
            return []

        query_tokens = tokenize_text(query)
        if not query_tokens:
            return []
        scores = self.lexical_index.get_scores(query_tokens)
        ordered_indices = sorted(
            range(len(scores)),
            key=lambda index: scores[index],
            reverse=True,
        )

        results = []
        for index in ordered_indices:
            # 小语料下 BM25 的 IDF 可能为负，不能用“分数必须大于 0”过滤；
            # 排序和 top_k 已决定返回项，空查询在前面单独处理。
            if not self._metadata_matches(self.metadatas[index], filters):
                continue
            results.append(self._result_item(index, "lexical_score", scores[index]))
            if len(results) >= top_k:
                break
        return results
