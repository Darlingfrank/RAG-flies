# RAG 知识库（RAG Knowledge Base）

一个面向企业内网的知识库问答系统：文档入库 → 混合检索 → 多轮问答 → 权限隔离 → 答案校验 → 可观测性 → 评测。

后端 FastAPI + PostgreSQL/pgvector + Redis + Celery，前端 React 19 + Vite + antd 6。
同时提供 **MCP Server**，可被 Cursor 等外部 Agent 直接调用。

---

## 功能

### 文档入库

- 支持 PDF / DOCX / Markdown / HTML，用 **Docling** 解析（保留表格与版面结构）
- **混合切分**（HybridChunker）：按标题层级切块，单块约 600 字，带 `chunk_index` / `section_path` / `chunk_hash`
- 向量化后落库（1024 维，pgvector + HNSW 索引）
- 原始文件存 **腾讯云 COS**，按 `sha256` 幂等去重
- **异步入库**：Celery 任务化，带进度上报（`progress_done / progress_total`）
- **增量重建**：按 `chunk_hash` 对齐，只对新增 chunk 重新 embedding，版本号 `+1`

### 检索

- 向量检索（余弦相似度）+ 全文检索（PostgreSQL `zhparser` 中文分词 + GIN 索引）
- **RRF 融合**（k=60）合并两路结果
- 可选 **Reranker**（`qwen3-rerank`）
- 文档级权限过滤：`permission_tags` 数组重叠匹配，空数组视为公开

### 问答

- LangGraph 状态机：query 路由 → 检索 → rerank → 生成 → 答案校验
- **SSE 流式输出**，带引用角标（citation 含文档名、页码、原文片段）
- **拒绝回答**机制：上下文不足或校验未通过时返回统一拒答文案
- 多轮会话管理（历史窗口 5 轮，`seq` 保证顺序）

### 性能与保护

- **语义缓存**：RedisVL `SemanticCache`，按「权限范围哈希」隔离，相似度阈值可配
- **滑动窗口限流**：Redis Sorted Set + `MULTI/EXEC`，按用户每分钟配额
- 命中缓存的回答走快路径，跳过检索与 LLM 调用

### 权限

- JWT 认证 + RBAC（角色 → 权限标签）
- 文档可见性：`admin` 全量，普通用户按有效权限标签过滤
- 用户 / 角色管理界面

### 可观测与评测

- **LangSmith** trace 接入，前端展示 trace 面板
- RAGAS 评测：faithfulness / answer relevancy / context precision
- **Bad Case 归因**（13 类）

### MCP Server

挂载于 `/mcp`（Streamable HTTP，stateless），5 个工具：

| 工具 | 说明 |
|---|---|
| `ask_knowledge_base` | 向知识库提问，返回带引用的答案 |
| `upload_document` | 上传文件（仅管理员）|
| `list_documents` | 分页列出可见文档 |
| `get_document_status` | 查文档状态与入库进度 |
| `get_knowledge_base_stats` | 文档数 / chunk 数 / 最近入库时间 |

---

## 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.12、FastAPI 0.141、SQLAlchemy 2.0 (async)、Alembic |
| 数据库 | PostgreSQL 16 + pgvector + zhparser |
| 缓存 / 队列 | Redis Stack（RedisVL、Celery broker/backend）|
| 文档处理 | Docling 2.129、LangChain 1.6 |
| LLM | 阿里云百炼（DashScope）：`qwen-plus`、`text-embedding-v3`、`qwen3-rerank` |
| 编排 | LangGraph 1.2、Celery 5.6 |
| 评测 | RAGAS 0.4 |
| 前端 | React 19、TypeScript 6、Vite 8、antd 6、TanStack Query 5、zustand 5 |
| 对象存储 | 腾讯云 COS |

---

## 快速开始

### 依赖

