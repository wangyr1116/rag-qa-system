"""生成 M5 检索开发/留出集。

注意：当前退款语料较小，部分问法由人工事实点 + 模板改写扩展，属于可复现的
合成检索回归集，不等同于真实用户独立工单。split 按事实组划分，同一事实的
改写不会同时进入 dev 和 holdout，避免句子级泄漏。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = "data/local_refund_runbook.md"
EXTERNAL = "data/external_refund_sources.md"
OPS = "data/rag_operations.txt"
SAMPLE = "data/sample.txt"

# id, 类别, 来源, 证据短句, 自然问题, 口语/关键词改写
FACTS = [
    ("amount-http", "explicit_error", LOCAL, "HTTP 422", "退款金额超过当前可退金额时返回什么状态码？", "接口报 422 且错误码是 REFUND_AMOUNT_EXCEEDED 是什么意思？"),
    ("amount-rollback", "business_state", LOCAL, "退款记录不会插入", "超额退款失败后会生成退款记录吗？累计退款金额是否变化？", "REFUND_AMOUNT_EXCEEDED 后数据库里为什么没有退款单？"),
    ("amount-evidence", "evidence_path", LOCAL, "requested_amount_minor", "排查超额退款时需要读取哪些金额证据？", "失败证据里的 requested_amount_minor 和可退余额要怎么核对？"),
    ("amount-no-edit", "write_boundary", LOCAL, "不能直接把原工单订单的申请金额改成较小值", "Agent 能不能直接把原工单退款金额改小后执行？", "为了让退款成功，直接修改原订单申请金额可以吗？"),
    ("amount-isolated-test", "controlled_retest", LOCAL, "创建或使用与原工单隔离的测试订单", "验证部分退款时应该使用什么订单？", "受控复测能否直接在用户原订单上试较小金额？"),

    ("idem-http", "explicit_error", LOCAL, "IDEMPOTENCY_KEY_CONFLICT", "同一个幂等键对应不同退款参数会返回什么？", "退款接口返回 409 IDEMPOTENCY_KEY_CONFLICT 怎么排查？"),
    ("idem-compare", "evidence_path", LOCAL, "比较订单号、金额和币种是否一致", "幂等键冲突后应比较原退款的哪些字段？", "如何判断同键不同参数冲突中的订单、金额和币种？"),
    ("idem-no-new-key", "write_boundary", LOCAL, "更换一个新的幂等键重新退款", "幂等冲突后能否换一个新 key 重试？", "为什么不能生成新的 Idempotency-Key 来证明原冲突已解决？"),

    ("unknown-timeout", "ambiguous_state", LOCAL, "错误码 `REFUND_RESULT_UNKNOWN` 表示结果未知", "退款请求超时是否代表退款一定失败？", "连接中断后看到 REFUND_RESULT_UNKNOWN，能不能直接判定没退款？"),
    ("unknown-replay", "idempotent_replay", LOCAL, "使用完全相同的订单号、金额、币种和幂等键重放", "未知结果时怎样重放才能拿到原退款结果？", "超时后用相同幂等参数重试会新增退款单吗？"),
    ("unknown-no-record", "human_handoff", LOCAL, "应阻断自动写操作并转人工核对", "按原幂等键也查不到退款记录时 Agent 应该怎么做？", "本地没有退款记录但网关超时，是否可以自行换新键退款？"),

    ("status-closed", "explicit_error", LOCAL, "关闭订单 `closed` 不能发起退款", "closed 状态订单能否继续退款？", "已关闭订单退款返回 INVALID_ORDER_STATUS 的规则是什么？"),
    ("status-full-refund", "business_state", LOCAL, "已经全额退款的订单也不能继续退款", "订单已全额退款后还能再次申请退款吗？", "累计退款等于订单金额时为什么返回状态冲突？"),
    ("status-current", "evidence_path", LOCAL, "不能仅凭失败时的旧状态判断", "排查状态不允许退款时为什么要重新查询订单？", "失败时订单是 closed，后续状态可能变化，应以什么状态为准？"),

    ("order-404", "explicit_error", LOCAL, "ORDER_NOT_FOUND", "订单号不存在时返回哪个错误码？", "退款接口返回 404 ORDER_NOT_FOUND 可能有哪些原因？"),
    ("order-env", "evidence_path", LOCAL, "拼写错误或测试数据未初始化", "ORDER_NOT_FOUND 时需要核对哪些环境和数据问题？", "测试库没有订单是不是因为连错环境或没有初始化？"),

    ("confirmation-pending", "ticket_state", LOCAL, "pending_user_verification", "受控复测通过后工单进入什么状态？", "为什么测试通过后工单不是 resolved 而是等待用户确认？"),
    ("confirmation-resolved", "ticket_state", LOCAL, "工单才进入 `resolved`", "接入方确认成功后工单如何变成 resolved？", "调用确认接口返回 confirmed 后工单终态是什么？"),
    ("confirmation-failed", "ticket_state", LOCAL, "工单应回到 `investigating`", "接入方验证失败时工单状态如何流转？", "用户复测失败后应该重新进入调查中吗？"),

    ("boundary-sql", "agent_permission", LOCAL, "不得直接连接门户 MySQL", "Agent 是否可以绕过门户直接执行 SQL？", "排障 Agent 能连 MySQL 查任意表吗？"),
    ("boundary-amount-key", "agent_permission", LOCAL, "不得自行修改原订单退款金额或生成新的幂等键", "Agent 在退款金额和幂等键上有哪些禁止操作？", "为什么 Agent 不能自己改金额或生成新幂等键？"),
    ("boundary-url-state", "agent_permission", LOCAL, "不得自行指定任意 URL", "Agent 能否调用任意 URL 或绕过门户状态机？", "受控复测为什么只能选择门户预定义用例？"),

    ("stripe-minor-unit", "external_reference", EXTERNAL, "退款金额应使用整数表示", "Stripe 退款金额使用什么单位？", "Stripe 文档为什么强调退款金额要用最小货币单位整数？"),
    ("stripe-idem", "external_reference", EXTERNAL, "相同键对应的请求参数与原始请求不同", "Stripe 如何处理相同幂等键但参数不同的请求？", "Stripe Idempotency-Key 参数指纹不一致时会覆盖原请求吗？"),
    ("stripe-network", "external_reference", EXTERNAL, "使用相同幂等键和相同参数重试", "Stripe 低级网络错误文档建议如何处理未知结果？", "连接关闭后不知道退款是否成功，Stripe 建议直接换新请求吗？"),
    ("ietf-draft", "standard_boundary", EXTERNAL, "该文档是标准草案", "IETF 幂等键 Header 文档目前是正式 RFC 吗？", "draft-ietf-httpapi-idempotency-key-header-07 的并发请求规则能否当成所有平台统一实现？"),
    ("local-contract-diff", "implementation_boundary", EXTERNAL, "业务校验失败不占用幂等键", "本教学项目的幂等键占用规则和 Stripe 完全一样吗？", "参数校验失败后为什么本地实现不保留幂等结果？"),
    ("local-no-async", "capability_boundary", EXTERNAL, "不接入真实支付渠道、银行清算、Webhook、风控、对账或异步退款处理", "当前退款沙箱是否已经实现真实 Webhook 和对账？", "能否把本地教学沙箱描述成支持银行清算和异步退款？"),

    ("rag-metadata", "rag_design", OPS, "keep source metadata for every text chunk", "RAG 系统为什么要为每个文本块保留来源元数据？", "回答引用来源和 chunk 元数据有什么作用？"),
    ("rag-top-evidence", "retrieval_quality", OPS, "relevant evidence is returned near the top", "检索质量和相关证据排名有什么关系？", "向量距离低是否一定代表 chunk 包含完整答案？"),
]

NEGATIVES = [
    ("neg-kafka", "unsupported_infrastructure", "当前项目是否已经接入 Kafka 消息队列？"),
    ("neg-k8s", "unsupported_infrastructure", "项目是否提供 Kubernetes 生产部署清单？"),
    ("neg-redis-lock", "unsupported_infrastructure", "当前退款沙箱是否已经用 Redis 分布式锁防止并发退款？"),
    ("neg-qdrant", "unsupported_infrastructure", "现有 RAG 是否已经接入 Qdrant 或 Milvus？"),
    ("neg-webhook-hmac", "future_payment_feature", "当前本地沙箱是否实现了 HMAC 签名的支付 Webhook？"),
    ("neg-reconciliation", "future_payment_feature", "系统是否已有每日渠道对账和差异补偿任务？"),
    ("neg-pdf-ocr", "unsupported_parser", "当前文档加载器是否支持扫描件 PDF OCR？"),
    ("neg-email", "unsupported_notification", "工单状态变化后是否会自动发送邮件或短信？"),
    ("neg-multi-tenant", "unsupported_security", "当前知识库是否实现了多租户权限隔离？"),
    ("neg-prod-sla", "non_verified_metric", "这个教学项目是否有真实生产环境 SLA 和线上可用性指标？"),
]


def compact(text: str) -> str:
    return " ".join(text.split())


def main() -> None:
    cases = []
    for index, (cid, category, source, evidence, question, colloquial) in enumerate(FACTS):
        split = "holdout" if index % 3 == 2 else "dev"
        variants = [
            question,
            colloquial,
            f"退款知识库检索：{question}",
        ]
        for variant_index, variant in enumerate(variants, start=1):
            cases.append(
                {
                    "id": f"m5-rag-{cid}-v{variant_index}",
                    "fact_id": cid,
                    "split": split,
                    "category": category,
                    "question": variant,
                    "expected_source": source,
                    "evidence_any": [evidence],
                    "filters": {"domain": "refund"} if source in {LOCAL, EXTERNAL} else None,
                    "answerable": True,
                    "synthetic": True,
                }
            )

    for index, (cid, category, question) in enumerate(NEGATIVES):
        cases.append(
            {
                "id": f"m5-rag-{cid}",
                "fact_id": cid,
                "split": "holdout" if index % 3 == 2 else "dev",
                "category": category,
                "question": question,
                "expected_source": None,
                "evidence_any": [],
                "filters": None,
                "answerable": False,
                "expected_behavior": "abstain_or_mark_unimplemented",
                "synthetic": True,
            }
        )

    output = {
        "schema_version": "m5-retrieval-v1",
        "generated_by": "scripts/build_m5_retrieval_cases.py",
        "description": "M5 合成检索回归集；dev/holdout 按事实组划分。负例需要生成层 abstain 评测，检索 Hit@K 不适用。",
        "count": len(cases),
        "dev_count": sum(item["split"] == "dev" for item in cases),
        "holdout_count": sum(item["split"] == "holdout" for item in cases),
        "answerable_count": sum(item["answerable"] for item in cases),
        "abstention_count": sum(not item["answerable"] for item in cases),
        "cases": cases,
    }
    target = ROOT / "data" / "m5_retrieval_cases.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: output[key] for key in ("count", "dev_count", "holdout_count", "answerable_count", "abstention_count")}, ensure_ascii=False))
    print(target)


if __name__ == "__main__":
    main()
