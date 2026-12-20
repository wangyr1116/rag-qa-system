"""Optional Redis cache for read-only retrieval results."""
import hashlib
import json
import logging
import os

logger = logging.getLogger(__name__)


class RetrievalCache:
    def __init__(self, client, ttl: int = 120):
        self.client = client
        self.ttl = ttl

    @classmethod
    def from_env(cls):
        url = os.getenv("RAG_REDIS_URL")
        if not url:
            return None
        import redis
        from redis.backoff import NoBackoff
        from redis.retry import Retry
        return cls(redis.Redis.from_url(url, socket_connect_timeout=0.3,
                                        socket_timeout=0.3, retry=Retry(NoBackoff(), 0)),
                   ttl=int(os.getenv("RAG_CACHE_TTL", "120")))

    def key(self, generation, question, top_k, version, filters, rerank):
        payload = json.dumps([generation, question, top_k, version, filters or {}, rerank],
                             ensure_ascii=False, sort_keys=True)
        return "rag:retrieval:" + hashlib.sha256(payload.encode()).hexdigest()

    def get(self, key):
        try:
            raw = self.client.get(key)
            result = json.loads(raw) if raw is not None else None
            return result if isinstance(result, list) else None
        except Exception:
            logger.warning("retrieval_cache_read_failed")
            return None

    def set(self, key, results):
        try:
            self.client.set(key, json.dumps(results, ensure_ascii=False), ex=self.ttl)
        except Exception:
            logger.warning("retrieval_cache_write_failed")