- Docker + Docker Compose
- Python 3.12、[uv](https://docs.astral.sh/uv/)
- Node.js 20+

### 启动

```bash
# 1. 配置环境变量
cp .env.example .env
# 填入 COS / DashScope 凭据，修改 JWT_SECRET 与管理员密码

# 2. 起数据库与缓存
docker compose up -d

# 3. 后端依赖 + 迁移
cd backend
uv sync
export HF_ENDPOINT=https://hf-mirror.com   # Docling 模型走国内镜像
.venv/bin/python -m alembic upgrade head

# 4. 启动 API（含 MCP）
.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 5. 启动 Celery worker（异步入库必需）
.venv/bin/celery -A app.celery_app worker -l info --pool=threads --concurrency=4

# 6. 前端
cd ../frontend
npm ci
npm run dev -- --host 0.0.0.0
```

打开 http://localhost:3000 ，用 `.env` 里配置的管理员账号登录。

> **`--pool=threads` 不是可选项**：pipeline 每个任务用 `asyncio.run()` 起独立
> event loop，prefork 模式下 asyncpg 连接会跨 loop，报
> `got Future attached to a different loop`。

### 通过 MCP 调用

```json
{
  "mcpServers": {
    "rag-kb": {
      "url": "http://localhost:8000/mcp/",
      "headers": {
        "Authorization": "Bearer <从 /api/auth/login 拿到的 access_token>"
      }
    }
  }
}
```

> URL 末尾的斜杠不能省：`/mcp` 会 307 重定向，部分客户端不跟随 POST 的 307。

---

## 目录结构

```
backend/
├── app/
│   ├── main.py              FastAPI 入口 + lifespan
│   ├── celery_app.py        Celery 实例
│   ├── api/
│   │   ├── deps.py          鉴权依赖（CurrentUser / CurrentAdmin / RateLimited）
│   │   ├── routes/          auth chat documents evaluations health roles users
│   │   └── schemas/         请求/响应模型
│   ├── core/                config bootstrap exceptions logging
│   │                        observability rate_limiter redis security
│   ├── db/
│   │   ├── session.py       engine / AsyncSessionLocal / task_session
│   │   ├── repositories/    数据访问层（9 个 repo）
│   │   └── seed.py          首次启动建管理员与内置角色
│   ├── models/models.py     ORM 定义
│   ├── services/            业务逻辑（9 个 service）
│   ├── ingestion/           parser splitter embedder pipeline tasks
│   ├── retrieval/           vector keyword hybrid
│   ├── llm/                 models prompts reranker answer_verifier agent_planner
│   ├── workflows/           LangGraph 图 + nodes
│   ├── mcp_server/          FastMCP 实例、工具、鉴权
│   └── evaluation/          dataset scoring ragas_runner
├── alembic/versions/        11 个迁移
└── deploy/                  部署手册、Nginx、systemd、生产 .env 模板

frontend/
└── src/
    ├── pages/               9 个页面
    ├── components/          12 个组件
    ├── api/                 client / chatStream / queryKeys
    └── client/              openapi-ts 生成的 SDK
```

---

## 数据模型

核心表：`documents`、`document_chunks`、`conversations`、`messages`、
`answer_citations`、`users`、`roles`、`user_roles`、`evaluation_runs`、
`evaluation_items`、`ingestion_tasks`。

关键索引：

```sql
ix_document_chunks_embedding_hnsw    hnsw (embedding vector_cosine_ops)
ix_document_chunks_content_tsv       gin  (content_tsv)
ix_documents_permission_tags         gin  (permission_tags)
ix_ingestion_tasks_document_created  btree (document_id, created_at desc)
```

---

## 部署

见 [`deploy/DEPLOY.md`](deploy/DEPLOY.md)：云服务器 + 宝塔面板 + Nginx 反向代理 +
systemd 托管，含验收清单与故障排查对照表。

配套文件：

- `deploy/nginx-rag-kb.conf` — 站点配置（含 SSE 关缓冲、SPA 路由回退）
- `deploy/rag-kb-api.service` — uvicorn 单元（监听 `127.0.0.1:8100`）
- `deploy/rag-kb-worker.service` — Celery worker 单元
- `deploy/.env.production.example` — 生产配置模板（标注了必改项）

---

## 环境变量

完整清单见 [`.env.example`](.env.example)。几个关键项：

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://user:pass@host:port/db` |
| `REDIS_URL` | 应用客户端（缓存 / 限流）|
| `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | 建议用不同 db 编号隔离 |
| `EMBEDDING_DIM` | 必须与模型输出维度一致（`text-embedding-v3` = 1024）|
| `SEMANTIC_CACHE_MIN_SIMILARITY` | 余弦阈值，小知识库建议 0.95 |
| `RATE_LIMIT_PER_MINUTE` | 单用户每分钟写请求配额 |
| `HF_ENDPOINT` | 国内建议 `https://hf-mirror.com` |

---

## 已知限制

- `file_service.download` 未处理 COS `NoSuchKey`，文件丢失时返回 500 而非 404
- 语义缓存阈值 0.92 在小型知识库上可能命中语义相近但实际不同的问题，生产建议 0.95
- 前端未做按用户隔离的会话草稿持久化

---

## License

仅供学习与研究使用。
