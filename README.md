# Frontend Ops-Agent

基于 LLM + LangGraph 的前端故障自动化诊断助手。打通「沟通 → 需求 → 代码 → 排障」全链路（规划见 `项目需求.md`）。

当前进度：**Month 2 门面与可观测性**（`MONTH_2_TASKS.md`）— 监控大盘、SSE 链路可视化、LangSmith 追踪、评测脚本。

## 架构

```
监控面板 (Next.js)
  左会话 | 中对话 | 右 Trace Timeline | /dashboard
        │  SSE /chat/stream
        ▼
   FastAPI + LangGraph ReAct
        ├── query_sentry / wiki_rag / net_check
        ├── SQLite Checkpointer + Session Store
        ├── 本地 Metrics
        └── LangSmith Tracing（LANGSMITH_*）
```

## 快速开始

### 后端

```bash
cd backend
source .venv/bin/activate   # 或 python3 -m venv .venv
UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple uv pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- 默认 `DEMO_MODE=true`，无 LLM Key 可验收。
- 真实 ReAct：`DEMO_MODE=false` + `LLM_API_KEY`。
- LangSmith：在 `backend/.env` 填 `LANGSMITH_TRACING / ENDPOINT / API_KEY / PROJECT`（暂不用 Langfuse）。

### 前端监控台

```bash
cd frontend
cp .env.local.example .env.local
npm install
npm run dev
```

打开 http://127.0.0.1:3000 （诊断台）与 http://127.0.0.1:3000/dashboard。

### LangSmith Studio（本地调试图）

Tracing 只负责上报；Studio 需要单独起 Agent Server：

```bash
cd backend
source .venv/bin/activate
langgraph dev
```

终端会打印 Studio 链接（APAC 一般为 `https://apac.smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`）。  
用 **Graph 模式**（本图状态不是 MessagesState，Chat 模式不适用）。新建 run，输入示例：

```json
{
  "incident": "首页白屏了，报错 TypeError: props.data is undefined",
  "session_id": "studio-1",
  "source": "web"
}
```

可与 FastAPI（`:8000`）同时运行；Studio 不走监控台 `/chat`。

### 评测

```bash
cd backend
PYTHONPATH=. python eval/run_eval.py
```

## 关键接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/chat` | 同步诊断 |
| POST | `/chat/stream` | SSE 流式步骤 |
| GET | `/sessions` | 会话列表 |
| GET | `/metrics` | 看板指标 |
| POST | `/webhook/alert` | 模拟告警 |

## 路线图

| 阶段 | 内容 |
| --- | --- |
| Month 1 ✅ | 感知、ReAct、Mock 工具 |
| Month 2 ✅ | 监控面板、SSE、LangSmith、评测 |
| Month 3 | 云效 MCP + 钉钉 Stream |
