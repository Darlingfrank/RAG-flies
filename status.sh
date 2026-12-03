#!/usr/bin/env bash
# ============================================================================
#  RAG 知识库 — 全链路状态自检
#
#  用法：bash ~/rag-knowledge-base/status.sh
#        bash ~/rag-knowledge-base/status.sh --mcp   # 只查 MCP
#
#  退出码：0 = 全部正常，1 = 有异常
# ============================================================================
set -uo pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
FAILED=0

hdr() { echo; echo -e "${CYAN}━━━ $1 ━━━${NC}"; }
ok()   { echo -e "  ${GREEN}✓${NC} $1"; }
bad()  { echo -e "  ${RED}✗${NC} $1"; FAILED=1; }
warn() { echo -e "  ${YELLOW}!${NC} $1"; }

port_up() { ss -tln 2>/dev/null | grep -q ":$1 "; }
proc_up() { pgrep -f "$1" > /dev/null 2>&1; }

ONLY_MCP=0
[ "${1:-}" = "--mcp" ] && ONLY_MCP=1

if [ "$ONLY_MCP" = "0" ]; then

hdr "Docker 容器"
for c in rag-kb-postgres rag-kb-redis; do
  st=$(docker inspect --format='{{.State.Health.Status}}' "$c" 2>/dev/null || echo "missing")
  case "$st" in
    healthy) ok "$c  healthy" ;;
    missing) bad "$c  不存在（跑 start.sh infra）" ;;
    *)       bad "$c  $st" ;;
  esac
done

hdr "端口监听"
for pair in "54320:Postgres" "6379:Redis" "8000:后端" "3000:前端"; do
  p="${pair%%:*}"; n="${pair##*:}"
  if port_up "$p"; then ok "$n :$p"; else bad "$n :$p 未监听"; fi
done

hdr "进程"
if proc_up "uvicorn app.main"; then
  pid=$(pgrep -f "uvicorn app.main" | head -1)
  ok "uvicorn（PID $pid）"
else
  bad "uvicorn 未运行 → 这是 MCP 连不上的头号原因"
fi
if proc_up "celery -A app.celery_app"; then
  ok "celery worker"
else
  warn "celery worker 未运行（上传文档会一直停在 queued）"
fi

hdr "HTTP 健康检查"
for ep in "api/health:基础" "api/health/db:数据库" "api/health/cos:对象存储"; do
  path="${ep%%:*}"; name="${ep##*:}"
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "http://127.0.0.1:8000/$path" 2>/dev/null)
  if [ "$code" = "200" ]; then ok "$name ($path)"; else bad "$name ($path) → HTTP $code"; fi
done

fi  # ONLY_MCP

# ---------------------------------------------------------------- MCP
hdr "MCP Server（Cursor 用的就是这个）"

if ! port_up 8000; then
  bad "后端没跑（:8000），MCP 一定连不上"
  echo
  echo -e "  ${YELLOW}修复：${NC} bash ~/rag-knowledge-base/start.sh backend"
  echo
  echo "════════════════════════════════════════════════════════════"
  echo -e "  ${RED}自检未通过${NC}"
  echo "════════════════════════════════════════════════════════════"
  exit 1
fi

BODY_FILE=$(mktemp)
printf '%s' '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' > "$BODY_FILE"

# 工具列表不需要鉴权失败也能看到（鉴权在 tools/call）
resp=$(curl -s --max-time 20 -X POST "http://127.0.0.1:8000/mcp/" \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  --data-binary "@$BODY_FILE" 2>/dev/null)
rm -f "$BODY_FILE"

if echo "$resp" | grep -q '"tools"'; then
  n=$(echo "$resp" | python3 -c "
import json,sys
try: print(len(json.load(sys.stdin)['result']['tools']))
except Exception: print(0)
" 2>/dev/null)
  ok "MCP 端点 /mcp/ 可访问，返回 $n 个工具"

  echo "$resp" | python3 -c "
import json,sys
try:
    tools = json.load(sys.stdin)['result']['tools']
    for t in tools:
        print(f'      · {t[\"name\"]}')
except Exception: pass
" 2>/dev/null
else
  bad "MCP 端点异常，原始返回："
  echo "      ${resp:0:200}"
fi

# 不带斜杠的对照
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST \
  "http://127.0.0.1:8000/mcp" -H 'Content-Type: application/json' 2>/dev/null)
if [ "$code" = "307" ]; then
  ok "带斜杠 /mcp/ 必需（/mcp 返回 307）— 配置里已用带斜杠版本"
fi

# token 检查
if [ -f "$HOME/.cursor/mcp.json" ]; then
  TOKEN_OK=$(python3 -c "
import json
try:
    c = json.load(open('$HOME/.cursor/mcp.json'))
    a = c['mcpServers']['rag-kb']['headers']['Authorization']
    print('yes' if a.startswith('Bearer ') and len(a) > 50 else 'no')
except Exception: print('missing')
" 2>/dev/null)
  case "$TOKEN_OK" in
    yes) ok "Cursor 配置（WSL 侧）token 格式正确" ;;
    *)   warn "Cursor 配置 token 缺失或格式错误" ;;
  esac
else
  warn "WSL 侧 ~/.cursor/mcp.json 不存在（Windows 侧配置才是 Cursor 实际读的）"
fi

# token 实际可用性
TOKEN=$(curl -s --max-time 15 -X POST http://127.0.0.1:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"admin"}' 2>/dev/null \
  | python3 -c "import json,sys; print(json.load(sys.stdin).get('access_token',''))" 2>/dev/null)

if [ -n "$TOKEN" ]; then
  ok "admin 登录正常，可签发新 token（长度 ${#TOKEN}）"
  exp=$(python3 -c "
import base64, json, datetime
t = '$TOKEN'.split('.')[1]
t += '=' * (-len(t) % 4)
p = json.loads(base64.urlsafe_b64decode(t))
left = int(p['exp'] - datetime.datetime.now().timestamp())
print(f'{left//3600}h{(left%3600)//60}m')
" 2>/dev/null)
  ok "当前 token 有效期还剩 $exp"
else
  bad "admin 登录失败（检查 .env 的 DEFAULT_ADMIN_USERNAME/PASSWORD）"
fi

echo
echo "════════════════════════════════════════════════════════════"
if [ "$FAILED" = "0" ]; then
  echo -e "  ${GREEN}全部正常${NC} — Cursor 里 MCP 应该能连上"
else
  echo -e "  ${RED}有异常${NC} — 看上面标 ✗ 的项"
fi
echo "════════════════════════════════════════════════════════════"
if [ "$FAILED" != "0" ]; then exit 1; else exit 0; fi
