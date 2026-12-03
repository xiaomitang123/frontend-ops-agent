"""Ops runtime: Supervisor → parallel lanes → reduce → optional approval.

Supervisor only picks lanes. It does not call tools.
Independent lanes run together. A lane that needs a second lookup uses a
bounded ReAct loop. Wiki and network are one-shot because another call
does not depend on the first observation.
Reduce is the only node allowed to state a root cause.
Approval pauses only when the user asked to create a defect.
"""

from __future__ import annotations

import asyncio
import json
import logging
import operator
import uuid
from typing import Annotated, Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from app.agent.actions import action_store
from app.agent.conclusion import (
    draft_from_demo,
    finalize_conclusion,
    format_diagnosis_text,
    parse_llm_draft,
)
from app.agent.graph import _build_llm, _content_to_str, use_demo_mode
from app.config import get_settings
from app.tools.code_diff import get_change_diff
from app.tools.net_check import net_check
from app.tools.sentry import query_sentry
from app.tools.wiki_rag import wiki_rag

logger = logging.getLogger(__name__)

LANES = ("logs", "wiki", "network", "code")
_MAX_REACT_CALLS = 2


class OpsState(TypedDict, total=False):
    incident: str
    session_id: str
    thread_id: str
    source: str
    lanes: list[str]
    write_intent: bool
    lane: str
    evidence: Annotated[list[dict[str, Any]], operator.add]
    steps: Annotated[list[dict[str, Any]], operator.add]
    diagnosis: str
    conclusion: dict[str, Any]


def route_incident(text: str, *, source: str = "web") -> tuple[list[str], bool]:
    """Keyword router used when the model is unavailable or in demo mode."""
    lanes: list[str] = []
    lowered = text.lower()
    if any(token in text for token in ("白屏", "报错", "首页", "异常", "TypeError", "Error")) or "error" in lowered:
        lanes.extend(["logs", "wiki"])
    if any(token in text for token in ("CDN", "cdn", "Chunk", "网络", "广州", "静态", "网关", "接口")):
        lanes.append("network")
    if any(token in text for token in ("commit", "diff", "分支", "改动", "Home.vue", "props", "代码")):
        lanes.append("code")
    if any(token in text for token in ("白屏", "TypeError", "props")):
        lanes.append("code")
    if not lanes:
        lanes = ["logs", "wiki"]
    # Webhook alerts are read-only even if the payload mentions creating a defect.
    write_intent = source != "webhook" and any(
        token in text for token in ("建缺陷", "创建缺陷", "提缺陷", "提单")
    )
    return list(dict.fromkeys(lanes)), write_intent


def _lane_timeout() -> float:
    return get_settings().lane_timeout_s


async def supervisor(state: OpsState) -> dict[str, Any]:
    incident = state.get("incident") or ""
    source = state.get("source") or "web"
    rule_lanes, rule_write = route_incident(incident, source=source)
    lanes, write_intent = rule_lanes, rule_write
    if not use_demo_mode():
        try:
            model_lanes, model_write = await asyncio.wait_for(_llm_route(incident), timeout=15)
            # Union with keyword rules so the model cannot drop the logs lane by accident.
            lanes = list(dict.fromkeys([*model_lanes, *rule_lanes]))
            write_intent = (model_write or rule_write) and source != "webhook"
        except Exception as exc:  # noqa: BLE001
            logger.warning("supervisor degraded to keyword router: %s", exc)
            lanes, write_intent = rule_lanes, rule_write
    if source == "webhook":
        write_intent = False
    return {
        "lanes": lanes,
        "write_intent": write_intent,
        "steps": [
            {
                "type": "tool_call",
                "node": "supervisor",
                "thought": f"分流到并行通道：{', '.join(lanes)}"
                + ("；写操作关闭（webhook）" if source == "webhook" else ""),
                "tools": [{"name": lane, "args": {"parallel": True}} for lane in lanes],
            }
        ],
    }


async def _llm_route(incident: str) -> tuple[list[str], bool]:
    llm = _build_llm()
    prompt = (
        "你是分流器，不查证据，不给根因。根据故障描述返回 JSON："
        '{"lanes":["logs","wiki","network","code"],"write_intent":false}。'
        "lanes 只保留相关项。write_intent 仅当用户明确要求创建缺陷单时为 true。"
        f"\n\n{incident}"
    )
    raw = _content_to_str((await llm.ainvoke(prompt)).content)
    start, end = raw.find("{"), raw.rfind("}")
    data = json.loads(raw[start : end + 1])
    lanes = [lane for lane in data.get("lanes") or [] if lane in LANES]
    if not lanes:
        raise ValueError("empty lanes")
    return lanes, bool(data.get("write_intent"))


