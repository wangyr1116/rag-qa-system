# RAG QA System

基于 FastAPI 文档的检索增强问答原型：按模型 token 预算切块，以 FAISS + BM25 双路召回、RRF 融合排序，为模型回答提供可追溯的候选证据。

**Python 3.14+ · FastAPI · Sentence Transformers · FAISS · BM25 · RRF**

## 项目概况

- **固定语料**：6 篇 FastAPI 官方英文教程，展开上游代码示例后生成 127 个切块，保留来源、版本及许可证。
- **混合检索**：MiniLM 向量检索与 BM25 各取 Top-10，RRF 常数 60，默认返回 Top-3。
- **可查看证据**：网页显示回答、候选资料、匹配到候选的引用标签及阶段耗时。
- **可复用接口**：`/search` 和 `/prepare` 不调用生成模型；[Support Agent](https://github.com/wangyr1116/support-agent) 通过 `/search` 复用检索。
- **小样本评测**：6 道冻结留出题，向量 Top-3 证据命中 3/6、混合检索 4/6。这不是回答准确率，也不证明普遍或稳定提升。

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

`knowledge/pydantic_versions` 含两篇根据 Pydantic 官方文档整理的短样例，用来复现同一个问题在 1.10 和 2.7 下需要不同证据。Windows CMD 启动命令：

```bat
set "RAG_VERSION_DOCUMENT_DIR=knowledge\pydantic_versions"
set "RAG_DEFAULT_VERSION=2.7"
uv run --locked uvicorn app.main:app --port 8000
```

无需模型 API 密钥即可查询检索结果：

```bat
curl.exe -s http://127.0.0.1:8000/search -H "Content-Type: application/json" -d "{\"question\":\"How do I validate each list item?\",\"version\":\"1.10\"}"
```

`/search` 先按版本选择索引，再执行 FAISS、BM25 和 RRF。把版本改为 `2.7` 会返回 2.7 的资料，省略版本使用配置的默认版本，指定 `9.9` 返回空结果。`/query` 也接收版本参数，生成阶段仍需要模型 API 凭据。`/config` 显示可用版本和默认版本。设置 `RAG_VERSION_DOCUMENT_DIR=` 并重启，即可回到普通语料模式。

不设变量时使用 `data/sample.txt` 和 `data/rag_operations.txt`，默认 `paragraph`。上面的演示显式启用 FastAPI 扩展语料与 token 切块。服务启动时重建内存索引，更改资料或配置后需重启。

恢复原始样例：

```bat
set "RAG_DOCUMENT_DIR="
set "RAG_CHUNKING="
```

MiniLM 配置文本上限 256 tokens，`markdown_tokens` 计入标题与特殊 token，并检查入库长度。解析器不是完整 Markdown 实现；展开的代码片段不保证可独立执行。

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
