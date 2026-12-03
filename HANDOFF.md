# RAG 知识库项目 — Agent 交接技术文档

> **文档用途**：交接给下一个 agent，使其能在不重复踩坑的前提下继续本项目的开发。
> **最后更新**：第 12 章（Redis 语义缓存 + 限流 + Celery 异步入库 + 增量重建）完成时。
> **阅读顺序建议**：第 1（项目为何物）→ 第 2（环境事实）→ 第 4（协作契约）
> → 第 6（已知坑，**最重要**）→ 其余按需查阅。

---

## 1. 项目概览

### 1.1 这是什么

一个**教学用途的企业级 RAG 知识库**

- **项目路径（WSL）**：`~/rag-knowledge-base/` = `/home/darlingxxj/rag-knowledge-base/`
- **Windows 侧访问**：`\\wsl$\Ubuntu\home\darlingxxj\rag-knowledge-base\`
- **代码托管**：无 git remote（本地仓，`.env` 已 gitignore）
- **后端**：FastAPI + SQLAlchemy 2.0 async + PostgreSQL 16 + pgvector + zhparser
- **前端**：React 19 + TypeScript + Vite + antd 6 + TanStack Query 5
- **基础设施**：Docker（Postgres / Redis Stack）、Celery worker、LangSmith 观测

### 1.2 已完成章节

| 章 | 主题 | 关键产出 |
|---|---|---|
| 1–4 | 环境 + 文档入库 | WSL2、nvm/Node、Docker、解析→切分→向量化→落库 |
| 5 | 混合检索 | vector + 全文检索 + RRF 融合（k=60）|
| 6 | 问答与流式 | SSE、LangGraph 子图、拒绝回答 |
| 7 | 查询优化 | query 路由、HyDE、multi-query、agentic 循环 |
| 8 | 答案质量 | reranker、answer verifier、会话管理 |
| 9 | 可观测性 | LangSmith trace（一轮问答 22 个 run）|
| 10 | 评测 | RAGAS + 13 类 Bad Case 归因 + 评测前后端 |
| 11 | 用户体系 | RBAC、JWT、文档级权限过滤（数组重叠 + GIN）|
| 12 | 性能与异步 | Redis 语义缓存、滑动窗口限流、Celery 异步入库、增量重建 |

### 1.3 技术栈版本（**实测，不是 package.json 声明**）

```
Python            3.12.14
fastapi           0.141.1        sqlalchemy     2.0.54
pydantic          2.13.5         asyncpg        0.31.0
alembic           1.20.0         pgvector       0.5.0
langgraph         1.2.12         langchain-core 1.6.4
langchain-openai  1.6.3          langchain-community 0.4.1
docling           2.129.0        ragas          0.4.3
redis             6.4.0          redisvl        0.28.0
celery            5.6.3          bcrypt         5.0.0
pyjwt             2.15.1         openai         3.3.0   ← 被 ragas 降级过
datasets          5.1.0          instructor     1.17.0

