# RAG 知识库 —— 生产部署手册

> 面向云服务器（Ubuntu 22.04/24.04）。用宝塔面板管理 Nginx。
> 与开发机（WSL）的关系：**这台 WSL 是开发环境，不要在上面装宝塔。**
> 部署动作全部在云服务器上执行。

---

## 0. 整体架构（教程的架构表）

| 组件 | 说明 | 运行方式 | 端口 |
|---|---|---|---|
| PostgreSQL（pgvector + zhparser） | 向量存储 + 全文检索 + 业务数据 | Docker Compose | 54320→5432 |
| Redis（redis-stack-server） | 语义缓存、限流、Celery broker/backend | Docker Compose | 6379 |
| 后端 API（uvicorn） | FastAPI 应用 | **systemd** | **127.0.0.1:8100** |
| Celery Worker | 文档入库异步任务 | **systemd** | — |
| 前端（静态文件） | React SPA，`dist/` | **Nginx 直接托管** | — |
| Nginx | 反向代理 + 静态文件服务 | 宝塔面板管理 | 80 / 443 |

**请求链路**：
```
浏览器 → Nginx(80) → /api/*  转发到 127.0.0.1:8100  (uvicorn)
                   → 其余路径返回前端静态文件
```

**注意 8100 不是 8000** —— 开发机用 8000，生产用 8100，避开开发端口便于同机对照排查。

### 为什么后端只监听 127.0.0.1

后端**不直接对外**，所有流量必经 Nginx。好处：
- 后端进程不需要 root（>1024 端口）
- 无法绕过 Nginx 的限流 / 日志 / HTTPS
- 防火墙只需开 80/443/22

---

## 1. 服务器要求

| 项 | 最低 | 推荐 | 说明 |
|---|---|---|---|
| CPU | 2 核 | 4 核 | embedding / rerank 走 API，本地不吃算力 |
| 内存 | **4 GB** | 8 GB | docling 解析 PDF 峰值吃 1-2GB；2GB 会 OOM |
| 磁盘 | 40 GB | 80 GB | Docker 镜像 + 模型缓存约 8-10 GB |
| 系统 | Ubuntu 22.04 | Ubuntu 24.04 | 本手册按 Ubuntu 写 |

**首次启动会下载 docling 模型约 2-3 GB**（走 hf-mirror）。内存小于 4GB 建议先加 swap：

```bash
fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

**安全组要放行**：22（SSH）、80（HTTP）、443（HTTPS）、**8888（宝塔面板）**
> 8888 建议只放行你自己的 IP，不要 `0.0.0.0/0`。

---

## 2. 部署步骤总览

```
① 装宝塔面板
② 宝塔里装 Docker（或用命令行装）
③ 上传代码包并解压
④ 配 .env
⑤ 起 Postgres + Redis 容器
⑥ 跑数据库迁移
⑦ 装 Python 依赖
⑧ 构建前端 dist
⑨ 配 systemd 两个服务
⑩ 宝塔建站点 + Nginx 反代
⑪ 上传知识库文档
⑫ 验收
```

---

## 3. ① 安装宝塔面板

**在云服务器上**（不是你的 WSL）执行：

```bash
url=https://download.bt.cn/install/installStable.sh
if [ -f /usr/bin/curl ]; then curl -sSO $url; else wget -O installStable.sh $url; fi
bash installStable.sh ed250616lt
```

装完会打印面板地址、用户名、密码 —— **立刻保存**。

### 装完必须做的 3 件事

**（a）确认面板端口和放行**

```bash
bt default            # 查看面板地址和账号
```
安全组里放行 8888（或你改的端口），**限制来源 IP**。

**（b）关掉宝塔的「防火墙」默认拒绝，或补放行**

宝塔安装脚本会执行：

```bash
ufw allow 20,21,22,80,443,888,8888/tcp 和 39000:40000/tcp
ufw default deny     # ← 默认拒绝一切
```

**Docker 发布的端口（54320/6379）走 Docker 自己的 iptables 链，不受 ufw 影响**，
所以容器仍可从宿主机访问。但如果你之后加了别的对外服务，记得 `ufw allow`。

**（c）关掉 `check_certificate = off`（可选但建议）**

安装脚本往 `/etc/wgetrc` 追加了这行，会全局关闭 wget 的 TLS 校验：

```bash
sed -i '/check_certificate = off/d' /etc/wgetrc
```

### 宝塔里要装的软件

进面板 → 软件商店 → 只装这两个：

- **Nginx**（1.24 或更高）
- **Docker 管理器**（可选，方便看容器状态）

**不要装**：MySQL、PHP、phpMyAdmin、Apache —— 你的数据库在 Docker 里，装了只会占资源、抢 3306。

---

## 4. ②③ 上传代码包

在你的 **WSL 开发机**上打包（脚本已备好）：

```bash
bash ~/rag-knowledge-base/deploy-pack.sh
```

生成 `~/rag-knowledge-base/deploy/rag-kb-<时间戳>.tar.gz`，然后：

```bash
# 方式 A：scp
scp ~/rag-knowledge-base/deploy/rag-kb-*.tar.gz root@<服务器IP>:/tmp/

