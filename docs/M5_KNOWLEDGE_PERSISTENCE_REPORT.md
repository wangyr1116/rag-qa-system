# M5 动态知识库与检索评测报告

> 日期：2026-12-20  
> 仓库：`D:\llm-learning\rag-qa-system`  
> 基线提交：`a80ecc555f611502d564f43feb4f64707b5f153d`  
> 状态：本地修改已保留，未提交、未推送。

## 1. 本轮范围

本轮优先实现 JD 调研中高频且可离线验证的 RAG 工程能力：

1. 文档、chunk、来源、版本、业务域、来源类型和更新时间的持久化元数据。
2. 基于内容哈希的重复导入识别，以及文档更新时的文档级旧 chunk 替换。
3. 文档删除后检索结果同步清除。
4. 服务重启后从 SQLite 事实源重建 FAISS/BM25 派生索引。
5. `domain/source_type/source` 元数据过滤。
6. 中文 BM25 分词增强（中文字 + 相邻二元组）。
7. 100 条合成检索开发/留出集与 vector/lexical/hybrid 三路离线评测。
8. 知识库管理 API、API 冒烟脚本和真实 Uvicorn 启动验证。

本轮**没有**接入 Qdrant/Milvus、Redis、Docker、LangGraph 或生成式 LLM Judge。原因是当前机器未检测到 Docker、Redis、Qdrant 运行时，且 shell 中没有模型 API Key；未真实运行的组件不写入简历技能。

## 2. 新增/修改文件

| 文件 | 说明 |
|---|---|
| `app/knowledge.py` | SQLite `documents/chunks` 表、稳定 `doc_id/chunk_id`、内容哈希、文档级替换、删除和索引重建数据读取。 |
| `app/vector_store.py` | 支持稳定 chunk ID、metadata、过滤检索和中文 tokenization；保留旧 `build_index(chunks, sources)` 调用方式。 |
| `app/fusion.py` | RRF 融合时保留 metadata、domain、version、source_type。 |
| `app/rag_pipeline.py` | `retrieve/prepare/ask` 支持 metadata filters；修复 `/prepare` 未透传 version/filter 的问题。 |
| `app/main.py` | 退款语料启用 SQLite 知识库；新增知识库查询、新增/更新、删除、重建索引 API。 |
| `app/retrieval_eval.py` | 证据匹配、Hit@K、MRR、P50/P95 和分组统计函数。 |
| `scripts/build_m5_retrieval_cases.py` | 100 条检索集生成器。 |
| `data/m5_retrieval_cases.json` | 生成结果：67 dev、33 holdout；90 条可回答、10 条能力边界/拒答候选。 |
| `scripts/eval_m5_retrieval.py` | vector/lexical/hybrid 离线评测脚本。 |
| `data/m5_retrieval_results.json` | 逐题结果和分组指标。 |
| `data/m5_retrieval_summary.csv` | 汇总表。 |
| `test_m5_knowledge.py` | 去重、更新、删除、过滤、重启重建测试。 |
| `test_m5_retrieval_eval.py` | 评分器测试，防止“只命中来源但未命中证据”被误判为成功。 |
| `scripts/verify_m5_knowledge_api.py` | FastAPI TestClient 全流程冒烟。 |
| `data/m5_knowledge_smoke.json` | API 冒烟实际输出。 |
| `data/m5_server_smoke.json` | 真实 Uvicorn 进程 HTTP 验证结果。 |

## 3. 数据模型与一致性设计

### 3.1 SQLite 表

- `documents`
  - `doc_id`：由 source 稳定哈希生成。
  - `source`：逻辑来源或文件路径，唯一。
  - `title/version/domain/source_type/source_url`。
  - `content_hash`：整篇文档 SHA-256。
  - `status`：`active/deleted`。
  - `chunk_count/created_at/updated_at`。
- `chunks`
  - `chunk_id`：`{doc_id}:{chunk_index}:{chunk_hash}`。
  - `doc_id` 外键，删除文档时级联清理 chunk。
  - `chunk_index/content/content_hash/metadata_json`。

### 3.2 更新策略

文档重新切块后，中间段落变化可能导致后续 chunk 边界整体变化，因此不做不可靠的 chunk 级 diff，而采用**文档级替换**：