react             19.2.8         antd           6.6.5
vite              8.3.0          typescript     6.0.2
zustand           5.0.15         @tanstack/react-query 5.103.2
react-router-dom  7.18.4         @hey-api/openapi-ts   0.99.0
oxlint            1.81.0
```

**规模**：后端 38 个 API 操作 / 27 条路径；前端 9 页面 + 12 组件 + 7 api 模块。

---

## 2. 环境事实（**违反这些会让服务起不来**）

### 2.1 端口

| 服务 | 端口 | 说明 |
|---|---|---|
| 后端 uvicorn | **8000** | 未被 Windows 预留 |
| 前端 Vite | **3000** | **不能改 5173** —— Windows `netsh` 保留了若干区段（实测 50000-50059 等），WSL mirrored 网络下这些端口无法绑定 |
| PostgreSQL | **54320** | 映射到容器内 5432；5432 本身也被预留 |
| Redis | **6379** | 未预留，可用 |

**验证端口是否可用**：
```bash
netsh interface ipv4 show excludedportrange protocol=tcp   # Windows 侧
ss -tlnp | grep -E ":3000|:8000|:6379"                     # WSL 侧
```

### 2.2 网络模式

WSL 使用 **mirrored networking** + `hostAddressLoopback=true`（`~/.wslconfig`）。
所以 WSL 内的服务可被 Windows 的 `127.0.0.1:<port>` 直接访问。

### 2.3 Docker

```yaml
# /etc/docker/daemon.json
{
  "registry-mirrors": ["https://docker.1panel.live", "https://docker.m.daocloud.io"],
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" }
}
```

**Storage driver 是 `overlayfs`（containerd snapshotter）** —— 数据**不在** `/var/lib/docker`，
所以 `du -sh /var/lib/docker` 显示 4KB 是正常的，**不要据此判断拉取是否卡住**。
判断拉取进度请看 `docker pull` 的输出或 `docker images`。

### 2.4 文件系统差异（**高频踩坑**）

| 位置 | 路径 | 特性 |
|---|---|---|
| 项目代码 | WSL ext4（`~/rag-knowledge-base/`） | Vite 监听正常、性能好 |
| 临时/工具脚本 | Windows 盘（`/mnt/d/WSL/`） | 9p 文件系统，**Vite 监听不到** |

**9p 是 8 秒左右延迟**：把文件写到 `/mnt/d/WSL` 后立刻读，可能读到旧内容。需要 `sync` 或加 sleep。

---

## 3. 服务启动与运维

### 3.1 启动命令（**照抄**）

```bash
# ① 基础设施
cd ~/rag-knowledge-base
docker compose up -d                    # Postgres + Redis

# ② 后端（Windows 侧用 background job 起）
wsl.exe -d Ubuntu -- bash -lc 'cd ~/rag-knowledge-base/backend && \
  export HF_ENDPOINT=https://hf-mirror.com && \
  exec .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000'

# ③ Celery worker（第 12 章起必需）
wsl.exe -d Ubuntu -- bash -lc 'cd ~/rag-knowledge-base/backend && \
  export HF_ENDPOINT=https://hf-mirror.com && \
  exec .venv/bin/celery -A app.celery_app worker -l info \
       --pool=threads --concurrency=4'

# ④ 前端
wsl.exe -d Ubuntu -- bash -lc 'cd ~/rag-knowledge-base/frontend && \
  exec npm run dev -- --host 0.0.0.0 --force'
```

**`HF_ENDPOINT=https://hf-mirror.com` 必须设置**，否则 docling 下载模型走官方站（国内极慢）。
`main.py` 里有 `bridge_env()` 会把 `.env` 的值注入 `os.environ`，但那只在 Python 进程内生效，
Celery worker 的导入时机不同，所以**命令行也显式 export 一份**。

### 3.2 健康检查

```bash
curl -s http://127.0.0.1:8000/api/health | python3 -m json.tool
# {"status":"ok","detail":null}
curl -s http://127.0.0.1:8000/api/health/db
curl -s http://127.0.0.1:8000/api/health/cos

docker exec rag-kb-postgres pg_isready -U rag -d rag_kb
docker exec rag-kb-redis redis-cli ping
docker inspect --format='{{.State.Health.Status}}' rag-kb-postgres rag-kb-redis
```

### 3.3 登录凭据

