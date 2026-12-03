# Month 1 任务清单：打地基（3.1 → 3.3）

> 总目标见 `项目需求.md` V2.3。本月不接云效 / 钉钉，用 Mock 数据跑通诊断闭环。

## 目标

完成智能感知、任务编排、基础工具调用，让「首页白屏」类故障可走完一次完整诊断。

## 任务

### M1-1 项目骨架
- [x] FastAPI 后端骨架（`/chat`、`/webhook/alert`、健康检查）
- [x] 依赖与配置：`requirements.txt` / `.env.example`（LLM API Key、模型名）
- [x] README：本地启动与调用示例

### M1-2 智能感知与交互（3.1）
- [x] 文本对话接口：传入用户问题，返回诊断结果
- [x] 多模态：支持图片 URL / base64，转成描述后并入诊断上下文
- [x] 告警 Webhook：接收模拟 Sentry / Prometheus JSON，触发同款诊断流程

### M1-3 任务规划与编排（3.2）
- [x] LangGraph 诊断闭环（本月落地形态为工具循环；后续收成 Supervisor + 并行通道，见 V2.3）
- [x] 会话 state：`session_id` 支持多轮追问
- [x] SQLite Checkpointer：同一次运行可断点续跑

### M1-4 基础工具（3.3，全部 Mock）
- [x] `query_sentry`：按关键词查错误堆栈
- [x] `wiki_rag`：检索《前端故障排查手册》片段
- [x] `net_check`：模拟 Ping / CDN 状态检查
- [x] 工具失败重试（仅超时 / 连接错误，最多 3 次）+ 兜底话术

### M1-5 验收场景
- [x] 文本：「首页白屏，TypeError: props.data is undefined」→ 调用工具并给出根因建议
- [x] Webhook：POST 模拟 Sentry 告警 → 自动诊断并返回结果
- [x] 多轮：「再查一下 CDN」→ 同一 `session_id` 下继续诊断
- [x] `DEMO_MODE`：无 LLM Key 时可本地验收全流程

## 明确不做

- 可视化监控面板、Langfuse（Month 2）
- 云效 / 钉钉（Month 3）
- 独立向量库（需求 V2.3 永久不做）

## 技术约束

- Agent 框架：LangGraph
- 后端：Python + FastAPI
- LLM：只从 `backend/.env` 读取 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`
- 工具数据：本地 JSON Mock，不依赖真实 Sentry / Wiki

## 对照 `项目需求.md` V2.3

本月交付保留为已完成地基。后续口径以需求文档为准：

- 运行时已从「整条不受限 ReAct」收成：Supervisor 分流 → 选中通道并行 → 通道内有上限 ReAct → Reduce → 必要时 HITL。
- `session_id` 仍用于监控台会话列表；每一次诊断另开 `thread_id = {session}:{run}`。追问是新诊断，并带上上一轮结论摘要。
- 向量库不再「留给后面补」；长期经验用评测集和手册 JSON。
- `get_change_diff` Mock 属于代码通道，可在 Month 1 之后补上，不要求本月清单回溯勾选。
- Webhook 只触发只读诊断，即使正文含「创建缺陷」也不进入审批。
