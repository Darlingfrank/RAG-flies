#!/usr/bin/env bash
# ============================================================================
#  RAG 知识库 — 一键启动所有服务
#
#  用法：
#    bash ~/rag-knowledge-base/start.sh          # 启动全部
#    bash ~/rag-knowledge-base/start.sh backend  # 只启后端
#    bash ~/rag-knowledge-base/start.sh worker   # 只启 Celery worker
#    bash ~/rag-knowledge-base/start.sh infra    # 只启 Postgres + Redis
#
#  日志：~/rag-knowledge-base/logs/*.log
# ============================================================================
set -uo pipefail

ROOT="$HOME/rag-knowledge-base"
LOGS="$ROOT/logs"
mkdir -p "$LOGS"

# docling / HuggingFace 走国内镜像，否则模型下载极慢
export HF_ENDPOINT=https://hf-mirror.com

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "  ${GREEN}✓${NC} $1"; }
bad()  { echo -e "  ${RED}✗${NC} $1"; }
warn() { echo -e "  ${YELLOW}!${NC} $1"; }
info() { echo "  · $1"; }

port_up() { ss -tln 2>/dev/null | grep -q ":$1 "; }
proc_up() { pgrep -f "$1" > /dev/null 2>&1; }

# ---------------------------------------------------------------- 基础设施
start_infra() {
  echo "━━━ 基础设施（Postgres + Redis）━━━"
  cd "$ROOT" || return 1
  docker compose up -d 2>&1 | grep -Ev "^$" | sed 's/^/  /'

  local i
  for i in $(seq 1 30); do
    if port_up 6379 && port_up 54320; then break; fi
    sleep 1
  done

  port_up 6379  && ok "Redis     :6379"  || bad "Redis 未就绪"
  port_up 54320 && ok "Postgres  :54320" || bad "Postgres 未就绪"
}

# ---------------------------------------------------------------- 后端
start_backend() {
  echo "━━━ 后端 uvicorn（含 MCP Server 挂载在 /mcp）━━━"
  if port_up 8000; then
    warn "已在运行（:8000），跳过"
    return 0
  fi
  cd "$ROOT/backend" || return 1
  # setsid 让进程脱离当前会话：只用 nohup 的话，bash 退出时仍会被 SIGHUP 杀掉
  setsid .venv/bin/python -m uvicorn app.main:app \
      --host 0.0.0.0 --port 8000 \
      < /dev/null > "$LOGS/backend.log" 2>&1 &
  echo $! > "$LOGS/backend.pid"

  local i
  for i in $(seq 1 60); do
    if curl -s -o /dev/null --max-time 3 http://127.0.0.1:8000/api/health; then
      ok "后端 :8000（PID $(cat "$LOGS/backend.pid")）"
      return 0
    fi
    sleep 1
  done
  bad "后端启动失败，看日志：tail -50 $LOGS/backend.log"
  return 1
}

# ---------------------------------------------------------------- Celery worker
start_worker() {
  echo "━━━ Celery worker（异步入库 + 增量重建）━━━"
  if proc_up "celery -A app.celery_app"; then
    warn "已在运行，跳过"
    return 0
  fi
  cd "$ROOT/backend" || return 1
  setsid .venv/bin/celery -A app.celery_app worker \
      -l info --pool=threads --concurrency=4 \
      < /dev/null > "$LOGS/worker.log" 2>&1 &
  echo $! > "$LOGS/worker.pid"

  local i
  for i in $(seq 1 40); do
    if grep -q "ready\." "$LOGS/worker.log" 2>/dev/null; then
      ok "worker（PID $(cat "$LOGS/worker.pid")）"
      return 0
    fi
    sleep 1
  done
  bad "worker 启动失败，看日志：tail -50 $LOGS/worker.log"
  return 1
}

# ---------------------------------------------------------------- 前端
start_frontend() {
  echo "━━━ 前端 Vite（:3000）━━━"
  if port_up 3000; then
    warn "已在运行（:3000），跳过"
    return 0
  fi
  cd "$ROOT/frontend" || return 1
  setsid npm run dev -- --host 0.0.0.0 --force \
      < /dev/null > "$LOGS/frontend.log" 2>&1 &
  echo $! > "$LOGS/frontend.pid"

  local i
  for i in $(seq 1 60); do
    if port_up 3000; then
      ok "前端 :3000（PID $(cat "$LOGS/frontend.pid")）"
      return 0
    fi
    sleep 1
  done
  bad "前端启动失败，看日志：tail -50 $LOGS/frontend.log"
  return 1
}

# ---------------------------------------------------------------- 主流程
TARGET="${1:-all}"
echo
echo "════════════════════════════════════════════════════════════"
echo "  RAG 知识库启动  ($(date '+%H:%M:%S'))"
echo "════════════════════════════════════════════════════════════"

case "$TARGET" in
  infra)    start_infra ;;
  backend)  start_backend ;;
  worker)   start_worker ;;
  frontend) start_frontend ;;
  all)
    start_infra
    echo
    start_backend
    echo
    start_worker
    echo
    start_frontend
    ;;
  *) echo "未知参数: $TARGET（可选 infra/backend/worker/frontend/all）"; exit 1 ;;
esac

echo
echo "════════════════════════════════════════════════════════════"
if [ "$TARGET" = "all" ]; then
  echo "  验证：bash $ROOT/status.sh"
  echo "  日志：$LOGS/"
  echo "  停止：bash $ROOT/stop.sh"
fi
echo "════════════════════════════════════════════════════════════"
