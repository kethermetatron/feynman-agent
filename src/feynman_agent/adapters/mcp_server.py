"""FastMCP server exposing Feynman Agent tools over stdio for Agent Harnesses."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

# Silence telemetry and progress bars before importing heavy libraries
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("CHROMA_TELEMETRY", "False")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from fastmcp import FastMCP

from feynman_agent import configure_logging
from feynman_agent.agent_core import FeynmanAgentCore
from feynman_agent.profiles import DEFAULT_PROFILE, StudyProfileId, get_profile_spec

configure_logging(logging.INFO)
logger = logging.getLogger(__name__)

mcp = FastMCP(
    "feynman-agent",
    instructions=(
        "Feynman Agent MCP 服务专注于本地 PDF 溯源检索、论文/教程分模式大纲与多轮费曼进度管理。"
        "在 MCP 模式下，本服务主动禁用内置网页搜索；若本地文档片段未覆盖前置概念、引用文献或外部背景，"
        "请直接调用宿主（Host Harness）自带的联网搜索工具补充，并严格区分文档 [Page X] 与外部网页来源。"
    ),
)


@lru_cache(maxsize=1)
def _get_core() -> FeynmanAgentCore:
    """Lazily initialize FeynmanAgentCore in MCP mode (defers web search to host)."""
    return FeynmanAgentCore(runtime_mode="mcp")


@mcp.tool()
def ingest_document(
    file_path: str,
    profile: str = DEFAULT_PROFILE,
) -> Dict[str, Any]:
    """解析本地 PDF，构建本地向量索引并按学习模式（paper_skim/paper_review/paper_reproduce/tutorial_intuition/tutorial_rigor/tutorial_practice）提取核心知识点大纲。"""
    spec = get_profile_spec(profile)
    state = _get_core().ingest_document(file_path, profile=spec.id)
    return state.model_dump()


@mcp.tool()
def list_documents() -> List[Dict[str, Any]]:
    """列出本地已摄取的所有文档、对应学习模式及知识点掌握概览。"""
    docs = _get_core().list_documents()
    return [
        {
            "doc_id": doc.doc_id,
            "filename": doc.filename,
            "doc_type": doc.doc_type,
            "study_profile": doc.study_profile,
            "total_pages": doc.total_pages,
            "total_concepts": len(doc.concepts),
            "mastered_concepts": sum(1 for c in doc.concepts if c.status == "mastered"),
        }
        for doc in docs
    ]


@mcp.tool()
def get_learning_state(
    doc_id: str,
    profile: Optional[str] = None,
) -> Dict[str, Any]:
    """获取指定文档（可选指定学习模式）的所有知识点、掌握度、历史盲区及多轮费曼历史。"""
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    state = _get_core().get_learning_state(doc_id, profile=pid)
    return state.model_dump()


@mcp.tool()
def search_document(
    doc_id: str,
    query: str,
    top_k: int = 4,
    mode: str = "hybrid",
) -> List[Dict[str, Any]]:
    """检索文档原文，支持 mode='hybrid'（向量+文字混合）/'vector'（语义向量）/'text'（精确文字/BM25），返回带 text、page、score 的片段列表。"""
    search_mode = mode if mode in {"vector", "text", "hybrid"} else "hybrid"
    chunks = _get_core().search_document(doc_id, query, top_k=top_k, mode=search_mode)  # type: ignore[arg-type]
    return [chunk.model_dump() for chunk in chunks]


@mcp.tool()
def submit_feynman_explanation(
    doc_id: str,
    concept_id: str,
    explanation: str,
    profile: Optional[str] = None,
) -> Dict[str, Any]:
    """提交用户对指定知识点的费曼复述（自动携带前序多轮对话上下文），返回结构化批改结果并持久化更新学习进度。"""
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    response = _get_core().evaluate_feynman(
        doc_id,
        concept_id,
        explanation,
        profile=pid,
    )
    return {
        "doc_id": doc_id,
        "concept_id": concept_id,
        "evaluation": response.evaluation.model_dump() if response.evaluation else None,
        "answer": response.answer,
        "citations": [c.model_dump() for c in response.citations],
        "tool_logs": response.tool_logs,
    }


@mcp.tool()
def switch_document_profile(
    doc_id: str,
    profile: str,
) -> Dict[str, Any]:
    """复用已有向量索引，为已入库文档切换或生成另一种学习模式（论文3档 / 教程3档）的知识点大纲与独立进度。"""
    spec = get_profile_spec(profile)
    state = _get_core().switch_document_profile(doc_id, spec.id)
    return state.model_dump()


@mcp.tool()
def reset_feynman_concept(
    doc_id: str,
    concept_id: str,
    profile: Optional[str] = None,
) -> Dict[str, Any]:
    """清空指定知识点的多轮费曼历史与盲区，便于重新闭卷完整复述。"""
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    concept = _get_core().reset_feynman_concept(doc_id, concept_id, profile=pid)
    return concept.model_dump()


def main() -> None:
    """Run FastMCP over stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