def fan_out(state: OpsState) -> list[Send]:
    incident = state.get("incident") or ""
    return [
        Send(
            "investigate",
            {
                "incident": incident,
                "lane": lane,
                "session_id": state.get("session_id", ""),
                "thread_id": state.get("thread_id", ""),
            },
        )
        for lane in (state.get("lanes") or ["logs"])
    ]


async def investigate(state: OpsState) -> dict[str, Any]:
    lane = state.get("lane") or "logs"
    incident = state.get("incident") or ""
    try:
        content, steps = await asyncio.wait_for(_run_lane(lane, incident), timeout=_lane_timeout())
        evidence = {"lane": lane, "ok": True, "content": content}
    except TimeoutError:
        evidence = {"lane": lane, "ok": False, "content": f"{lane} 超时，已跳过该通道"}
        steps = [
            {
                "type": "observation",
                "node": lane,
                "tool": lane,
                "content": evidence["content"],
                "ok": False,
            }
        ]
    except Exception as exc:  # noqa: BLE001
        evidence = {"lane": lane, "ok": False, "content": f"{lane} 失败，已降级：{exc}"}
        steps = [
            {
                "type": "observation",
                "node": lane,
                "tool": lane,
                "content": evidence["content"],
                "ok": False,
            }
        ]
    for step in steps:
        step["node"] = lane
    return {"evidence": [evidence], "steps": steps}


async def _run_lane(lane: str, incident: str) -> tuple[str, list[dict[str, Any]]]:
    if lane == "logs":
        return await _call_lane(query_sentry, {"keyword": incident[:120]}, "logs", incident, "只使用 query_sentry，最多两次。")
    if lane == "wiki":
        return await _once(wiki_rag, {"query": incident[:120]})
    if lane == "network":
        return await _once(net_check, {"target": _network_target(incident)})
    if lane == "code":
        return await _call_lane(
            get_change_diff,
            {"keyword": incident[:120]},
            "code",
            incident,
            "只使用 get_change_diff。若没有相关改动，停止，不要编造 commit。",
        )
    raise ValueError(f"unknown lane {lane}")


async def _call_lane(tool, demo_args: dict, lane: str, incident: str, instruction: str):
    """Wiki/network stay one-shot. Logs and code may take a second step."""
    if use_demo_mode() or lane in {"wiki", "network"}:
        return await _once(tool, demo_args)
    return await _react(incident, [tool], instruction)


async def _once(tool, args: dict) -> tuple[str, list[dict[str, Any]]]:
    try:
        result = await asyncio.to_thread(tool.invoke, args)
        ok = True
        text = str(result)[:4000]
    except Exception as exc:  # noqa: BLE001
        ok = False
        text = f"工具失败：{exc}"
    return text, [
        {
            "type": "tool_call",
            "node": "lane",
            "tools": [{"name": tool.name, "args": args}],
        },
        {
            "type": "observation",
            "node": "lane",
            "tool": tool.name,
            "content": text[:2000],
            "ok": ok,
        },
    ]


async def _react(incident: str, tools: list, instruction: str) -> tuple[str, list[dict[str, Any]]]:
    llm = _build_llm().bind_tools(tools)
    messages: list = [
        SystemMessage(content=instruction + " 拿到观察结果后，除非明显缺一个关键词，否则不要再调用工具。"),
        HumanMessage(content=incident),
    ]
    tool_map = {tool.name: tool for tool in tools}
    steps: list[dict[str, Any]] = []
    blobs: list[str] = []
    used = 0
    while used < _MAX_REACT_CALLS:
        ai = await llm.ainvoke(messages)
        if not ai.tool_calls:
            break
        messages.append(ai)
        steps.append(
            {
                "type": "tool_call",
                "node": "react",
                "thought": _content_to_str(ai.content) if ai.content else None,
                "tools": [{"name": call["name"], "args": call.get("args") or {}} for call in ai.tool_calls],
            }
        )
        for call in ai.tool_calls:
            used += 1
            name = call["name"]
            selected = tool_map.get(name)
            if selected is None or used > _MAX_REACT_CALLS:
                text = f"已停止继续调用 {name}"
            else:
                try:
                    text = str(await asyncio.to_thread(selected.invoke, call.get("args") or {}))[:4000]
                except Exception as exc:  # noqa: BLE001
                    text = f"工具失败：{exc}"
            blobs.append(text)
            steps.append(
                {
                    "type": "observation",
                    "node": "react",
                    "tool": name,
                    "content": text[:2000],
                    "ok": not text.startswith("工具失败"),
                }
            )
            messages.append(ToolMessage(content=text, tool_call_id=call["id"], name=name))
    if not blobs:
        blobs.append("该通道没有取得工具证据。")
    return "\n\n".join(blobs), steps


