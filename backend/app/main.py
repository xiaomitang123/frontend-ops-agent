"""FastAPI entrypoint for Frontend Ops-Agent."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.graph import close_agent, get_agent, use_demo_mode
from app.api.routes import router
from app.config import get_settings
from app.observability.langsmith_client import ensure_langsmith_env, langsmith_enabled

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    ensure_langsmith_env()
    logger.info("Starting Frontend Ops-Agent (month-2)…")
    logger.info("Loaded env file: %s (exists=%s)", settings.env_file_path, settings.env_file_path.exists())
    logger.info(
        "LLM from .env: model=%s base=%s key=%s",
        settings.llm_model,
        settings.llm_base_url,
        "set" if settings.has_llm_credentials else "missing",
    )
    await get_agent()
    logger.info("Runtime demo_mode=%s", use_demo_mode())
    logger.info(
        "LangSmith enabled=%s project=%s",
        langsmith_enabled(),
        settings.langsmith_project_name if langsmith_enabled() else "-",
    )
    try:
        yield
    finally:
        await close_agent()
        logger.info("Shutting down Frontend Ops-Agent…")


app = FastAPI(
    title="Frontend Ops-Agent",
    description="前端工程化智能运维助手 — Month 2：可视化 / LangSmith / SSE",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
async def root():
    return {
        "name": "Frontend Ops-Agent",
        "phase": "month-2",
        "docs": "/docs",
        "endpoints": [
            "/health",
            "/chat",
            "/chat/stream",
            "/webhook/alert",
            "/sessions",
            "/metrics",
        ],
        "demo_mode": use_demo_mode(),
        "langsmith": langsmith_enabled(),
    }