# 方式 B：宝塔文件管理器上传到 /tmp/
```

服务器上解压：

```bash
mkdir -p /www/wwwroot/rag-kb
tar -xzf /tmp/rag-kb-*.tar.gz -C /www/wwwroot/rag-kb
cd /www/wwwroot/rag-kb
ls -1        # 应看到 backend/ frontend/ docker-compose.yml deploy/ 等
```

> 代码包**不含 `.env`**（含密钥，不能打包传输）。
> `deploy/.env.production.example` 是模板，下一步手动填。

---

## 5. ④ 配置 .env

```bash
cd /www/wwwroot/rag-kb
cp deploy/.env.production.example .env
chmod 600 .env
vi .env
```

**必须改的 5 项**（模板里都标了 ⚠️）：

| 项 | 改成什么 |
|---|---|
| `POSTGRES_PASSWORD` | 强密码（同时改 `DATABASE_URL` 里的）|
| `JWT_SECRET` | `openssl rand -hex 32` 的输出 |
| `DEFAULT_ADMIN_PASSWORD` | 强密码（首次启动会创建这个管理员）|
| `CORS_ORIGINS` | `https://your-domain.com` |
| `COS_SECRET_ID` / `COS_SECRET_KEY` / `COS_BUCKET` | 你的腾讯云 COS 凭据 |

以及 `EMBEDDING_API_KEY` / `CHAT_API_KEY` / `RERANK_API_KEY`（DashScope）。

**生成随机密钥**：

```bash
echo "JWT_SECRET=$(openssl rand -hex 32)"
```

---

## 6. ⑤ 起基础设施容器

```bash
cd /www/wwwroot/rag-kb
docker compose up -d
docker compose ps              # 两个都应是 healthy
```

等待健康检查通过（约 20-30 秒）：

```bash
docker inspect --format='{{.State.Health.Status}}' rag-kb-postgres rag-kb-redis
```

> ⚠️ Postgres 镜像是**自定义构建**的（`postgres.Dockerfile`），因为要装
> **pgvector + zhparser** 两个扩展。`docker compose up` 会自动 build，
> 首次约 3-5 分钟。zhparser 的中文分词是混合检索的关键，不能省。

---

## 7. ⑥ 装 Python 依赖 + 跑迁移

```bash
cd /www/wwwroot/rag-kb/backend

# 装 uv（如果服务器上没有）
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"

# 建虚拟环境并装依赖（读 pyproject.toml + uv.lock，版本完全一致）
uv sync --frozen --no-dev

# 跑数据库迁移（11 个迁移文件，到 2a10b8a36d85）
export HF_ENDPOINT=https://hf-mirror.com
.venv/bin/python -m alembic upgrade head

# 确认迁移到位
.venv/bin/python -m alembic current
# 期望输出：2a10b8a36d85 (head)
```

---

## 8. ⑧ 构建前端

```bash
cd /www/wwwroot/rag-kb/frontend
npm ci                 # 按 package-lock.json 精确安装
npm run build          # 产出 dist/
ls -1 dist             # index.html assets/ favicon.svg icons.svg
```

> 前端**不需要改任何代码**：`client.ts` 里 `baseUrl: ''`（相对路径），
> `chatStream.ts` 里 `fetchEventSource('/api/...')`，都天然适配 Nginx 同源反代。

**如果服务器内存 < 2GB**，Vite 构建可能 OOM：

```bash
NODE_OPTIONS="--max-old-space-size=1536" npm run build
```

