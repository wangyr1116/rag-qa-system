"""Verify cache hit, invalidation and fallback against a running Redis-compatible server."""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RAG_CORPUS", "refund")
os.environ["RAG_KNOWLEDGE_DB"] = str(Path(tempfile.mkdtemp()) / "knowledge.db")
os.environ.setdefault("RAG_REDIS_URL", "redis://127.0.0.1:6379/0")

import redis
from fastapi.testclient import TestClient
from app.main import app

client = redis.Redis.from_url(os.environ["RAG_REDIS_URL"])
assert client.ping()
with TestClient(app) as http:
    query = {"question": "refund idempotency", "top_k": 3}
    hits = client.info("stats")["keyspace_hits"]
    start = time.perf_counter()
    first = http.post("/search", json=query).json()
    cold_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    second = http.post("/search", json=query).json()
    warm_ms = (time.perf_counter() - start) * 1000
    assert first == second and first["results"]
    assert client.info("stats")["keyspace_hits"] > hits
    doc = http.post("/knowledge/documents", json={"source": "verify-cache.md", "content": "refund special cache proof", "domain": "verify-cache"}).json()
    filtered = {"question": "special cache proof", "domain": "verify-cache"}
    assert http.post("/search", json=filtered).json()["results"]
    http.delete("/knowledge/documents/" + doc["doc_id"]).raise_for_status()
    assert not http.post("/search", json=filtered).json()["results"]
    app.state.pipeline.cache.client = redis.Redis(host="127.0.0.1", port=1, socket_timeout=0.1, socket_connect_timeout=0.1, retry=redis.retry.Retry(redis.backoff.NoBackoff(), 0))
    assert http.post("/search", json=query).json()["results"]
    print(f"Cache hit, invalidation and fallback passed. cold={cold_ms:.2f}ms warm={warm_ms:.2f}ms")
