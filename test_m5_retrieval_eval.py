from app.retrieval_eval import compact_text, find_evidence_rank, percentile, summarize_case_results


def test_compact_text_ignores_markdown_and_whitespace():
    assert compact_text("HTTP `422`\n REFUND") == "HTTP422REFUND"


def test_evidence_rank_requires_source_and_evidence():
    results = [
        {"source": "other.md", "chunk": "HTTP 422 REFUND_AMOUNT_EXCEEDED"},
        {"source": "runbook.md", "chunk": "无关内容"},
        {"source": "runbook.md", "chunk": "返回 HTTP 422 和错误码"},
    ]

    rank, evidence = find_evidence_rank(
        results,
        expected_source="runbook.md",
        evidence_any=["HTTP 422"],
    )

    assert rank == 3
    assert evidence == "HTTP422"


def test_source_only_hit_without_evidence_is_not_success():
    results = [{"source": "runbook.md", "chunk": "这段没有目标证据"}]
    rank, evidence = find_evidence_rank(
        results,
        expected_source="runbook.md",
        evidence_any=["IDEMPOTENCY_KEY_CONFLICT"],
    )
    assert rank is None
    assert evidence is None


def test_empty_results_are_failure_not_negative_evidence():
    rank, _ = find_evidence_rank(
        [], expected_source="runbook.md", evidence_any=["HTTP 422"]
    )
    assert rank is None


def test_percentile_and_summary():
    assert percentile([1, 2, 3, 4], 0.5) in {2, 3}
    records = [
        {"answerable": True, "evidence_rank": 1, "latency_ms": 10},
        {"answerable": True, "evidence_rank": 3, "latency_ms": 30},
        {"answerable": False, "evidence_rank": None, "latency_ms": 999},
    ]
    summary = summarize_case_results(records)
    assert summary["cases"] == 2
    assert summary["hit_at_1"] == 0.5
    assert summary["hit_at_3"] == 1.0
    assert summary["evidence_coverage"] == 1.0
