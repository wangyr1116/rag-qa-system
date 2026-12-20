"""离线评测 M5 检索集：vector / lexical / hybrid 三路对照。

不调用生成 LLM，因此不评价答案正确性、引用忠实度或 abstain 质量；
负例只保存 top 检索结果，供后续接入模型后做生成层评测。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("RAG_CORPUS", "refund")
os.environ.setdefault("RAG_KNOWLEDGE_PERSIST", "1")
os.environ.setdefault("RAG_KNOWLEDGE_DB", "data/m5_eval_knowledge.db")

from app.fusion import fuse_rankings  # noqa: E402
from app.main import build_knowledge_index  # noqa: E402
from app.retrieval_eval import (  # noqa: E402
    find_evidence_rank,
    group_summary,
    summarize_case_results,
)
from app.settings import CHUNKING, CHUNK_OVERLAP, CHUNK_SIZE  # noqa: E402
from app.vector_store import VectorStore  # noqa: E402


def retrieve_by_mode(store, question: str, mode: str, filters: dict | None) -> list[dict]:
    if mode == "vector":
        return store.search(question, top_k=10, filters=filters)
    if mode == "lexical":
        return store.search_lexical(question, top_k=10, filters=filters)
    if mode == "hybrid":
        rankings = {
            "vector": store.search(question, top_k=10, filters=filters),
            "lexical": store.search_lexical(question, top_k=10, filters=filters),
        }
        return fuse_rankings(rankings, top_k=10)
    raise ValueError(f"unknown mode: {mode}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="data/m5_retrieval_cases.json")
    parser.add_argument("--output", default="data/m5_retrieval_results.json")
    parser.add_argument("--csv", default="data/m5_retrieval_summary.csv")
    parser.add_argument("--split", choices=["all", "dev", "holdout"], default="all")
    parser.add_argument("--modes", nargs="+", default=["vector", "lexical", "hybrid"])
    args = parser.parse_args()

    case_file = ROOT / args.cases
    payload = json.loads(case_file.read_text(encoding="utf-8"))
    cases = payload["cases"]
    if args.split != "all":
        cases = [item for item in cases if item["split"] == args.split]

    store = VectorStore()
    service, _, chunk_count = build_knowledge_index(store, CHUNKING)

    all_records = []
    summaries = {}
    for mode in args.modes:
        records = []
        for case in cases:
            started = time.perf_counter()
            results = retrieve_by_mode(
                store, case["question"], mode, case.get("filters")
            )
            latency_ms = (time.perf_counter() - started) * 1000

            record = {
                "id": case["id"],
                "fact_id": case["fact_id"],
                "split": case["split"],
                "category": case["category"],
                "mode": mode,
                "answerable": case["answerable"],
                "latency_ms": round(latency_ms, 3),
                "returned_count": len(results),
                "top_source": results[0].get("source") if results else None,
                "top_chunk_id": results[0].get("chunk_id") if results else None,
            }

            if case["answerable"]:
                rank, evidence = find_evidence_rank(
                    results,
                    expected_source=case.get("expected_source"),
                    evidence_any=case.get("evidence_any", []),
                )
                record.update(
                    {
                        "evidence_rank": rank,
                        "matched_evidence": evidence,
                        "source_hit": any(
                            item.get("source") == case.get("expected_source")
                            for item in results
                        ),
                    }
                )
            else:
                record.update(
                    {
                        "evidence_rank": None,
                        "matched_evidence": None,
                        "source_hit": None,
                        "expected_behavior": case.get("expected_behavior"),
                        "note": "需要生成层判断是否 abstain；检索 TopK 不能单独判定负例通过。",
                    }
                )
            records.append(record)
            all_records.append(record)

        summaries[mode] = {
            "overall": summarize_case_results(records),
            "by_split": group_summary(records, "split"),
            "by_category": group_summary(records, "category"),
        }

    output = {
        "schema_version": "m5-retrieval-results-v1",
        "cases_file": args.cases,
        "case_count": len(cases),
        "index_chunk_count": chunk_count,
        "chunking": CHUNKING,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "embedding_model": getattr(store.model, "model_name_or_path", None)
        or "sentence-transformers/all-MiniLM-L6-v2",
        "reranker": None,
        "llm_generation_evaluated": False,
        "summaries": summaries,
        "records": all_records,
    }
    output_path = ROOT / args.output
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = ROOT / args.csv
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["mode", "group_type", "group", "cases", "Hit@1", "Hit@3", "Hit@5", "Hit@10", "MRR@10", "median_ms", "p95_ms"])
        for mode, mode_summary in summaries.items():
            for group_type, groups in (("overall", {"all": mode_summary["overall"]}), ("split", mode_summary["by_split"]), ("category", mode_summary["by_category"])):
                for group, metrics in groups.items():
                    if metrics.get("cases", 0) == 0:
                        continue
                    writer.writerow([
                        mode, group_type, group, metrics["cases"],
                        f"{metrics['hit_at_1']:.4f}", f"{metrics['hit_at_3']:.4f}",
                        f"{metrics['hit_at_5']:.4f}", f"{metrics['hit_at_10']:.4f}",
                        f"{metrics['mrr_at_10']:.4f}",
                        f"{metrics['latency_ms_median']:.2f}",
                        f"{metrics['latency_ms_p95']:.2f}",
                    ])

    print(json.dumps({mode: item["overall"] for mode, item in summaries.items()}, ensure_ascii=False, indent=2))
    print(f"results: {output_path}")
    print(f"csv: {csv_path}")


if __name__ == "__main__":
    main()
