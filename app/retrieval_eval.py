from __future__ import annotations

import re
from collections import defaultdict


def compact_text(text: str | None) -> str:
    if text is None:
        return ""
    # 评测证据来自 Markdown，表格/换行/反引号不应影响子串匹配。
    return re.sub(r"\s+", "", str(text)).replace("`", "").replace("**", "")


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, int(round((quantile * len(ordered)) - 1))))
    return ordered[position]


def find_evidence_rank(
    results: list[dict],
    *,
    expected_source: str | None,
    evidence_any: list[str],
) -> tuple[int | None, str | None]:
    """返回首个同时满足来源和证据子串的排名（从 1 开始）。

    只命中来源但没有命中关键证据不算证据覆盖；工具返回空列表也是有效结果，
    但在 answerable 案例中应计为失败，不能当成“已取得否定证据”。
    """
    expected_evidence = [compact_text(item) for item in evidence_any if compact_text(item)]
    for rank, item in enumerate(results, start=1):
        if expected_source is not None and item.get("source") != expected_source:
            continue
        chunk = compact_text(item.get("chunk", ""))
        for evidence in expected_evidence:
            if evidence in chunk:
                return rank, evidence
    return None, None


def summarize_case_results(records: list[dict]) -> dict:
    answerable = [item for item in records if item.get("answerable")]
    total = len(answerable)
    if total == 0:
        return {"cases": 0}

    def hit_at(k: int) -> int:
        return sum(
            item.get("evidence_rank") is not None and item["evidence_rank"] <= k
            for item in answerable
        )

    mrr = sum(
        1.0 / item["evidence_rank"]
        for item in answerable
        if item.get("evidence_rank") is not None
    ) / total
    latencies = [float(item["latency_ms"]) for item in answerable]

    return {
        "cases": total,
        "hit_at_1": hit_at(1) / total,
        "hit_at_3": hit_at(3) / total,
        "hit_at_5": hit_at(5) / total,
        "hit_at_10": hit_at(10) / total,
        "mrr_at_10": mrr,
        "evidence_coverage": sum(item.get("evidence_rank") is not None for item in answerable) / total,
        "latency_ms_median": percentile(latencies, 0.50),
        "latency_ms_p95": percentile(latencies, 0.95),
    }


def group_summary(records: list[dict], group_key: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        groups[str(record.get(group_key, "unknown"))].append(record)
    return {name: summarize_case_results(items) for name, items in sorted(groups.items())}