def _network_target(incident: str) -> str:
    lowered = incident.lower()
    if "gateway" in lowered or "网关" in incident or "接口" in incident:
        return "gateway.example.com"
    return "cdn.example.com"


async def reduce(state: OpsState) -> dict[str, Any]:
    evidence = state.get("evidence") or []
    incident = state.get("incident") or ""
    write_intent = bool(state.get("write_intent"))
    try:
        if use_demo_mode():
            draft = draft_from_demo(incident, evidence)
        else:
            draft = await asyncio.wait_for(_llm_reduce_draft(incident, evidence), timeout=30)
    except Exception as exc:  # noqa: BLE001
        logger.warning("reduce degraded to deterministic draft: %s", exc)
        draft = draft_from_demo(incident, evidence)

    conclusion = finalize_conclusion(draft=draft, evidence=evidence, reused=False)
    diagnosis = format_diagnosis_text(conclusion, write_intent=write_intent)
    return {
        "diagnosis": diagnosis,
        "conclusion": conclusion,
        "steps": [{"type": "answer", "node": "reduce", "content": diagnosis}],
    }


async def _llm_reduce_draft(incident: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    llm = _build_llm()
    packed = "\n\n".join(
        f"[{item['lane']}] {'ok' if item.get('ok') else 'degraded'}\n{item.get('content', '')[:2500]}"
        for item in evidence
    )
    prompt = (
        "你是前端故障汇总器。只能根据通道证据起草结论，不能调用工具，不能编造未出现的文件或 commit。\n"
        "只返回 JSON（不要置信度字段，置信度由运行时计算）：\n"
        '{"summary":"一两句现象和根因","suggestion":"修复建议",'
        '"patch_suggestion":"最多十几行修改示意或 null",'
        '"file":"证据中出现的文件或 null","line":45,"commit":"证据中出现的 sha 或 null"}\n'
        "证据不足时 summary 写清楚缺什么；找不到的 file/line/commit 必须为 null。\n\n"
        f"故障：\n{incident}\n\n证据：\n{packed}"
    )
    raw = _content_to_str((await llm.ainvoke(prompt)).content)
    return parse_llm_draft(raw)


def route_after_reduce(state: OpsState) -> str:
    if state.get("write_intent"):
        return "approval"
    return END


async def approval(state: OpsState) -> dict[str, Any]:
    from langgraph.config import get_config

    action_id = uuid.uuid4().hex[:10]
    thread_id = get_config().get("configurable", {}).get("thread_id", state.get("thread_id", ""))
    action_store.create(
        action_id=action_id,
        session_id=state.get("session_id") or thread_id,
        thread_id=thread_id,
        draft=state.get("diagnosis") or "",
    )
    decision = interrupt(
        {
            "action_id": action_id,
            "question": "是否创建缺陷单？",
            "options": ["确认", "取消"],
        }
    )
    approved = str(decision).strip().lower() in {"approve", "确认", "yes", "y"}
    if approved:
        action_store.resolve(action_id, "approved", "mock defect created")
        note = "【审批】已确认。缺陷单已记录（Mock，未调用云效写接口）。"
    else:
        action_store.resolve(action_id, "rejected", "user rejected")
        note = "【审批】已取消创建缺陷单。上面的诊断结论仍然有效。"
    diagnosis = (state.get("diagnosis") or "") + "\n\n" + note
    conclusion = dict(state.get("conclusion") or {})
    if conclusion:
        conclusion = {**conclusion, "suggestion": (conclusion.get("suggestion") or "") + f"\n{note}"}
    return {
        "diagnosis": diagnosis,
        "conclusion": conclusion,
        "steps": [{"type": "answer", "node": "approval", "content": note}],
    }


def build_ops_graph(checkpointer=None):
    graph = StateGraph(OpsState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("investigate", investigate)
    graph.add_node("reduce", reduce)
    graph.add_node("approval", approval)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", fan_out, ["investigate"])
    graph.add_edge("investigate", "reduce")
    graph.add_conditional_edges("reduce", route_after_reduce, {"approval": "approval", END: END})
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=checkpointer)


async def resume_action(action_id: str, decision: str) -> dict[str, Any]:
    record = action_store.get(action_id)
    if not record:
        raise KeyError(action_id)
    if record.get("status") != "pending":
        raise RuntimeError(f"action {action_id} is {record.get('status')}")
    from app.agent.graph import get_agent

    graph = await get_agent()
    config = {"configurable": {"thread_id": record["thread_id"]}}
    result = await graph.ainvoke(Command(resume=decision), config)
    return {
        "action_id": action_id,
        "status": "approved" if str(decision).lower() in {"approve", "确认", "yes"} else "rejected",
        "reply": result.get("diagnosis") or "",
        "session_id": record.get("session_id"),
    }