```
用户名 admin / 密码 admin      （由 db/seed.py 首次启动时创建）
```

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"admin"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/documents
```

### 3.4 数据库

```bash
docker exec rag-kb-postgres psql -U rag -d rag_kb -c "\dt"
docker exec rag-kb-postgres psql -U rag -d rag_kb -c "\d documents"
```

**迁移链（head = `2a10b8a36d85`）**：
```
b8c0128bdc95  init documents and document_chunks
638e36d93a1e  add label to document_chunks
cc1653df67d1  add conversations messages answer_citations
71568f40bcb6  add seq to messages
e8e30c985c54  add hybrid retrieval support
debe30933de9  not null on content_tsv
ea7088d16118  add evaluation tables
7f602481a69b  refusal_correct not null
b339ef8705da  add auth tables and permission tags
64d15cd1a94b  add auth tables and permission tags   ← 真实内容
2a10b8a36d85  add ingestion_tasks table and document version   ← HEAD
```

---

## 4. 与用户的协作契约（**先读这节再动手**）

### 4.1 工作模式

agent 需要：

1. **先验证前置条件** —— 教程假设的 API/字段/文件在本项目里是否真的存在
2. **按实际版本适配代码** —— 教程可能用的是不同版本或不同项目结构
3. **显式报告差异** —— 教程的 typo、版本漂移、遗漏的代码，必须指出来
4. **实证验证后才报告完成** —— 不允许"应该能跑"就宣布完成

### 4.2 用户的硬性约束（**原文**）

> **「不要额外自己添加内容，一切按照我发的教程为准」**

**含义**：
- 教程没给的实现**不要自己发挥**（哪怕觉得很简单）
- 教程没给的文件**不要自己创建**
- 例外：**教程引用了未定义的东西时，必须提出来而不是静默偏离**

**历史教训**：
- 第 10 章教程没给 `UsersPage`/`RolesPage`，agent 自己写了个最小版 → 后来教程给了正式版，最小版被替换
- 第 12 章教程说「`_run_reindex` 会在增量索引一节实现」，agent 写了 `raise NotImplementedError` 占位（正确做法）
- 第 12 章教程说「加一个 `reindex` 方法」但没给代码 → agent **停下等待**（正确做法）

### 4.3 用户曾两次严厉纠正

```
「并没有完成」                                    ← agent 声称完成但实际没验证
「我在配置项和.env怎么没有看到」                    ← agent 说改了配置但用户看不到
```

**根因**：`pydantic-settings` 匹配 `alias` 而非字段名；且项目**有两个 `Settings` 类并存**（已被删除）。
**教训**：改配置后必须**打印实际读到的值**证明生效。

### 4.4 报告风格（用户认可的格式）

- 用中文
- 表格/代码块呈现实测数据
- **明确区分「教程的问题」和「我自己的失误」** —— 用户重视这个区分
- 失败要如实报告，包括不可复现的偶发失败
- 每轮结尾给：备份路径、服务状态、下一步建议

---

## 5. 代码架构

### 5.1 后端目录

```
backend/
├── app/
│   ├── main.py                    FastAPI 入口 + lifespan（seed 初始化）
│   ├── celery_app.py              Celery 实例（broker=redis/1, backend=redis/2）
│   ├── api/
│   │   ├── deps.py                鉴权依赖（CurrentUser/CurrentAdmin/RateLimited）
│   │   ├── error_handlers.py      AppException → JSON
│   │   ├── routes/                auth chat documents evaluations health roles users
│   │   └── schemas/               auth chat common documents evaluations users roles
│   ├── core/
│   │   ├── config.py              Settings（pydantic-settings + alias）
│   │   ├── bootstrap.py           .env → os.environ 桥接（HF_ENDPOINT 等）
│   │   ├── exceptions.py          AppException 体系（含 401/403/409/429）
│   │   ├── logging.py             结构化日志
│   │   ├── observability.py       LangSmith 配置 + trace_id 读取
│   │   ├── rate_limiter.py        滑动窗口限流（Sorted Set + pipeline）
│   │   ├── redis.py               Redis 异步客户端单例
│   │   └── security.py            bcrypt + JWT
│   ├── db/
│   │   ├── base.py  session.py    engine / AsyncSessionLocal / task_session
│   │   ├── models.py              ⚠️ **shim**，真实模型在 app/models/models.py
│   │   ├── seed.py                首次启动建 admin + 内置角色
│   │   └── repositories/          9 个 repo（conversation document chunk citation
│   │                              evaluation user role ingestion_task）
│   ├── models/models.py           ⚠️ **真实 ORM 定义在这里**
│   ├── services/                  9 个 service
│   ├── ingestion/                 parser splitter embedder pipeline tasks
│   ├── retrieval/                 vector keyword hybrid retriever
│   ├── llm/                       models prompts query_rewriter reranker
│   │                              answer_verifier agent_planner
│   ├── workflows/                 LangGraph 图 + nodes/ + rag_state
│   ├── storage/file_service.py    COS 封装
│   └── evaluation/                dataset scoring ragas_runner datasets/*.jsonl
└── alembic/versions/              11 个迁移
```

### 5.2 关键架构决策

**（a）`app/db/models.py` 是 shim**

项目是**扁平结构** `app/`（教程假设 `app/db/models.py` 直接定义模型）。
为了同时满足两者，`app/db/models.py` 从 `app/models/models.py` **re-export**。
新增 ORM 类时**两处都要改**（真实定义 + shim 的 `__all__`）。

**（b）per-task DB engine（第 12 章）**

```python
# app/db/session.py
engine = create_async_engine(...)          # Web 进程用
AsyncSessionLocal = async_sessionmaker(...)

@asynccontextmanager
async def task_session():                   # Celery 任务用
    task_engine = create_async_engine(..., poolclass=NullPool)
    ...yield session...
    finally: await task_engine.dispose()
```

**原因见第 6.1 节 —— 这是必须遵守的约束，改回去会让并发 Celery 任务全部失败。**

**（c）权限过滤**

```python
# app/db/repositories/chunk_repo.py
def _permission_where(permission_tags: list[str] | None) -> ColumnElement[bool] | None:
    """None / 含 "*" -> 不加条件；否则 空数组视为公开 OR 数组重叠"""

# document_repo 反向 import 复用（无循环依赖）
from app.db.repositories.chunk_repo import _permission_where
```

`_viewer_tags(user)` 在路由层：admin → `None`，普通用户 → `compute_user_permission_tags(user)`。

**（d）LangGraph 状态**

```python
class RAGState(TypedDict, total=False):
    conversation_id: UUID
    question: str
    permissions: list[str]       # 由 service 进图前注入
    trace_id: str | None
    ...
```

**（e）语义缓存**

用 RedisVL 的 `SemanticCache`，**权限范围用「排序后集合的 sha256」作单一 Tag 值** ——
因为 RediSearch 的 Tag 是 any-of 语义，要表达「集合完全相等」必须哈希。

```python
def _scope_key(permission_scope: list[str]) -> str:
    canonical = "\x00".join(sorted(permission_scope))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

---

## 6. 已知坑与技术债（**最重要的一节**）

### 6.1 ⚠️ Celery + asyncpg event loop（**两个真实 bug，已修，不要改回去**）

**症状**：
```
RuntimeError: Task ... got Future <Future pending> attached to a different loop
```

**为什么发生**：
- Celery worker 是长期驻留进程
- 每个任务用 `asyncio.run()` 起**新的 event loop**
- 但 `AsyncSessionLocal` 的 engine 连接池**绑定在创建它的 loop 上**

**两个层次**：

| 场景 | 现象 | 修法 |
|---|---|---|
| 串行（concurrency=1） | 第 1 个任务成功，第 2 个起全失败 | 任务结束 `engine.dispose()` |
| **并发（`--pool=threads --concurrency=N`）** | **N 个任务全部失败** | **每个任务独立 engine（`task_session`）** |

**只有第二种方案是完整的**。第一个是 agent 的中间尝试，已被 `task_session` 取代。

**约束**：`pipeline.py` 里所有 DB 访问**必须**用 `task_session()`，
`pipeline.py` 的模块文档字符串里有警告注释。改成 `AsyncSessionLocal` 会让并发任务全挂。

---

### 6.2 ⚠️ Vite dev server 在 WSL 上的文件监听失效

**症状**：改了前端代码，浏览器行为不变；或白屏报
`SyntaxError: The requested module '/src/client/sdk.gen.ts' does not provide an export named 'X'`

**根因**：项目在 WSL ext4，但 agent 用脚本（Python/heredoc）改文件时，
Vite 的 inotify 监听**不触发**。实测：磁盘 512 行 vs Vite serve 158 行。

**必须做**：用脚本改前端文件后**重启 Vite**：
```bash
pkill -f "vite --host"; sleep 3
# 再重新起（用 --force 清缓存）
npm run dev -- --host 0.0.0.0 --force
```

**验证 Vite 是否已加载新代码**：
```bash
curl -s "http://127.0.0.1:3000/src/client/sdk.gen.ts" | grep -c "<新函数名>"
```

---

### 6.3 ⚠️ antd 6 的 API 与 antd 5 差异（**踩过 8 次**）

| 组件 | 弃用 | 替代 | 备注 |
|---|---|---|---|
| `Card` | `bordered` | `variant="outlined"` | |
| `List` | 整个组件 | **`Listy`** | API 完全不同：`items` + `itemRender`，**无 `bordered`** |
| `Drawer` | `width` | `size`（接受数字） | |
| `Alert` | `message` | **`title`** | |
| `Space` | `direction` | `orientation` | |
| `Statistic` | `valueStyle` | `styles.content` | |

**不弃用**（确认过）：`Modal.width`、`Descriptions.bordered`、`Table.bordered`、`List.bordered`

**DOM 结构差异**（写测试脚本时会踩）：
```
.ant-modal-content   →  .ant-modal-container        （改了！）
按钮文字 "登录"       →  "登 录"                      （两个汉字间自动插空格）
Dropdown 触发         →  mouseenter/mouseover 才能展开
```

**`Form.Item` 的 label 选择器**：用 `label[for]` 才能排除 `Checkbox.Group` 的选项 label。

**`useForm` 的 `not connected` 警告**：
起因是 `Modal destroyOnHidden` + 在打开前调 `form.setFieldsValue()`。
`formHooked` 是粘性标志，Form 挂载过就永久为 true。
**修法**：去掉 `destroyOnHidden`（简单表单反而更优，Form 常驻，`resetFields()` 仍能重置）。

---

### 6.4 ⚠️ 教程代码的真实 bug（agent 已修 7 个）

| # | 位置 | 症状 | 修法 |
|---|---|---|---|
| 1 | `user_service.refresh(user, attribute_names=["roles"])` | UPDATE 路径 500：`MissingGreenlet`（`updated_at` 有 `onupdate=func.now()`，只刷 roles 让它保持 expired） | `refresh(user)` 不带 `attribute_names` |
| 2 | `file_service.download` 不 catch COS 404 | 文件丢失时返回 500 + 裸 COS XML | **尚未修**（第 8 章遗留） |
| 3 | `role_service` 的 `RoleRepository` import | 拆 repo 后未同步 | 改从 `role_repo` 导入（`mypy` 抓到） |
| 4 | `_viewer_tags` 批量替换 | agent 用 `str.replace` 把函数体自己也替换了 → 无限递归 | 手工修正 |
| 5 | `_run_incremental` 的 `to_update` | 改的是**已关闭 session 的脱离对象**，`chunk_index` 等更新不落库 | 在当前 session 按 id 重新挂载后再改 |
| 6 | Celery 串行任务 | 见 6.1 | `engine.dispose()` → `task_session()` |
| 7 | `space.direction` / `alert.message` 等 | antd 6 弃用 | 见 6.3 |

**#2 仍未修**，建议优先处理。

---

### 6.5 其他环境坑

**（a）9p 文件系统延迟**
写到 `/mnt/d/` 后立刻读可能得到旧内容。需要 `sync` 或等 1-2 秒。
**后果**：agent 的脚本把文件写到 `/mnt/d/WSL/` 再读回时会读到旧版。

**（b）PowerShell 显示中文乱码**
`wsl.exe ... | Out-String` 输出 UTF-8 中文会 mojibake。**这是显示问题，不是数据损坏**。
要读中文输出，写到文件再用 `read` 工具看。

**（c）`grep` 的 `-c` 计数容易误读**
```
grep -c langsmith   = 6    （只匹配小写）
grep -ci langsmith  = 13   （忽略大小写）
grep -c LANGSMITH   = 5    （只匹配大写）
```
三个都对，是不同 pattern。**得出"缺失"结论前先确认 pattern**。

**（d）PowerShell `Select-String` 在 WSL 输出上不可靠**
建议：把输出写到文件，再用工具读。

**（e）`node --check` 对 `.mjs` 可用**，写测试脚本后建议先做语法检查。

---

## 7. 验证方法与工具

### 7.1 三层验证策略

| 层 | 工具 | 能发现什么 | 发现不了什么 |
|---|---|---|---|
| 静态 | `ruff` + `mypy`（后端）<br>`tsc` + `oxlint`（前端） | 类型错、import 错、未用变量 | **运行时行为、关键字参数漏传** |
| ASGI | `httpx.ASGITransport(app)` | 路由契约、鉴权、权限、DB 行为 | 前端渲染、浏览器 API |
| 浏览器 | Chrome DevTools Protocol | **真实的端到端行为** | —— |

**关键教训**：`ruff` + `mypy` **都发现不了**「新增了关键字参数但漏改调用方」——
因为关键字参数有默认值时旧调用仍是合法 Python。
**只有 ASGI 层的真实请求能发现。**

**另一个教训**：`sdk.gen.ts` 陈旧导致白屏，`tsc`/`oxlint`/`vite build` **全部通过**，
**只有真实浏览器运行**才暴露。

### 7.2 后端验证脚本（`/mnt/d/WSL/`）

```bash
cd ~/rag-knowledge-base/backend
export HF_ENDPOINT=https://hf-mirror.com

# 权限隔离（35 项）
cp /mnt/d/WSL/verify-permissions.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py

# 语义缓存（16 项）
cp /mnt/d/WSL/verify-semantic-cache.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py

# 限流（17 项）
cp /mnt/d/WSL/verify-rate-limit.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py

# Celery 单任务 / 并发任务
cp /mnt/d/WSL/verify-celery-ingest.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py
cp /mnt/d/WSL/verify-celery-sequence.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py

# 增量重建算法 / 端到端
cp /mnt/d/WSL/verify-reindex-algo2.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py
cp /mnt/d/WSL/verify-reindex-e2e.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py

# 语义缓存聊天链路
cp /mnt/d/WSL/verify-chat-cache.py ./_v.py && .venv/bin/python -u _v.py; rm -f _v.py
```

**写脚本的约定**：
- 必须在 backend 目录下、用 `.venv/bin/python`
- 用 `_v.py` 之类短名，跑完删除
- 必须自己清理测试数据（脚本末尾 `DELETE`）
- 内部用**独立 session** 读刚提交的数据（避免读到本事务快照）

### 7.3 浏览器验证脚本（`/mnt/d/WSL/cdp-*.mjs`）

```bash
cd /mnt/d/WSL
node cdp-auth.mjs        # 认证全链路（34 项）
node cdp-menu.mjs        # 菜单按角色分组（25 项）
node cdp-mgmt.mjs        # 用户/角色 CRUD（29 项）
node cdp-eval.mjs        # 评测页（18 项）
node cdp-docperm.mjs     # 文档权限（24 项）
node cdp-cachehit2.mjs   # 语义缓存命中 Tag（13 项）
node cdp-reindex.mjs     # 增量重建 UI（23 项）
```

**脚本模板要点**：
```javascript
// Edge 路径
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
// 每个脚本用不同 PORT 避免冲突（9341/9351/9361/...）
// 用 --headless=new --user-data-dir=<temp>
// 通过 WebSocket 连 CDP
// Runtime.evaluate 注入 JS

// ⚠️ 构造 JS 字符串用数组 join，不要用模板字符串（转义地狱）
const CLICK = (label) => [
  '(() => {',
  '  const norm = (s) => String(s || "").split(" ").join("");',
  `  const want = norm(${JSON.stringify(label)});`,
  ...
].join('\n')

// ⚠️ 数组比较不能用 ===（引用不等）
check('标签正确', JSON.stringify(got), JSON.stringify(['hr']))

// ⚠️ 等异步完成要轮询，不要固定 sleep
async function askAndWait(cdp, q, maxSec = 120) { /* 轮询「生成中」消失 */ }
```

**`exit code` 约定**：脚本末尾 `if (FAIL > 0) process.exitCode = 1`，
所以 **`exit=0` 等价于「0 FAIL」**。

### 7.4 回归套件（改完必跑）

```
后端:  权限隔离(35) + 语义缓存(16) + 限流(17) + 聊天缓存(19)
前端:  认证(34) + 菜单(25) + 用户角色(29) + 评测(18) + 文档权限(24)
       + 缓存命中(13) + 增量重建(23)
