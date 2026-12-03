#!/usr/bin/env bash
# ============================================================================
#  打包部署产物 —— 在 WSL 开发机上跑
#
#  用法：bash ~/rag-knowledge-base/deploy-pack.sh
#  产出：~/rag-knowledge-base/deploy/rag-kb-<时间戳>.tar.gz
#
#  刻意排除：
#    .env           含密钥，绝不打包传输
#    .venv/         服务器上 uv sync 重建（平台/架构可能不同）
#    node_modules/  服务器上 npm ci 重建
#    dist/          服务器上 npm run build 重建（保证与源码一致）
#    __pycache__/   缓存
#    .git/          不需要
# ============================================================================
set -euo pipefail

ROOT="$HOME/rag-knowledge-base"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/deploy"
NAME="rag-kb-$STAMP"

GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'; NC='\033[0m'

echo
echo -e "${CYAN}════════════════════════════════════════════════════════════${NC}"
echo -e "${CYAN}  打包 RAG 知识库部署产物${NC}"
echo -e "${CYAN}════════════════════════════════════════════════════════════${NC}"

# ---------------------------------------------------------------- 前置检查
echo
echo -e "${CYAN}━━━ 前置检查 ━━━${NC}"

if [ ! -f "$ROOT/docker-compose.yml" ]; then
  echo "  ✗ 找不到 docker-compose.yml，项目路径不对？"; exit 1
fi
echo -e "  ${GREEN}✓${NC} docker-compose.yml"

if [ ! -f "$ROOT/backend/alembic.ini" ]; then
  echo "  ✗ 找不到 alembic.ini"; exit 1
fi
echo -e "  ${GREEN}✓${NC} alembic.ini"

if [ ! -f "$ROOT/frontend/package-lock.json" ]; then
  echo -e "  ${YELLOW}!${NC} 前端没有 package-lock.json，服务器上要用 npm install 而非 npm ci"
fi

if [ ! -d "$ROOT/backend/app" ]; then
  echo "  ✗ backend/app 不存在"; exit 1
fi
echo -e "  ${GREEN}✓${NC} backend/app"

# 关键文件存在性
for f in backend/app/celery_app.py backend/app/mcp_server/server.py \
         backend/app/ingestion/tasks.py postgres.Dockerfile; do
  if [ -f "$ROOT/$f" ]; then
    echo -e "  ${GREEN}✓${NC} $f"
  else
    echo -e "  ${YELLOW}!${NC} $f 缺失（对应功能在生产会上线失败）"
  fi
done

# ---------------------------------------------------------------- 部署文件
echo
echo -e "${CYAN}━━━ 就位部署配置文件 ━━━${NC}"
mkdir -p "$ROOT/deploy"
for pair in "DEPLOY.md:DEPLOY.md" \
            "nginx-rag-kb.conf:nginx-rag-kb.conf" \
            "rag-kb-api.service:rag-kb-api.service" \
            "rag-kb-worker.service:rag-kb-worker.service" \
            ".env.production.example:.env.production.example"; do
  src="${pair%%:*}"; dst="${pair##*:}"
  if [ -f "$ROOT/deploy/$dst" ]; then
    echo -e "  ${GREEN}✓${NC} deploy/$dst（已存在）"
  else
    echo -e "  ${YELLOW}!${NC} deploy/$dst 不存在，请先从 D:\\WSL\\ 复制过来"
  fi
done

# ---------------------------------------------------------------- 打包
echo
echo -e "${CYAN}━━━ 打包 ━━━${NC}"

# 用 tar 的 --exclude，不需要中间临时目录
tar -czf "$OUT/$NAME.tar.gz" \
  -C "$(dirname "$ROOT")" \
  --exclude='rag-knowledge-base/.env' \
  --exclude='rag-knowledge-base/.env.*' \
  --exclude='rag-knowledge-base/backend/.venv' \
  --exclude='rag-knowledge-base/frontend/node_modules' \
  --exclude='rag-knowledge-base/frontend/dist' \
  --exclude='rag-knowledge-base/deploy/*.tar.gz' \
  --exclude='rag-knowledge-base/logs' \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='.pytest_cache' \
  --exclude='.ruff_cache' \
  --exclude='.mypy_cache' \
  --exclude='.git' \
  --exclude='*.log' \
  "$(basename "$ROOT")"

SIZE=$(du -h "$OUT/$NAME.tar.gz" | cut -f1)

echo -e "  ${GREEN}✓${NC} $OUT/$NAME.tar.gz  ($SIZE)"

# ---------------------------------------------------------------- 自检
echo
echo -e "${CYAN}━━━ 产物自检 ━━━${NC}"
echo "  顶层目录："
tar -tzf "$OUT/$NAME.tar.gz" | awk -F/ '{print $2}' | sort -u | grep -v '^$' | sed 's/^/    /'

# 只解一次清单到临时文件。
# 不能在循环里写 `tar -tzf ... | grep -q`：grep 匹配到就退出，tar 收到
# SIGPIPE 非零退出，配合 pipefail 会让整个管道返回非零 —— if 会误判成
# 「不在包内」。而且每轮都解压一次 600K 的包也很浪费。
MANIFEST=$(mktemp)
tar -tzf "$OUT/$NAME.tar.gz" > "$MANIFEST" 2>/dev/null || true

echo
echo "  关键文件是否在内："
for f in backend/app/main.py backend/app/celery_app.py backend/app/mcp_server/server.py \
         backend/app/ingestion/tasks.py backend/alembic/versions \
         frontend/package.json frontend/src/pages/ChatPage.tsx \
         docker-compose.yml postgres.Dockerfile deploy/DEPLOY.md; do
  if grep -q "/$f" "$MANIFEST"; then
    echo -e "    ${GREEN}✓${NC} $f"
  else
    echo -e "    ${YELLOW}!${NC} $f 不在包内"
  fi
done

echo
echo "  确认敏感文件已被排除："
for f in .env .venv node_modules; do
  if grep -qE "/$f(/|$)" "$MANIFEST"; then
    echo -e "    ✗ 严重：$f 被打进包了！删掉重打"
  else
    echo -e "    ${GREEN}✓${NC} $f 已排除"
  fi
done

rm -f "$MANIFEST"

# ---------------------------------------------------------------- 下一步
echo
echo -e "${CYAN}════════════════════════════════════════════════════════════${NC}"
echo -e "  下一步"
echo -e "${CYAN}════════════════════════════════════════════════════════════${NC}"
cat <<EOF

  1) 上传到服务器
     scp $OUT/$NAME.tar.gz root@<服务器IP>:/tmp/

  2) 服务器上解压
     mkdir -p /www/wwwroot/rag-kb
     tar -xzf /tmp/$NAME.tar.gz -C /www/wwwroot/rag-kb --strip-components=1
     cd /www/wwwroot/rag-kb

  3) 按 deploy/DEPLOY.md 走后续步骤

EOF
