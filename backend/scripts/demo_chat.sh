#!/usr/bin/env bash
# Smoke call against a running server (requires LLM_API_KEY).
set -euo pipefail
BASE="${BASE_URL:-http://127.0.0.1:8000}"

echo "== health =="
curl -s "$BASE/health" | python3 -m json.tool

echo
echo "== chat: 首页白屏 =="
curl -s -X POST "$BASE/chat" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "首页白屏了，报错 TypeError: props.data is undefined，帮我看看",
    "session_id": "demo-month1"
  }' | python3 -m json.tool

echo
echo "== follow-up: CDN =="
curl -s -X POST "$BASE/chat" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "再帮我查一下 CDN 状态",
    "session_id": "demo-month1"
  }' | python3 -m json.tool

echo
echo "== webhook alert =="
curl -s -X POST "$BASE/webhook/alert" \
  -H "Content-Type: application/json" \
  -d '{
    "project": "frontend-portal",
    "message": "TypeError: props.data is undefined",
    "culprit": "src/views/Home.vue",
    "level": "error",
    "tags": {"page": "首页", "release": "v2.4.1"}
  }' | python3 -m json.tool