```

---

## 8. 数据模型速查

### 8.1 表清单（12 张）

```
documents            16 行（用户的 15 份参考文档 + 1 测试）
document_chunks      ~300 行（含 1024 维 embedding + content_tsv）
conversations        若干（测试已清理大部分）
messages             含 seq 列（解决 created_at 同事务相同的问题）
answer_citations
users                1（admin）
roles                2（admin{*} / user{public}）
user_roles           多对多
evaluation_runs
evaluation_items
ingestion_tasks      第 12 章新增
```

### 8.2 关键索引

```sql
-- 向量检索
ix_document_chunks_embedding_hnsw   hnsw (embedding vector_cosine_ops)
-- 全文检索
ix_document_chunks_content_tsv      gin  (content_tsv)
-- 权限过滤（数组重叠）
ix_documents_permission_tags        gin  (permission_tags)
-- 任务查询优化
ix_ingestion_tasks_document_created btree (document_id, created_at DESC)
```

**⚠️ HNSW / GIN 索引必须在模型里显式声明**（`__table_args__`），
否则 alembic autogenerate 会认为是多余的并生成 `drop_index`。
`alembic/env.py` 里还有一道 `include_object` 兜底。

### 8.3 关键字段语义

```
documents.permission_tags   空数组 = 公开；非空 = 与用户标签做数组重叠匹配
documents.version           每次 reindex 成功 +1
documents.created_by        FK SET NULL（用户硬删后文档保留）
conversations.user_id       FK SET NULL（审计保留）
ingestion_tasks.progress_total  reindex 时 = 新增 chunk 数（不是全部）
messages.seq                会话内序号，唯一约束 (conversation_id, seq)
messages.extra_metadata     含 cache_hit / trace_id / query_route / verify_result
```

---

## 9. 测试数据与清理

### 9.1 当前状态

```
documents  = 16    （用户参考文档）
users      = 1     （admin）
roles      = 2     （admin / user）
tasks      = 0
Redis db0  = 语义缓存索引 + 少量限流键
```

### 9.2 清理命令

```bash
# 探针文档（各种测试产生的）
docker exec rag-kb-postgres psql -U rag -d rag_kb -c "
DELETE FROM documents
WHERE name LIKE 'celery-seq-%' OR name LIKE 'celery-probe-%'
   OR name LIKE 'reindex-e2e-%' OR name LIKE 'ui-reindex-%'
   OR name LIKE '公开-%' OR name LIKE 'HR专属-%' OR name LIKE 'HR 文档-%'
   OR name LIKE '财务文档-%' OR name = '_up.html';"

