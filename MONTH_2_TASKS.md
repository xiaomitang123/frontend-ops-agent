# 第 2 个月开发任务清单：做门面与可观测性建设

**阶段目标**：完成可视化监控大盘搭建，接入 Langfuse 实现全链路追踪，让每一次诊断的通道调用、降级和结论清晰可见、可量化。
**核心交付物**：Next.js 监控面板 + 可选 Langfuse 的后端，能实时展示执行链路、耗时，并读取真实评测记录。

对照 `项目需求.md` V2.3。

---

## 第 1 周：Langfuse 环境搭建与基础接入
**目标**：把 LLMOps 的“行车记录仪”装好，确保能看到每一次 LLM 调用的细节。

- [x] **1. 部署 Langfuse 服务**
    * **方案 A（推荐 - 快速）**：注册 Langfuse Cloud，在 `.env` 填入 `pk-lf-...` / `sk-lf-...`。
    * **方案 B（自托管）**：`docker-compose.langfuse.yml` 一键启动本地 Langfuse。
- [x] **2. 后端接入 Langfuse SDK**
    * `requirements.txt` 增加 `langfuse`；`.env` 支持 `LANGFUSE_*`。
    * 未配置密钥时自动降级，本地 Metrics / Trace Panel 仍可用。
- [x] **3. 挂到诊断运行时**
    * 通过 Langfuse CallbackHandler 挂到 LangGraph `config.callbacks`。
    * 无密钥时记录本地 `trace_id`；开启 Langfuse 后返回 `trace_url`。

## 第 2 周：前端监控大盘基础搭建
**目标**：搭好 React 骨架，能展示基础的对话界面。

- [x] **1. 初始化前端项目**：`frontend/` Next.js + TypeScript + Tailwind
- [x] **2. 基础布局**：左侧会话、中间对话、右侧 Trace Panel
- [x] **3. 对接后端 API**：调用 `/chat/stream` 与 `/sessions`

## 第 3 周：核心亮点 - 执行链路可视化
**目标**：把诊断过程从黑盒变成白盒。

- [x] **1. 后端 SSE**：`POST /chat/stream`（`status` / `step` / `final` / `done`）
- [x] **2. 前端链路面板**：分流 / 工具 / 观察 / 结论时间线实时渲染
- [x] **3. Langfuse 跳转**：Trace Panel 底部「查看完整 Trace」外链（不嵌 iframe）

## 第 4 周：评测体系与数据看板
**目标**：用数据说话。

- [x] **1. Dataset**：`backend/eval/dataset.json`（起步案例集）
- [x] **2. 评测脚本**：`backend/eval/run_eval.py`，结果写入 `last_run.json` / `history.jsonl`
- [x] **3. Dashboard**：`/dashboard` 展示调用量、成功率、耗时、工具分布、评测趋势

---

### 本月避坑指南
1. **流式输出**：SSE 已开 CORS + ping 心跳（`sse-starlette`）。
2. **Langfuse**：用 CallbackHandler 挂到图 config，不在每个节点上套装饰器。未配置密钥时主流程不受影响。
3. **前端**：监控台以链路可读为主；Langfuse 用外链，不嵌整页 iframe。

## 对照 `项目需求.md` V2.3

本月交付保留。指标口径以 V2.3 为准，下列旧说法作废：

- 「工具是否叫到 + 关键词是否出现」只能说明流程没断，**不能**叫做根因准确率。Month 3 改为：期望 `file` 命中，且 `commit` 或符号至少命中一个；引用的文件 / commit 必须出现在通道证据里，否则该条 0 分。
- 看板评测曲线只读 `backend/eval/history.jsonl`（或最近一次 `last_run.json`）。没有评测记录时为空，不预置上涨曲线。
- 置信度由运行时按证据互证规则计算，不采用模型自报「置信度：高」。
- Trace 后续应能标出 `degraded_lanes`；本月未做完的部分并入 Month 3 结论契约，不要求本月回溯重做面板。