---

## 9. ⑨ 配 systemd 服务

```bash
cd /www/wwwroot/rag-kb

# 建日志目录 + 确认 www 用户存在（宝塔装的 Nginx 会创建 www 用户）
mkdir -p /www/wwwlogs
id www || useradd -r -s /sbin/nologin www

# 整个项目目录交给 www 用户（systemd 里 User=www）
chown -R www:www /www/wwwroot/rag-kb

# 装两个 service
cp deploy/rag-kb-api.service    /etc/systemd/system/
cp deploy/rag-kb-worker.service /etc/systemd/system/
systemctl daemon-reload

systemctl enable --now rag-kb-api rag-kb-worker

# 看状态
systemctl status rag-kb-api    --no-pager
systemctl status rag-kb-worker --no-pager
```

**验收**：

```bash
curl -s http://127.0.0.1:8100/api/health      # {"status":"ok",...}
curl -s http://127.0.0.1:8100/api/health/db
curl -s http://127.0.0.1:8100/api/health/cos
```

出问题看日志：

```bash
journalctl -u rag-kb-api    -n 80 --no-pager
tail -80 /www/wwwlogs/rag-kb-api.error.log
tail -80 /www/wwwlogs/rag-kb-worker.log
```

**首次启动会下载 docling 模型（2-3GB）**，`/api/health` 能通不代表能解析文档。
真正验证要等第一次上传文档，或看日志有没有模型下载进度。

---

## 10. ⑩ 宝塔建站点 + Nginx 配置

1. 宝塔 → **网站** → 添加站点
   - 域名：`your-domain.com`
   - 根目录：`/www/wwwroot/rag-kb/frontend/dist`
   - PHP 版本：**纯静态**
   - 数据库：不创建

2. 站点 → **设置** → **配置文件**
   - 把整个 `server { }` 块替换成 `deploy/nginx-rag-kb.conf` 的内容
   - 改 3 处：`server_name`、`root`、（可选）SSL 路径

3. **重载 Nginx**
   ```bash
   nginx -t && nginx -s reload
   # 或宝塔界面点「重载配置」
   ```

4. 站点 → **SSL** → Let's Encrypt → 申请
   - 申请完改 `.env` 的 `CORS_ORIGINS` 为 `https://your-domain.com`
   - 打开「强制 HTTPS」
   - `systemctl restart rag-kb-api`（让新 CORS 生效）

### ⚠️ Nginx 配置里最容易漏的两条

```nginx
# ① SSE 必须关缓冲，否则流式问答变成「等 30 秒一次性吐出来」
proxy_buffering off;

# ② SPA 必须回退 index.html，否则 /documents/xxx 按 F5 直接 404
location / { try_files $uri $uri/ /index.html; }
```

---

## 11. ⑪ 上传知识库文档

```bash
# 登录拿 token
TOKEN=$(curl -s -X POST https://your-domain.com/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<你设的密码>"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 批量上传
for f in /path/to/docs/*.md; do
  curl -s -X POST https://your-domain.com/api/documents \
    -H "Authorization: Bearer $TOKEN" \
    -F "file=@$f" -o /dev/null -w "$(basename $f) -> %{http_code}\n"
done
```

**观察入库进度**（Celery worker 异步处理）：

```bash
tail -f /www/wwwlogs/rag-kb-worker.log
# 或查 API
curl -s -H "Authorization: Bearer $TOKEN" \
  "https://your-domain.com/api/documents?page=1&page_size=20" \
  | python3 -m json.tool | grep -E '"name"|"status"|"version"'
```

状态流转：`uploading → parsing → indexing → ready`

---

## 12. ⑫ 验收清单

```
□ 浏览器打开 https://your-domain.com -> 出现登录页
□ admin 登录成功
□ 上传一份 Markdown -> 状态变成 ready（不是卡在 queued）
□ 提问 -> 有流式打字机效果（不是一次性出现）
□ 答案带引用角标，点开能看到原文片段
□ 刷新 /documents/<id> 深层链接 -> 不 404（SPA 回退生效）
□ 用普通用户登录 -> 只看到有权限的文档
□ 连续快速提问 -> 触发限流提示「请求过于频繁」
□ 再问一次同样的问题 -> 出现「缓存命中」标签且秒回
□ 上传新版本 -> 版本号 v1 变 v2
```

---