1. 计算整篇内容哈希；哈希和 chunk 数均未变化时直接返回 `changed=false`。
2. 内容变化时，在一个 SQLite 事务中删除该 `doc_id` 的旧 chunks，写入新 chunks 并更新文档状态。
3. 事务提交后从 SQLite 全量重建内存 FAISS/BM25 索引。
4. 删除采用 chunks 物理删除、documents 标记 `deleted`，保留文档级审计状态。

当前语料规模很小，全量重建成本低；若未来 chunk 量显著增长，应改为按 `doc_id` 增量更新向量库，并引入索引任务状态和失败重试，而不是在 HTTP 请求中同步重建全库。

## 4. 启动与验证命令

所有命令均在 `D:\llm-learning\rag-qa-system` 下执行。

```powershell
# 单元测试
.\.venv\Scripts\python.exe -m pytest `
  test_m5_knowledge.py test_m5_retrieval_eval.py -q

# 生成 100 条检索集
.\.venv\Scripts\python.exe scripts\build_m5_retrieval_cases.py

# 离线检索评测
$env:PYTHONPATH='D:\llm-learning\rag-qa-system'
.\.venv\Scripts\python.exe scripts\eval_m5_retrieval.py --split all

# API 全流程冒烟（临时 DB，不污染开发库）
.\.venv\Scripts\python.exe scripts\verify_m5_knowledge_api.py

# 真实服务启动
$env:RAG_CORPUS='refund'
$env:RAG_KNOWLEDGE_PERSIST='1'
$env:RAG_KNOWLEDGE_DB='data/m5_knowledge.db'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 5. 实际测试结果

### 5.1 单元测试

```text
11 passed in 13.67s
```

覆盖：

- 中文错误码分词。
- 相同内容不重复切块。
- 文档更新后旧 chunk 被替换。
- 删除后不可检索。
- metadata domain 过滤。
- 新进程从 SQLite 重建索引。
- 评分器要求来源和关键证据同时命中。
- 空结果不能被当成否定证据。

### 5.2 API 冒烟

TestClient 实际验证：

- `/health` 200。
- 首次导入 4 篇退款/RAG 文档。
- `/search?domain=refund` 返回结果均属于 `refund`。
- 稳定 chunk_id 以 `doc_` 开头。
- 新建文档可检索。
- 相同内容重复提交 `changed=false`。
- 更新后旧内容不再出现在检索结果，新内容可检索。
- 删除后 chunk 不返回。
- `/knowledge/reindex` 重建成功，最终 42 个 chunks。

真实 Uvicorn 进程验证：

```json
{
  "healthy": true,
  "document_count": 4,
  "first_source": "data/local_refund_runbook.md",
  "first_chunk_id": "doc_54ba4c4206f4fe73:0003:a4c54f05fa5a",
  "result_count": 3
}
```

## 6. 100 条检索集评测结果

评测集共 100 条：

- 90 条可回答检索题。
- 10 条“当前系统不具备该能力/应拒答或转人工”的边界题。
- dev 67 条、holdout 33 条；按事实组划分，同一事实的改写不跨 split。
- 评测模型：本地 `sentence-transformers/all-MiniLM-L6-v2`。
- 未启用 CrossEncoder reranker，未调用生成 LLM。

### 6.1 全量可回答样本（n=90）

| 模式 | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR@10 | P50 检索耗时 | P95 检索耗时 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Vector | 0.3111 | 0.5889 | 0.6889 | 0.7778 | 0.4706 | 7.63ms | 9.13ms |
| Lexical/BM25 | **0.5444** | **0.8222** | **0.8667** | **0.9000** | **0.6888** | **0.46ms** | **0.65ms** |
| 等权 RRF Hybrid | 0.4667 | 0.7444 | 0.7778 | 0.9000 | 0.6151 | 7.24ms | 9.99ms |

### 6.2 Holdout 可回答样本（n=30）

| 模式 | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR@10 |
|---|---:|---:|---:|---:|---:|
| Vector | 0.5000 | 0.8000 | 0.8333 | 0.9000 | 0.6631 |
| Lexical/BM25 | 0.4667 | 0.8000 | 0.8667 | 0.9000 | 0.6364 |
| Hybrid | **0.7333** | **0.9000** | **0.9000** | 0.9000 | **0.8056** |

Holdout 上 Hybrid 的 Top1 更好，但样本只有 30 条，且 dev 上 Hybrid 弱于 BM25，不能据此宣称混合检索稳定胜出。

### 6.3 结果解释

