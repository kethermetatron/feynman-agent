"""Typer CLI adapter (thin shell over FeynmanAgentCore)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from feynman_agent import configure_logging
from feynman_agent.agent_core import FeynmanAgentCore
from feynman_agent.config import (
    get_secret_store,
    get_settings,
    reload_settings,
    save_encrypted_settings,
)
from feynman_agent.profiles import (
    DEFAULT_PROFILE,
    StudyProfileId,
    get_profile_spec,
    list_profiles,
)
from feynman_agent.secret_store import mask_secret

app = typer.Typer(
    name="feynman",
    help="Feynman Agent CLI — 论文与课件精读及费曼学习法助教",
    add_completion=False,
)
config_app = typer.Typer(help="管理本地加密 API 配置（替代明文 .env）")
app.add_typer(config_app, name="config")


def _get_core() -> FeynmanAgentCore:
    configure_logging()
    return FeynmanAgentCore()


@app.command()
def profiles() -> None:
    """列出全部支持的论文/教程学习模式。"""
    for spec in list_profiles():
        typer.echo(f"- {spec.id:18s} | {spec.label} — {spec.short_description}")


@app.command()
def ingest(
    file_path: Path = typer.Argument(..., exists=True, readable=True, help="本地 PDF 文件路径"),
    profile: str = typer.Option(
        DEFAULT_PROFILE,
        "--profile",
        "-p",
        help="学习模式 ID（如 paper_skim / paper_review / paper_reproduce / tutorial_intuition / tutorial_rigor / tutorial_practice）",
    ),
    force: bool = typer.Option(False, "--force", "-f", help="强制重建向量索引与知识点大纲"),
    no_outline: bool = typer.Option(
        False,
        "--no-outline",
        help="仅构建向量索引，跳过 LLM 知识点提取（适合无 API Key 时离线验证 RAG）",
    ),
) -> None:
    """解析 PDF、写入本地 ChromaDB 并按指定学习模式提炼核心知识点大纲。"""
    spec = get_profile_spec(profile)
    core = _get_core()
    state = core.ingest_document(
        file_path,
        profile=spec.id,
        force=force,
        skip_outline=no_outline,
        on_log=lambda msg: typer.echo(f"[log] {msg}"),
    )
    typer.echo(json.dumps(state.model_dump(), ensure_ascii=False, indent=2))


@app.command("switch-profile")
def switch_profile(
    doc_id: str = typer.Argument(..., help="已入库文档 doc_id"),
    profile: str = typer.Argument(..., help="目标学习模式 ID"),
    force: bool = typer.Option(False, "--force", "-f", help="强制重新生成该模式大纲"),
) -> None:
    """复用已有向量索引，为已入库文档切换或生成另一种学习模式的大纲与进度。"""
    spec = get_profile_spec(profile)
    core = _get_core()
    state = core.switch_document_profile(
        doc_id,
        spec.id,
        force=force,
        on_log=lambda msg: typer.echo(f"[log] {msg}"),
    )
    typer.echo(json.dumps(state.model_dump(), ensure_ascii=False, indent=2))


@app.command("list")
def list_docs() -> None:
    """列出本地已摄取的全部文档、学习模式及掌握进度。"""
    core = _get_core()
    docs = core.list_documents()
    if not docs:
        typer.echo("暂无已入库文档。请先运行 `feynman-cli ingest <pdf_path>`。")
        return
    for doc in docs:
        mastered = sum(1 for c in doc.concepts if c.status == "mastered")
        total = len(doc.concepts)
        typer.echo(
            f"- {doc.doc_id} | [{doc.study_profile}] | {doc.filename} "
            f"({doc.total_pages} 页) | 掌握 {mastered}/{total}"
        )


@app.command()
def state(
    doc_id: str = typer.Argument(..., help="文档 doc_id"),
    profile: Optional[str] = typer.Option(None, "--profile", "-p", help="指定学习模式 ID"),
) -> None:
    """查看指定文档的知识点大纲、掌握状态、历史盲区与费曼对话记录。"""
    core = _get_core()
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    doc_state = core.get_learning_state(doc_id, profile=pid)
    typer.echo(json.dumps(doc_state.model_dump(), ensure_ascii=False, indent=2))


@app.command()
def search(
    doc_id: str = typer.Argument(..., help="文档 doc_id"),
    query: str = typer.Argument(..., help="检索问题或关键词"),
    top_k: int = typer.Option(4, "--top-k", "-k", help="返回片段数量"),
    mode: str = typer.Option(
        "hybrid",
        "--mode",
        "-m",
        help="检索方式：hybrid（向量+文字混合）| vector（语义向量）| text（精确文字/BM25）",
    ),
) -> None:
    """在指定文档中检索带 [Page X] 溯源的原文片段（支持混合/向量/文字检索）。"""
    core = _get_core()
    chunks = core.search_document(doc_id, query, top_k=top_k, mode=mode)  # type: ignore[arg-type]
    if not chunks:
        typer.echo("未检索到匹配片段。")
        return
    for idx, chunk in enumerate(chunks, start=1):
        typer.echo(f"\n[{idx}] [Page {chunk.page}] (score={chunk.score:.4f})")
        typer.echo(chunk.text)


@app.command()
def ask(
    doc_id: str = typer.Argument(..., help="文档 doc_id"),
    question: str = typer.Argument(..., help="向文档提出的问题"),
    profile: Optional[str] = typer.Option(None, "--profile", "-p", help="指定学习模式 ID"),
    top_k: Optional[int] = typer.Option(None, "--top-k", "-k", help="检索片段数量"),
    web: bool = typer.Option(
        False,
        "--web",
        help="独立模式下开启联网补充背景（自动区分 [Page X] 与 [Web] 来源）",
    ),
    max_rounds: int = typer.Option(
        3,
        "--max-rounds",
        "-r",
        help="自主多轮检索最大轮次（1-4）",
    ),
) -> None:
    """问答模式：自主多轮向量+文字检索 + 相关性门控 + 带 [Page X] 引用回答。"""
    core = _get_core()
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    resp = core.answer_question(
        doc_id,
        question,
        profile=pid,
        top_k=top_k,
        use_web_search=web,
        max_rounds=max_rounds,
        on_log=lambda msg: typer.echo(f"[log] {msg}"),
    )
    typer.echo("\n=== 回答 ===")
    typer.echo(resp.answer)
    if resp.web_citations:
        typer.echo("\n=== 联网补充来源 ===")
        for idx, item in enumerate(resp.web_citations, start=1):
            typer.echo(f"[{idx}] ({item.source}) {item.title} -> {item.url}")


@app.command("web-search")
def web_search(
    query: str = typer.Argument(..., help="独立模式联网检索关键词"),
    max_results: int = typer.Option(4, "--max-results", "-n", help="最大返回条数"),
) -> None:
    """独立模式联网检索调试命令（MCP 模式下不会暴露此工具，走宿主联网）。"""
    core = _get_core()
    results = core.search_web(query, max_results=max_results)
    if not results:
        typer.echo("未获取到联网结果（请检查网络连接或 WEB_SEARCH_PROXY / API Key 配置）。")
        return
    for idx, item in enumerate(results, start=1):
        typer.echo(f"\n[{idx}] ({item.source}) {item.title}\nURL: {item.url}\n{item.snippet}")


@app.command()
def feynman(
    doc_id: str = typer.Argument(..., help="文档 doc_id"),
    concept_id: str = typer.Argument(..., help="知识点 ID，如 concept_1"),
    explanation: str = typer.Argument(..., help="你用自己的话复述该知识点（支持顺着追问多轮补充）"),
    profile: Optional[str] = typer.Option(None, "--profile", "-p", help="指定学习模式 ID"),
    web: bool = typer.Option(
        False,
        "--web",
        help="独立模式下开启联网核验外部背景概念（论文事实仍严格以 [Page X] 为准）",
    ),
) -> None:
    """费曼检验模式：支持多轮上下文累积评分，返回结构化批改并更新掌握度。"""
    core = _get_core()
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    resp = core.evaluate_feynman(
        doc_id,
        concept_id,
        explanation,
        profile=pid,
        use_web_search=web,
        on_log=lambda msg: typer.echo(f"[log] {msg}"),
    )
    typer.echo("\n" + resp.answer)


@app.command("reset-concept")
def reset_concept(
    doc_id: str = typer.Argument(..., help="文档 doc_id"),
    concept_id: str = typer.Argument(..., help="知识点 ID，如 concept_1"),
    profile: Optional[str] = typer.Option(None, "--profile", "-p", help="指定学习模式 ID"),
) -> None:
    """清空指定知识点的多轮费曼历史与盲区，便于重新闭卷完整复述。"""
    core = _get_core()
    pid: Optional[StudyProfileId] = get_profile_spec(profile).id if profile else None
    updated = core.reset_feynman_concept(doc_id, concept_id, profile=pid)
    typer.echo(f"已重置 {updated.id} ({updated.name})，当前状态：{updated.status}")


@config_app.command("show")
def config_show() -> None:
    """查看当前生效配置与加密状态（所有密钥均脱敏显示）。"""
    settings = get_settings()
    store = get_secret_store(settings.data_dir)
    info = {
        "encryption_mode": store.get_encryption_mode() or "not_configured",
        "store_path": str(store.store_path),
        "llm_base_url": settings.llm_base_url,
        "llm_model": settings.llm_model,
        "llm_api_key": mask_secret(settings.llm_api_key),
        "llm_temperature": settings.llm_temperature,
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.embedding_model,
        "web_search_provider": settings.web_search_provider,
        "web_search_proxy": settings.web_search_proxy,
        "tavily_api_key": mask_secret(settings.tavily_api_key),
        "bocha_api_key": mask_secret(settings.bocha_api_key),
    }
    typer.echo(json.dumps(info, ensure_ascii=False, indent=2))


@config_app.command("set")
def config_set(
    base_url: Optional[str] = typer.Option(None, "--base-url", help="OpenAI 兼容 Base URL"),
    model: Optional[str] = typer.Option(None, "--model", help="对话模型名称"),
    api_key: Optional[str] = typer.Option(
        None,
        "--api-key",
        prompt=False,
        hide_input=True,
        help="LLM API Key（加密存储，不写明文 .env）",
    ),
    tavily_key: Optional[str] = typer.Option(None, "--tavily-key", help="Tavily API Key"),
    bocha_key: Optional[str] = typer.Option(None, "--bocha-key", help="博查 Bocha API Key"),
    proxy: Optional[str] = typer.Option(None, "--proxy", help="联网搜索代理地址"),
    passphrase: Optional[str] = typer.Option(
        None,
        "--passphrase",
        hide_input=True,
        help="可选：自定义主密码（留空默认使用 Windows DPAPI 自动加密）",
    ),
) -> None:
    """加密保存 LLM / 联网配置到本地加密存储。"""
    updates = {
        "llm_base_url": base_url,
        "llm_model": model,
        "llm_api_key": api_key,
        "tavily_api_key": tavily_key,
        "bocha_api_key": bocha_key,
        "web_search_proxy": proxy,
    }
    filtered = {k: v for k, v in updates.items() if v is not None and str(v).strip()}
    if not filtered:
        typer.echo("未提供任何需要更新的参数。示例：feynman-cli config set --base-url ... --model ... --api-key ...")
        return
    _, mode = save_encrypted_settings(filtered, passphrase=passphrase or None)
    typer.echo(f"配置已加密保存（模式：{mode}）。运行 `feynman-cli config show` 可查看脱敏结果。")


@config_app.command("test")
def config_test() -> None:
    """测试当前加密配置下的 LLM 连通性。"""
    core = _get_core()
    ok, msg = core.test_llm_connection()
    typer.echo(msg)
    if not ok:
        raise typer.Exit(code=1)


@config_app.command("clear")
def config_clear() -> None:
    """删除本地加密配置文件。"""
    store = get_secret_store()
    if store.clear():
        reload_settings()
        typer.echo("已清除本地加密配置文件。")
    else:
        typer.echo("本地不存在加密配置文件。")


if __name__ == "__main__":
    app()