## 13. 日常运维

```bash
# 服务状态
systemctl status rag-kb-api rag-kb-worker --no-pager
docker compose -f /www/wwwroot/rag-kb/docker-compose.yml ps

# 重启
systemctl restart rag-kb-api rag-kb-worker

# 更新代码后
cd /www/wwwroot/rag-kb
tar -xzf /tmp/rag-kb-new.tar.gz
cd backend && uv sync --frozen --no-dev && .venv/bin/python -m alembic upgrade head
cd ../frontend && npm ci && npm run build
chown -R www:www /www/wwwroot/rag-kb
systemctl restart rag-kb-api rag-kb-worker
nginx -s reload

# 数据备份（务必加 crontab）
docker exec rag-kb-postgres pg_dump -U rag rag_kb | gzip > /www/backup/rag_kb_$(date +%F).sql.gz
docker exec rag-kb-redis redis-cli BGSAVE
```

**建议加到 crontab**：

```bash
# 每天 3 点备份数据库，保留 7 天
0 3 * * * docker exec rag-kb-postgres pg_dump -U rag rag_kb | gzip > /www/backup/rag_kb_$(date +\%F).sql.gz && find /www/backup -name 'rag_kb_*.sql.gz' -mtime +7 -delete
```

---

## 14. 故障排查对照表

| 症状 | 原因 | 修法 |
|---|---|---|
| 打开域名是宝塔默认页 | 站点根目录没指到 dist | 改站点根目录为 `.../frontend/dist` |
| 打开是 Nginx 404 | dist 没构建，或路径错 | `ls /www/wwwroot/rag-kb/frontend/dist` |
| 登录报网络错误 | Nginx 没转发 /api 到 8100 | `curl http://127.0.0.1:8100/api/health` 先确认后端起没起 |
| `/documents/xxx` 按 F5 变 404 | 缺 SPA 回退 | 加 `try_files $uri $uri/ /index.html;` |
| 问答没有流式效果 | Nginx 缓冲了 SSE | 加 `proxy_buffering off;` |
| **上传文档一直卡 uploading** | **Celery worker 没跑** | `systemctl status rag-kb-worker` |
| worker 日志报 `different loop` | 用了 prefork 池 | 必须是 `--pool=threads` |
| worker 报 `文档不存在` | 竞态（先 delay 后 commit） | 已修；确认代码是最新 |
| 首次解析文档卡很久 | 在下载 docling 模型 | 确认 `HF_ENDPOINT=https://hf-mirror.com` |
| 问答 500 / 超时 | DashScope key 或额度 | 查 `rag-kb-api.error.log` |
| 限流误伤自己 | 阈值太低 | 调 `.env` 的 `RATE_LIMIT_PER_MINUTE` |
| 语义缓存串答案 | 阈值太松 | 调到 `SEMANTIC_CACHE_MIN_SIMILARITY=0.95` |
| 重启后面板/服务没了 | 没 enable | `systemctl enable rag-kb-api rag-kb-worker` |

---

## 15. 与开发环境的差异速查

| 项 | 开发（WSL） | 生产（云服务器） |
|---|---|---|
| 后端端口 | 8000 | **8100** |
| 前端 | Vite dev server :3000 | Nginx 托管 dist/ |
| 后端进程 | nohup/setsid 手动起 | **systemd** |
| 静态服务 | Vite | Nginx |
| HTTPS | 无 | Let's Encrypt |
| 数据库密码 | `rag` | 强密码 |
| JWT_SECRET | 教程占位值 | `openssl rand -hex 32` |
| CORS | `http://localhost:3000` | `https://your-domain.com` |
| 语义缓存阈值 | 0.92 | 建议 0.95 |
| 限流 | 60/分钟 | 30/分钟（按用户量调） |
| LangSmith | 开启 | 建议关（省额度）|

---

## 16. 本文档配套文件

```
deploy/
├── DEPLOY.md                    本手册
├── nginx-rag-kb.conf            Nginx 站点配置（替换宝塔的 server 块）
├── rag-kb-api.service           systemd 单元（uvicorn :8100）
├── rag-kb-worker.service        systemd 单元（Celery worker）
└── .env.production.example      生产 .env 模板（标了 5 处必改）

打包脚本（在 WSL 里跑）：
~/rag-knowledge-base/deploy-pack.sh
```
