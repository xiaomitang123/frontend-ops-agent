#!/usr/bin/env python3
"""Batch-run eval dataset against the agent (DEMO_MODE friendly).

Usage:
  cd backend && PYTHONPATH=. python eval/run_eval.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agent.graph import run_agent  # noqa: E402
from app.observability.metrics import metrics_store  # noqa: E402


def score_case(case: dict, result: dict) -> dict:
    steps = result.get("steps") or []
    tools_called: set[str] = set()
    blob_parts = [result.get("reply") or ""]
    for s in steps:
        blob_parts.append(json.dumps(s, ensure_ascii=False))
        if s.get("type") == "observation" and s.get("tool"):
            tools_called.add(s["tool"])
        if s.get("type") == "tool_call":
            for t in s.get("tools") or []:
                if t.get("name"):
                    tools_called.add(t["name"])
    blob = "\n".join(blob_parts)

    expected_tools = set(case.get("expected_tools") or [])
    tool_hit = len(expected_tools & tools_called) / len(expected_tools) if expected_tools else 1.0
    keywords = case.get("expected_keywords") or []
    kw_hits = sum(1 for k in keywords if k.lower() in blob.lower())
    kw_score = kw_hits / len(keywords) if keywords else 1.0
    overall = round(0.5 * tool_hit + 0.5 * kw_score, 3)
    return {
        "id": case["id"],
        "tool_recall": round(tool_hit, 3),
        "keyword_hit": round(kw_score, 3),
        "score": overall,
        "tools_called": sorted(tools_called),
        "ok": overall >= 0.5,
    }


async def main() -> None:
    dataset_path = Path(__file__).with_name("dataset.json")
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        sid = f"eval-{case['id']}"
        result = await run_agent(user_text=case["input"], session_id=sid)
        scored = score_case(case, result)
        results.append(scored)
        print(f"{scored['id']}: score={scored['score']} tools={scored['tools_called']}")

    avg = sum(r["score"] for r in results) / len(results) if results else 0
    passed = sum(1 for r in results if r["ok"])
    summary = {
        "cases": len(results),
        "passed": passed,
        "avg_score": round(avg, 3),
        "results": results,
        "metrics_snapshot": metrics_store.summary(),
    }
    out = Path(__file__).with_name("last_run.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    history = Path(__file__).with_name("history.jsonl")
    with history.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "ts": time.time(),
                    "label": time.strftime("%m-%d %H:%M"),
                    "avg_score": summary["avg_score"],
                    "passed": passed,
                    "cases": len(results),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    print(f"\navg_score={summary['avg_score']} passed={passed}/{len(results)}")
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
