#!/usr/bin/env bash
# ============================================================================
#  RAG 知识库 — 停止所有服务
#
#  用法：bash ~/rag-knowledge-base/stop.sh           # 停后端/worker/前端，保留 Docker
#        bash ~/rag-knowledge-base/stop.sh --all     # 连 Docker 一起停
# ============================================================================
set -uo pipefail

ROOT="$HOME/rag-knowledge-base"
LOGS="$ROOT/logs"

GREEN='\033[0;32m'; NC='\033[0m'
ok() { echo -e "  ${GREEN}✓${NC} $1"; }

kill_pidfile() {
  local f="$1" name="$2"
  if [ -f "$f" ]; then
    local pid; pid=$(cat "$f")
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null
      ok "$name 已停（PID $pid）"
    fi
    rm -f "$f"
  fi
}

echo "━━━ 停止应用进程 ━━━"
kill_pidfile "$LOGS/frontend.pid" "前端"
kill_pidfile "$LOGS/worker.pid"   "Celery worker"
kill_pidfile "$LOGS/backend.pid"  "后端"

# pid 文件可能不在（比如服务是别的方式启的），兜底按进程名杀
pkill -f "vite --host" 2>/dev/null && ok "清理残留 vite"
pkill -f "celery -A app.celery_app" 2>/dev/null && ok "清理残留 celery"
pkill -f "uvicorn app.main" 2>/dev/null && ok "清理残留 uvicorn"

sleep 2

echo
echo "━━━ 结果 ━━━"
for pair in "8000:后端" "3000:前端"; do
  p="${pair%%:*}"; n="${pair##*:}"
  if ss -tln 2>/dev/null | grep -q ":$p "; then echo "  ! $n :$p 仍在监听"; else ok "$n :$p 已释放"; fi
done

if [ "${1:-}" = "--all" ]; then
  echo
  echo "━━━ 停止 Docker ━━━"
  cd "$ROOT" && docker compose down 2>&1 | sed 's/^/  /'
  ok "Docker 已停"
else
  echo
  echo "  （Docker 容器保留运行；要一起停用 --all）"
fi