1. **小语料 + 强错误码场景下 BM25 很强。**  
   `IDEMPOTENCY_KEY_CONFLICT`、`REFUND_AMOUNT_EXCEEDED`、`ORDER_NOT_FOUND` 等精确 token 对 BM25 非常有利。

2. **等权 RRF 会被向量候选噪声拉低 Top1。**  
   Hybrid 的 Hit@10 与 BM25 相同（0.90），但全量 Hit@1/MRR 更低。后续可实验：
   - RRF 通道权重或按 query 类型路由；
   - 错误码/订单状态精确词优先走 BM25；
   - 保留多路召回后用 CrossEncoder rerank，而不是只靠 RRF 排序。

3. **部分英文 RAG 概念题在中文退款语料中天然缺少证据。**  
   `rag_design/retrieval_quality` 对应 `rag_operations.txt`，但问题由中文模板生成，跨语言语义匹配较弱；这是语料和 query 语言问题，不应通过删除失败样本来美化指标。

4. **10 条边界题不能用检索 Hit@K 判定。**  
   例如“是否已接入 Kafka/Qdrant/Webhook/对账”即使召回了“未实现”说明，也需要生成层正确表述能力边界。当前没有 LLM Judge，因此只保存检索轨迹，不报告回答正确率。

## 7. 与 JD 要求的对应关系

完整 JD 编码和功能映射见：

- `D:\llm-learning\support-agent-ticket-rules\docs\M5_JD_SKILL_MAPPING.md`

本轮直接对应高频要求：

- RAG 文档解析/切块/元数据/动态更新：J02、J06、J07、J15、J20。
- 向量检索与混合检索：J02、J07、J16、J19。
- 检索评测与失败分析：J02、J05、J07、J19。
- FastAPI/Python/测试：J05、J09、J11、J12。

## 8. 可写入简历的表述（本轮真实运行后）

> 为退款知识库实现基于 SQLite 元数据事实源、内容哈希和文档级替换的增删改与重启恢复，支持按业务域/版本/来源过滤；构建 100 条检索评测集，对向量、BM25 与 RRF 混合检索进行 Hit@K/MRR/P95 离线对比，并通过 11 项自动化测试及真实 Uvicorn 接口验证。

面试时必须能补充限制：

- 这是本地教学语料和合成评测集，不是生产流量。
- 未接入 Qdrant/Milvus；当前 FAISS/BM25 是单机派生索引。
- 未完成生成答案正确性、引用忠实度和 LLM-as-Judge 评测。
- 未使用 Docker/Redis/MQ，不能写成已落地。

## 9. 面试追问预案

1. **为什么按文档替换而不是 chunk diff？**  
   文档中间改动会改变后续切块边界，chunk 稳定 diff 很难正确维护；文档级替换实现简单且一致性边界清晰。

2. **SQLite 和 FAISS/BM25 不一致怎么办？**  
   SQLite 是事实源，索引可重建；当前在文档事务提交后同步重建。若重建失败，进程重启或调用 `/knowledge/reindex` 可恢复。未来多实例应把索引重建做成异步任务并记录状态。

3. **chunk_id 为什么这样设计？**  
   包含 doc_id、序号和内容哈希，便于追踪；但文档更新后 chunk_id 会变化，因此不适合作为外部长期引用 ID，外部引用应定位到 `doc_id + version + chunk_index` 或文档锚点。

4. **为什么 BM25 在当前集上比 Hybrid 好？**  
   语料小且包含大量精确错误码，中文二元组和关键词匹配优势明显；RRF 等权融合可能引入语义近邻噪声。需要 rerank、权重消融和更大真实 query 集，不能只凭向量检索概念下结论。

5. **元数据过滤为什么不在 FAISS 内部下推？**  
   当前使用 `IndexFlatL2` 且数据量小，采用扩大候选后过滤。Qdrant/Milvus 等专用向量库支持 payload/标量过滤和 ANN 遍历期过滤；数据规模增大后应迁移并重新做性能验证。

## 10. 下一步

1. 接入模型 Key 后补 query rewrite、答案正确性、引用命中率和拒答评测；不得根据 holdout 结果临时改标准答案。
2. 若安装并启动 Docker，再做 Qdrant 容器、collection、过滤和持久化对照；未跑通前不写简历。
3. 进入混合诊断路由：复用 M4 Workflow/Agent 轨迹，增加 route reason、证据复用和三模式评分。
4. 所有 M5 改动继续保留本地，不提交、不推送，等待独立验收。
