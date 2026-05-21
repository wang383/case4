#!/bin/bash
# 停止后端 + 前端
echo "停止 8000 (后端)..."
lsof -ti:8000 | xargs kill -9 2>/dev/null && echo "  ✓ killed" || echo "  (没在跑)"
echo "停止 5173 (前端)..."
lsof -ti:5173 | xargs kill -9 2>/dev/null && echo "  ✓ killed" || echo "  (没在跑)"