# 探针用户/角色
docker exec rag-kb-postgres psql -U rag -d rag_kb -c "
DELETE FROM users WHERE username LIKE 'probe\_%' OR username LIKE 'hr\_%'
   OR username IN ('crud_probe','menu_probe','warn_probe','perm_probe');
DELETE FROM roles WHERE name LIKE 'hr\_%' OR name LIKE 'probe%';"

# Redis
docker exec rag-kb-redis redis-cli -n 0 --scan --pattern "rag:rate_limit:*" | \
  xargs -r docker exec -i rag-kb-redis redis-cli -n 0 DEL
```

**⚠️ psql 的 `~` 正则里 `\$` 不是锚点**，用 `LIKE` 更可靠。

---

## 10. 未完成的待办

| 优先级 | 项目 | 说明 |
|---|---|---|
| **高** | `file_service.download` 不处理 COS 404 | 第 8 章遗留。文件丢失时返回 500 + 裸 COS XML。同文件里 `object_exists`/`delete` 都有处理，只有它漏了 |
| 中 | 第 8 章 ChatPage 重构未落地 | 教程要 ChatPage 用 localStorage 记住上次会话（按 user_id 隔离 storageKey）。**当前 ChatPage 完全没用 localStorage**，所以第 12 章那批改动不适用 |
| 低 | `.jwt_secret` 是教程占位值 | `change-me-please-use-a-strong-random-secret`（43 字节）。生产需换成 `openssl rand -hex 32` |
| 低 | 测试脚本转义坑 | 多个 `.mjs` 里有正则转义问题，已改为 `split/join` 或 `indexOf` |

### 教程进度

用户还在**逐批贴截图**。第 12 章已贴到「前端增量重建 UI」。
**下一批大概率是**：第 13 章（MCP / API Key，因为教程在 `enforce_rate_limit` 注释里提到
「匿名 / API Key 入口的限流留给第 13 章 MCP」），或第 12 章收尾（前端列表页展示任务进度）。

---

## 11. 快速上手 Checklist

新 agent 接手后的建议动作：

```bash
# 1. 确认服务在跑
curl -s http://127.0.0.1:8000/api/health
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/login
pgrep -af "celery -A app.celery_app" || echo "worker 未运行"

