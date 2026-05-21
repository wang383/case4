#!/bin/bash
# SpecCoding 一键启动 — 后端后台 + 前端前台
# 用法：./start.sh
# 停止：./stop.sh   或者   Ctrl+C 后 lsof -ti:8000 | xargs kill -9

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_DIR="$SCRIPT_DIR/speccoding-agent"
UI_DIR="$SCRIPT_DIR/speccoding-ui"

# ---- 健康检查 ----
[ -f "$AGENT_DIR/.env" ] || { echo "❌ 缺少 $AGENT_DIR/.env (Bedrock API key)"; exit 1; }
[ -d "$AGENT_DIR/.venv" ] || { echo "❌ 缺少 $AGENT_DIR/.venv (运行: cd speccoding-agent && python -m venv .venv && .venv/bin/pip install -r requirements.txt)"; exit 1; }
[ -d "$UI_DIR/node_modules" ] || { echo "❌ 缺少 $UI_DIR/node_modules (运行: cd speccoding-ui && npm install)"; exit 1; }

# ---- 端口占用检查 ----
if lsof -ti:8000 >/dev/null 2>&1; then
  echo "⚠️  端口 8000 已被占用 — 先 kill 旧进程..."
  lsof -ti:8000 | xargs kill -9 || true
  sleep 1
fi
if lsof -ti:5173 >/dev/null 2>&1; then
  echo "⚠️  端口 5173 已被占用 — 先 kill 旧进程..."
  lsof -ti:5173 | xargs kill -9 || true
  sleep 1
fi

# ---- 启动后端 ----
echo "🚀 启动后端 (FastAPI :8000)..."
cd "$AGENT_DIR"
mkdir -p .logs
nohup .venv/bin/python -m uvicorn api.main:app --port 8000 \
  > .logs/uvicorn.log 2>&1 &
BACKEND_PID=$!
echo "$BACKEND_PID" > .logs/backend.pid
echo "   PID: $BACKEND_PID  日志: $AGENT_DIR/.logs/uvicorn.log"

# ---- 等后端就绪 ----
echo -n "   等待后端就绪..."
for i in {1..30}; do
  if curl -fsS http://localhost:8000/api/health >/dev/null 2>&1; then
    echo " ✓"
    curl -s http://localhost:8000/api/health | python3 -m json.tool 2>/dev/null | sed 's/^/   /'
    break
  fi
  echo -n "."
  sleep 1
  if [ $i -eq 30 ]; then
    echo " ✗ 超时"
    echo "   查看日志: tail $AGENT_DIR/.logs/uvicorn.log"
    exit 1
  fi
done

# ---- 启动前端（前台） ----
echo
echo "🚀 启动前端 (Vite :5173)..."
echo "   浏览器打开: http://localhost:5173/"
echo "   按 Ctrl+C 停止前端（后端会继续在后台运行，用 ./stop.sh 停止后端）"
echo
cd "$UI_DIR"
npm run dev
