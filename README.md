# RAG QA System

面向技术支持的独立知识检索服务，支持 Pydantic 版本迁移、FastAPI 文档及退款排障手册。以 FAISS + BM25 双路召回、RRF 融合和可选 Cross-Encoder 重排提供可追溯证据，可独立问答，也为 [Support Agent](https://github.com/wangyr1116/support-agent) 的固定 Workflow 与动态 MCP Agent 提供统一检索接口。

**Python 3.14+ · FastAPI · SQLite · Redis 缓存 · Sentence Transformers · FAISS · BM25 · RRF · Cross-Encoder**

## M5 最终定位：可增量维护、可评测、可降级的检索服务

RAG 服务为 Support Agent 提供退款 Runbook 和动态知识检索，重点解决文档更新、持久化元数据、索引恢复、检索评测和缓存降级。

- **动态知识库**：SQLite 保存文档、稳定 `chunk_id`、内容哈希和版本元数据；文档更新时在事务内替换 chunks，支持删除重建、来源/业务域过滤和重启恢复。当前文本导入以 `.md/.txt` 等 UTF-8 语料为主。
- **混合检索与评测**：保留 BM25、向量召回、RRF 和可选 Cross-Encoder；100 条样本划分为开发/留出集，并同时记录全量指标，避免只按小样本留出结果宣称某一种融合方案必然最优。
- **Redis 缓存与降级**：缓存键包含知识库版本、过滤条件和 `top_k`，索引更新后通过新版本隔离与旧键 TTL 淘汰；Redis 短超时或连接异常时回退本地检索。
- **容器持久化**：在 API Portal 的 Docker Compose 中使用 `rag_data` 保存 SQLite 知识库、`model_data` 保存模型缓存；容器删除重建后，从 SQLite 文档与切块重建内存 FAISS/BM25 索引。Docker 业务冒烟与恢复检查分别为 14/14、7/7，详见 [Docker 验收报告](https://github.com/wangyr1116/api-portal/blob/main/docs/M5_DOCKER_DEPLOYMENT_REPORT.md)。

动态知识写入和检索可通过 `/knowledge/documents`、`/search` 验证；知识库 API 验收脚本为 `scripts/verify_m5_knowledge_api.py`，检索评测脚本为 `scripts/eval_m5_retrieval.py`。

## M5 动态知识库

使用 `RAG_CORPUS=refund` 启动，或为普通文档语料启用 `RAG_KNOWLEDGE_PERSIST=1`。`RAG_KNOWLEDGE_DB` 指定 SQLite 文件。`GET/POST /knowledge/documents`、`DELETE /knowledge/documents/{doc_id}`、`POST /knowledge/reindex` 支持文档管理。SQLite 保存文本与元数据，FAISS/BM25 在单进程内重建，支持来源及业务域过滤。默认版本索引仍支持原有 Pydantic 演示。当前为单进程小规模实现，未接入独立向量数据库。

100 条合成检索题（67 开发、33 留出，其中 90 可回答）在原评测中 BM25 Hit@10 90%、MRR@10 0.689，RRF 90%、0.615，向量 77.8%。按 split 的指标与逐题结果见 [M5 报告](docs/M5_KNOWLEDGE_PERSISTENCE_REPORT.md)。这些指标衡量证据检索。运行 `python scripts/verify_m5_knowledge_api.py` 验证增删改；`python scripts/eval_m5_retrieval.py --split holdout` 复现实验（指定独立输出文件可保留原始结果）。


## 快速体验

推荐使用 [统一 Docker Compose 启动指南](https://github.com/wangyr1116/api-portal#快速部署推荐)，打开 [RAG API 文档](http://127.0.0.1:18000/docs)。检索与文档管理无需模型 API Key；生成式问答需要有效密钥。

**最新实验**：30 道可回答留出题上，RRF Top-3 命中 27/30、BM25 24/30；全部 90 道可回答题上 BM25 的 MRR 更高。见 [完整评测报告](docs/M5_KNOWLEDGE_PERSISTENCE_REPORT.md)。

| 模块 | 实现 |
|---|---|
| `app/knowledge.py` | SQLite 文档与切块生命周期、索引恢复 |
| `app/vector_store.py`、`app/fusion.py` | FAISS、BM25、RRF |
| `app/rag_pipeline.py`、`app/retrieval_cache.py` | 检索、可选重排、缓存版本和降级 |
| `scripts/eval_m5_retrieval.py` | 检索评测与分组统计 |

<details>
<summary>历史实验、截图、独立启动以及完整接口说明</summary>

## 项目概况

- **演示入口**：[同题切换 Pydantic 版本](#演示按版本检索)，查看同一个问题在两版官方文档中的不同证据。
- **离线实验**：[RRF 与 Cross-Encoder 重排对照](#离线重排对照)，可复现命中数与 CPU 耗时。

- **默认语料**：Pydantic 1.10.15 和 2.7.4 各 8 篇完整官方 Markdown，默认查询 2.7。FastAPI 文档仍可单独加载，用于历史评测或 Support Agent 的 FastAPI 排障演示。
- **混合检索**：MiniLM 向量检索与 BM25 各取 Top-10，RRF 常数 60，默认返回 Top-3。
- **可查看证据**：网页显示回答、候选资料、匹配到候选的引用标签及阶段耗时。
- **可复用接口**：`/search` 和 `/prepare` 不调用生成模型；[Support Agent](https://github.com/wangyr1116/support-agent) 通过 `/search` 复用检索。
- **小样本评测**：6 道冻结留出题，向量 Top-3 证据命中 3/6、混合检索 4/6。这不是回答准确率，也不证明普遍或稳定提升。

## 退款排障知识库

使用 `RAG_CORPUS=refund` 启用退款 Runbook；默认 Pydantic 版本检索模式仍可使用。PowerShell：

```powershell
$env:RAG_CORPUS='refund'
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

离线评测：`uv run python eval_retrieval.py --cases data/m2_refund_eval_cases.json --top-k 5`，独立复跑证据命中为 6/6。资料区分本地沙箱规则与外部公开文档。M3 联调中固定 Workflow 的 12 次检索及动态 Agent 的 4 次检索均成功返回候选，实际诊断结果见 [对照实验报告](https://github.com/wangyr1116/support-agent/blob/main/docs/M3_FINAL_VERIFICATION.md)。三个语料模式通过启动配置选择。

## 数据流

```mermaid
flowchart LR
    D[本地文档] --> C[切块与来源]
    C --> V[MiniLM / FAISS]
    C --> B[BM25]
    Q[用户问题] --> V
    Q --> B
    V --> R[RRF 融合 Top-k]
    B --> R
    R --> S[search 返回候选]
    R --> P[prepare 构建提示词]
    P --> L[DeepSeek 生成]
    L --> A[query 返回回答及引用标签]
```

## 快速启动：FastAPI 资料演示

需要 [uv](https://docs.astral.sh/uv/)；Python 要求及锁定依赖见 `pyproject.toml` 和 `uv.lock`。Windows CMD：

```bat
git clone https://github.com/wangyr1116/rag-qa-system.git
cd rag-qa-system
uv sync --locked
set "RAG_DOCUMENT_DIR=knowledge\fastapi_expanded"
set "RAG_CHUNKING=markdown_tokens"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

访问 <http://127.0.0.1:8000/docs>。此配置下 `GET /documents` 应报告 6 篇资料、127 个切块；`POST /search` 无需生成密钥：

```json
{"question": "Should I raise or return HTTPException?", "top_k": 3}
```

首次加载 Embedding 可能需要下载；检索不调用付费生成 API。

### 生成回答与网页

在启动服务的终端设置密钥，再启动或重启：

```bat
set "DEEPSEEK_API_KEY=your-api-key"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

访问 <http://127.0.0.1:8000/>，尝试 `Should I raise or return HTTPException?`。网页请求默认 Top-3，每次提交调用付费生成 API。密钥仅放本地环境变量。没有密钥时检索仍可用，生成接口返回 503。

## API 导航

| 接口 | 功能 | 调用生成模型 |
| --- | --- | --- |
| `GET /health` | 服务状态 | 否 |
| `GET /documents` | 来源及切块数量 | 否 |
| `GET /config` | 切块、融合与 Embedding 配置 | 否 |
| `POST /search` | 检索候选 | 否 |
| `POST /prepare` | 候选与最终提示词 | 否 |
| `POST /query` | 回答、候选、引用标签与耗时 | 是 |

POST 接口接收 `question` 和可选 `top_k`（默认 3，范围 1–10）。候选包含 `source`、`chunk_id`、`chunk`、`rrf_score` 和 `ranks`。`rrf_score` 越大越靠前，**不是答案置信度**；`ranks` 是各通道从 1 开始的名次，缺席表示未进入该路 Top-10。

引用处理只验证来源标签能否匹配候选，**不自动验证每句话的语义支持，也不证明模型实际依赖该证据**。

## 检索评测

历史固定配置结果：

| 数据集 | 题数 | 向量 Top-3 | RRF Top-3 |
| --- | ---: | ---: | ---: |
| 开发集 | 6 | 5/6 | 6/6 |
| 冻结留出集 | 6 | 3/6 | 4/6 |

指标要求来源符合标注，且切块包含指定证据字符串（开发题支持标注的等价证据）。题集来自同一资料库，留出结果不用于调参；净增一题不能代表显著提升。

复现需要 Embedding 依赖及模型，不调用生成模型；不是启动必需步骤：

```bat
set "RAG_DOCUMENT_DIR=knowledge\fastapi_expanded"
set "RAG_CHUNKING=markdown_tokens"
uv run python eval_retrieval.py --cases data/fastapi_dev_cases.json --top-k 3
uv run python eval_retrieval.py --cases data/fastapi_test_cases.json --top-k 3
```

方法、历史对照、失败案例和指标限制见 [实验记录](docs/experiments.md)。不要为提高留出分数修改既有题目或参数。

## 自定义资料

`RAG_DOCUMENT_DIR` 指向目录，只加载直接子层的非空 UTF-8 `.txt` / `.md`，不递归。`RAG_CHUNKING` 支持 `fixed`、`paragraph`、`markdown_sections`、`markdown_tokens`。

### 演示按版本检索

同一个问题「How do I generate JSON Schema for a Pydantic model?」，切换版本后，检索结果会给出不同的官方方法：

| 资料版本 | 证据中的方法 | 官方原文 |
| --- | --- | --- |
| 1.10 | `BaseModel.schema()` | [Schema](knowledge/pydantic_official/1.10/schema.md) |
| 2.7 | `BaseModel.model_json_schema()` | [Generating JSON Schema](knowledge/pydantic_official/2.7/json_schema.md#generating-json-schema) |

两版各 8 篇完整官方 Markdown，按标题和 token 预算切为 677 个文本块。源地址、版本和 SHA-256 见[语料清单](knowledge/pydantic_official/manifest.json)。Windows CMD 启动命令：

```bat
set "RAG_DOCUMENT_DIR="
set "RAG_VERSION_DOCUMENT_DIR="
set "RAG_DEFAULT_VERSION="
set "RAG_CHUNKING="
uv run --locked uvicorn app.main:app --port 8000
```

无需模型 API 密钥即可查询检索结果：

```bat
curl.exe -s http://127.0.0.1:8000/search -H "Content-Type: application/json" -d "{\"question\":\"How do I generate JSON Schema for a Pydantic model?\",\"version\":\"1.10\"}"
curl.exe -s http://127.0.0.1:8000/search -H "Content-Type: application/json" -d "{\"question\":\"How do I generate JSON Schema for a Pydantic model?\",\"version\":\"2.7\"}"
```

`/search` 先按版本选择索引，再执行 FAISS、BM25 和 RRF。把版本改为 `2.7` 会返回 2.7 的资料，省略版本使用配置的默认版本，指定 `9.9` 返回空结果。网页的版本选项来自 `/config`，回答走 `/query` 并需要模型 API 凭据。设置 `RAG_DOCUMENT_DIR` 为普通语料目录并清空 `RAG_VERSION_DOCUMENT_DIR` 后重启，可以切到普通语料模式。

服务启动时重建内存索引，更改资料或配置后需重启。无语料目录配置时，服务默认加载上述 Pydantic 文档。

MiniLM 配置文本上限 256 tokens，`markdown_tokens` 计入标题与特殊 token，并检查入库长度。解析器不是完整 Markdown 实现；展开的代码片段不保证可独立执行。

### 演示界面截图

网页问答页提供版本选择；Swagger UI 可查看完整 API，或直接试用按版本检索的 `/search`。

![网页问答界面与资料版本选择](docs/images/rag-web-ui.png)

![Swagger UI 中的版本检索请求](docs/images/rag-search-api.png)

![RAG QA System API 文档](docs/images/rag-api-docs.png)

## 离线重排对照

在同一份 FastAPI 语料上比较 RRF 与 Cross-Encoder。FAISS 和 BM25 各召回 10 条，RRF 融合后最多取 10 条候选。两组分别直接取前 3 条，或由 `cross-encoder/ms-marco-MiniLM-L6-v2` 在 CPU 上对同一批候选重排后取前 3 条。

| FastAPI 开发题集 | RRF Top-3 | RRF + Cross-Encoder Top-3 | 原实验重排增量中位耗时 |
| --- | ---: | ---: | ---: |
| [15 题](data/fastapi_rerank_dev_cases.json) | 13/15 | 13/15 | 161.8 ms |
| [24 题](data/fastapi_rerank_followup_cases.json) | 19/24 | 22/24 | 约 171 ms |

命中表示前 3 个切块中有题目预先标注的文档和证据片段。耗时包含配对、打分和排序，不含模型加载，复跑时间随机器变化。离线评测通过 `--rerank` 开启 Cross-Encoder。

在 Windows CMD 的仓库目录下运行。每条命令都会在同一次评测中输出 RRF 和重排结果，无需生成模型 API Key：

```bat
set "RAG_DOCUMENT_DIR=knowledge\fastapi_expanded"
uv run --locked python eval_retrieval.py --cases data/fastapi_rerank_dev_cases.json --chunking markdown_tokens --top-k 3 --rerank
uv run --locked python eval_retrieval.py --cases data/fastapi_rerank_followup_cases.json --chunking markdown_tokens --top-k 3 --rerank
```

### 服务开关与双版本回归

默认使用 RRF。在 Windows CMD 启动服务前执行 `set "RAG_RERANK=1"`，即可让 `/search`、`/prepare` 和 `/query` 共用重排。此时 `/config` 显示 `hybrid_rrf_rerank`，清空变量后重启恢复默认策略。

用 [Pydantic 双版本开发集](data/pydantic_rerank_dev_cases.json) 对同一个真实 `/search` 入口做开关对照。固定 16 篇、677 块语料与查询版本，6 个问题分别查询 1.10 和 2.7，共 12 个用例：

| 配置 | Top-3 指定证据命中 | 本机接口耗时中位数 |
| --- | ---: | ---: |
| RRF | 7/12 | 12.1 ms |
| RRF + Cross-Encoder | 10/12 | 182.7 ms |

两组候选均来自请求指定版本。指标基于开发样本和一次 CPU 测量，包含接口与检索耗时，不含模型加载或回答生成。

## 测试与文件导航

准备链路检查使用假检索器和假生成器，不调用真实模型：

```bat
uv run python test_prepare.py
```

它验证融合候选进入提示词、提示词传给生成层、合法引用保留及虚构引用过滤。原始数据结构检查可在清除语料配置后运行 `uv run python test_eval_data.py`。

**不要直接批量执行所有 `test_*.py`**：部分历史脚本（如 `test_llm.py`、`test_retrieval.py`）以及 `check_generation.py` 会调用真实生成 API。

| 路径 | 职责 |
| --- | --- |
| `app/chunker.py` / `app/document_loader.py` | 文档读取与切块 |
| `app/vector_store.py` / `app/fusion.py` | 两路检索与融合 |
| `app/rag_pipeline.py` / `app/prompts.py` / `app/citations.py` | 提示词、生成编排与引用标签 |
| `app/main.py` / `app/static/index.html` | API 与网页 |
| `data/*_cases.json` / `eval_retrieval.py` | 标注与评测 |
| `knowledge/fastapi_expanded` | 固定版本演示语料 |

## 来源与限制

语料固定于 FastAPI 提交 `f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`；原文、展开示例的清单及上游许可证保留在 `knowledge/fastapi` 和 `knowledge/fastapi_expanded`。启动不必重新导入；导入脚本遇到已有目录会停止。

已有单题回答及证据人工核对、独立本地克隆目录启动验证；后者仍可能共享缓存，不等于全新机器部署。

学习原型，尚无完整回答质量评测、稳定拒答保证、语义引用验证、认证授权、并发性能或生产部署验证。资料相关不等于足以支持答案；拒答规则只由提示词引导。

## 可选 Redis 检索缓存

设置 `RAG_REDIS_URL=redis://127.0.0.1:6379/0` 启用检索结果缓存，`RAG_CACHE_TTL` 默认 120 秒。缓存键包含索引版本、问题、版本、过滤条件、Top-K 及重排开关。文档更新、删除或重建后切换索引版本，旧缓存自然过期；Redis 连接异常时回退本地检索。SQLite 仍为资料事实源。Compose 由相邻 `api-portal/compose.m5.yml` 提供。

本机验证使用 Memurai Developer（Redis 7.2.5 兼容协议），通过真实 HTTP 检索缓存命中、删除失效和连接异常降级测试，复现脚本为 `python scripts/verify_redis_cache.py`。一次本地示例为冷查询 26.45ms、热查询 3.10ms，仅作为单次示例，未进行压力测试。

</details>