# 2. 确认代码质量基线
cd ~/rag-knowledge-base/backend && .venv/bin/ruff check app && .venv/bin/mypy
cd ~/rag-knowledge-base/frontend && npx tsc -b --force && npx oxlint src

# 3. 跑一遍回归确认基线
# （见 7.4 节）

# 4. 看数据库状态
docker exec rag-kb-postgres psql -U rag -d rag_kb -c "
SELECT (SELECT count(*) FROM documents) docs,
       (SELECT count(*) FROM users) users,
       (SELECT count(*) FROM ingestion_tasks) tasks;"
```

**注意**：后台 job（uvicorn / celery / vite）**会被系统清理**。
每次接手先确认三个服务都在，不在就按 3.1 重启。

---

## 12. 反模式清单（**不要做的事**）

| 反模式 | 后果 | 正确做法 |
|---|---|---|
| 改前端文件后不重启 Vite | 浏览器行为不变，白屏，误判为代码 bug | `pkill -f "vite --host"` 后重启（`--force`）|
| Celery 任务里用 `AsyncSessionLocal` | 并发任务全部 `attached to a different loop` | 用 `task_session()` |
| 用 `str.replace` 批量改代码 | 可能把函数体自己替换掉（无限递归） | 改完立即验证符号；优先精确锚点 |
| 声称完成而不实证 | 用户会严厉纠正 | 跑真实验证，报告实测数据 |
| 从备份"恢复"后不核对 | 改动互相覆盖丢失 | 恢复后 `grep -c` 逐个符号核对 |
| 用模板字符串写 CDP 注入的 JS | 多层转义地狱，`\s`/`\n`/`\d` 全踩 | 用数组 `.join('\n')` 拼接；正则改 `indexOf` |
| 数组断言用 `===` | 永远不等（引用比较）| `JSON.stringify` 后比较 |
| 在主事务内读刚提交的数据 | 读到旧快照 | 用独立 session |
| 假设教程代码正确 | 已发现 7 个真实 bug | 适配 + 验证 + 报告 |
| `grep -c` 得出"缺失"结论 | pattern 不对导致误判 | 先确认 pattern 语义 |

---

## 13. 文件位置索引

| 内容 | 路径 |
|---|---|
| 项目根 | `~/rag-knowledge-base/` |
| 环境变量 | `~/rag-knowledge-base/.env`（**gitignored，Cursor 默认隐藏**）|
| 配置覆盖 | `~/rag-knowledge-base/application-local.yml`（**空字符串会覆盖 .env**）|
| Docker | `~/rag-knowledge-base/docker-compose.yml` |
| 部署脚本 | `/mnt/d/WSL/deploy-*.py` |
| 验证脚本 | `/mnt/d/WSL/verify-*.py` |
| 浏览器脚本 | `/mnt/d/WSL/cdp-*.mjs` |
| 备份 | `/tmp/before-*/` |
| 截图 | `D:\WSL\shot-*.png` |
| 本次交接文档 | `~/rag-knowledge-base/HANDOFF.md` |

---

## 14. 配置优先级（**曾导致 bug**）

```
环境变量  >  application-local.yml  >  .env  >  代码默认值
```

- `pydantic-settings` 按 **`alias`** 匹配（不是字段名）
- **YAML 里的空字符串会覆盖 `.env` 的非空值** —— 曾导致 `cos_secret_id` 为空
- 项目曾**有两个 `Settings` 类并存**（后者静默覆盖前者）—— 已删除

**验证配置真实生效**：
```bash
cd ~/rag-knowledge-base/backend
.venv/bin/python -c "
from app.core.config import settings
for f in ('redis_url','semantic_cache_enabled','rate_limit_per_minute','cos_secret_id'):
    v = getattr(settings, f)
    print(f'{f:32s} = {v!r}' if 'secret' not in f else f'{f:32s} = {\"SET\" if v else \"EMPTY\"}')
"
```

---

**文档结束。** 有疑问时优先相信本文档的「实测数据」，其次才是教程截图。
