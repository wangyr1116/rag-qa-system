"""M5 知识库持久化 API 冒烟验证。

使用临时 SQLite 数据库和真实本地 embedding 模型，不调用生成式 LLM。
运行：
    .venv\\Scripts\\python.exe scripts\\verify_m5_knowledge_api.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
os.chdir(PROJECT_ROOT)
sys.path.insert(0, str(PROJECT_ROOT))
os.environ["RAG_CORPUS"] = "refund"
os.environ["RAG_KNOWLEDGE_PERSIST"] = "1"
os.environ["RAG_KNOWLEDGE_DB"] = str(Path(tempfile.mkdtemp(prefix="rag-m5-")) / "knowledge.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def main() -> None:
    checks = []

    def check(name: str, condition: bool, detail: dict | str) -> None:
        if not condition:
            raise AssertionError(f"{name} failed: {detail}")
        checks.append({"name": name, "ok": True, "detail": detail})

    with TestClient(app) as client:
        health = client.get("/health")
        check("health", health.status_code == 200, health.json())

        config = client.get("/config").json()
        check(
            "knowledge_enabled",
            config["knowledge_persistence"]["enabled"] is True,
            config["knowledge_persistence"],
        )

        documents = client.get("/knowledge/documents").json()["documents"]
        check("seed_documents", len(documents) >= 4, {"count": len(documents)})

        search = client.post(
            "/search",
            json={
                "question": "同一个幂等键但是退款金额不同怎么办？",
                "top_k": 5,
                "domain": "refund",
            },
        )
        check("search_status", search.status_code == 200, search.text)
        results = search.json()["results"]
        check("search_nonempty", bool(results), {"count": len(results)})
        check(
            "metadata_filter",
            all(item.get("domain") == "refund" for item in results),
            [item.get("domain") for item in results],
        )
        check(
            "stable_chunk_id",
            all(str(item["chunk_id"]).startswith("doc_") for item in results),
            [item["chunk_id"] for item in results[:2]],
        )

        marker = "M5_UNIQUE_WEBHOOK_RECONCILIATION_MARKER"
        create_payload = {
            "source": "m5-smoke://webhook-reconciliation",
            "title": "M5 冒烟文档",
            "domain": "m5_smoke",
            "source_type": "verification",
            "content": f"# M5 冒烟规则\n\n{marker}：重复 Webhook 必须按 event_id 幂等处理。",
        }
        created = client.post("/knowledge/documents", json=create_payload)
        check("create_document", created.status_code == 200, created.text)
        created_body = created.json()
        check("create_changed", created_body["changed"] is True, created_body)

        duplicated = client.post("/knowledge/documents", json=create_payload).json()
        check("duplicate_unchanged", duplicated["changed"] is False, duplicated)

        smoke_search = client.post(
            "/search",
            json={"question": marker, "top_k": 3, "domain": "m5_smoke"},
        ).json()
        check(
            "created_doc_searchable",
            any(marker in item["chunk"] for item in smoke_search["results"]),
            smoke_search["results"],
        )

        updated_payload = {
            **create_payload,
            "content": "# M5 冒烟规则\n\nUPDATED_MARKER：主动对账任务应查询 unknown 退款并补偿。",
        }
        updated = client.post("/knowledge/documents", json=updated_payload).json()
        check("update_changed", updated["changed"] is True, updated)

        updated_search = client.post(
            "/search",
            json={"question": "主动对账 unknown 退款补偿", "top_k": 5, "domain": "m5_smoke"},
        ).json()
        check(
            "old_content_replaced",
            all("event_id 幂等处理" not in item["chunk"] for item in updated_search["results"]),
            updated_search["results"],
        )
        check(
            "new_content_searchable",
            any("UPDATED_MARKER" in item["chunk"] for item in updated_search["results"]),
            updated_search["results"],
        )

        deleted = client.delete(f"/knowledge/documents/{updated['doc_id']}")
        check("delete_document", deleted.status_code == 200, deleted.json())

        after_delete = client.post(
            "/search",
            json={"question": "UPDATED_MARKER", "top_k": 5, "domain": "m5_smoke"},
        ).json()
        check(
            "deleted_chunks_not_returned",
            all("UPDATED_MARKER" not in item["chunk"] for item in after_delete["results"]),
            after_delete["results"],
        )

        reindex = client.post("/knowledge/reindex")
        check("reindex", reindex.status_code == 200, reindex.json())

    print(json.dumps({"ok": True, "checks": checks}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
