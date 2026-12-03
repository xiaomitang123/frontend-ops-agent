"""LangGraph Studio entry — compiled ops graph without a custom checkpointer.

Agent Server / Studio provides persistence itself; passing MemorySaver here
causes graph load to fail.
"""

from __future__ import annotations

from app.agent.orchestrator import build_ops_graph

# Exported for langgraph.json → "./app/agent/studio_graph.py:graph"
graph = build_ops_graph(checkpointer=None)
