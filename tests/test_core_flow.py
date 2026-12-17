"""End-to-end smoke tests, architecture guardrails, and core flow verification."""

from __future__ import annotations

import ast
import hashlib
import math
import os
from pathlib import Path
from typing import Dict, List, Sequence, Type, TypeVar

import pymupdf
import httpx
import pytest
from openai import BadRequestError
from pydantic import BaseModel

from feynman_agent.agent_core import FeynmanAgentCore
from feynman_agent.config import Settings
from feynman_agent.llm_client import LLMClient, extract_json_payload
from feynman_agent.memory_store import MemoryStore
from feynman_agent.rag_engine import RAGEngine, ScannedPDFError
from feynman_agent.schemas import (
    ConceptOutlineOutput,
    FeynmanEvaluation,
    QueryRewriteOutput,
    RetrievalStepDecision,
    WebSearchResult,
)

T = TypeVar("T", bound=BaseModel)


class DeterministicHashEmbedder:
    """Fast offline bag-of-trigrams embedder for deterministic vector tests."""

    dim = 64

    def _encode(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        normalized = text.lower().strip()
        tokens = normalized.split()
        grams = list(tokens)
        for token in tokens:
            for i in range(max(1, len(token) - 2)):
                grams.append(token[i : i + 3])
        if not grams:
            vec[0] = 1.0
            return vec
        for gram in grams:
            h = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._encode(t) for t in texts]

    def embed_query(self, query: str) -> List[float]:
        return self._encode(query)


class FakeLLMClient(LLMClient):
    """Programmable fake LLM client for deterministic offline core-flow testing."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings=settings)
        self.eval_scores: List[int] = [65, 90]
        self._eval_call_idx = 0
        self.recorded_eval_prompts: List[str] = []
        self.recorded_outline_prompts: List[str] = []

    def chat_text(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> str:
        return (
            "Scaled Dot-Product Attention computes dot products of queries with keys, "
            "divides each by sqrt(d_k), and applies a softmax function to obtain weights "
            "on the values [Page 2]."
        )

    def chat_structured(
        self,
        messages: List[Dict[str, str]],
        response_model: Type[T],
        *,
        temperature: float | None = None,
        max_retries: int | None = None,
    ) -> T:
        if response_model is ConceptOutlineOutput:
            self.recorded_outline_prompts.append(messages[-1]["content"])
            return ConceptOutlineOutput.model_validate(
                {
                    "concepts": [
                        {
                            "name": "Transformer Architecture",
                            "summary": "A sequence transduction model based solely on attention mechanisms.",
                            "source_pages": [1],
                        },
                        {
                            "name": "Scaled Dot-Product Attention",
                            "summary": "Computes softmax(QK^T / sqrt(d_k))V to prevent vanishing gradients.",
                            "source_pages": [2],
                        },
                        {
                            "name": "Multi-Head Attention",
                            "summary": "Projects queries, keys, and values into multiple subspaces in parallel.",
                            "source_pages": [3],
                        },
                    ]
                }
            )  # type: ignore[return-value]

        if response_model is QueryRewriteOutput:
            user_content = messages[-1]["content"]
            if "quantum gravity" in user_content.lower():
                return QueryRewriteOutput(
                    rewritten_query="quantum gravity black hole thermodynamics",
                    reasoning="unrelated topic",
                )  # type: ignore[return-value]
            return QueryRewriteOutput(
                rewritten_query="Scaled Dot-Product Attention sqrt d_k softmax",
                reasoning="focus on exact attention formula terms",
            )  # type: ignore[return-value]

        if response_model is RetrievalStepDecision:
            user_content = messages[-1]["content"]
            is_round_1 = "第 1 /" in user_content
            is_round_2 = "第 2 /" in user_content
            allow_web = "允许使用 `web_search`" in user_content

            if "quantum gravity" in user_content.lower():
                if is_round_1:
                    return RetrievalStepDecision(
                        action="vector_search",
                        query="quantum gravity black hole thermodynamics",
                        reasoning="search unrelated query via vector",
                    )  # type: ignore[return-value]
                if is_round_2 and allow_web:
                    return RetrievalStepDecision(
                        action="web_search",
                        query="quantum gravity background",
                        reasoning="local miss, try standalone web search",
                    )  # type: ignore[return-value]
                if is_round_2:
                    return RetrievalStepDecision(
                        action="text_search",
                        query="black hole entropy",
                        reasoning="verify exact lexical absence",
                    )  # type: ignore[return-value]
                return RetrievalStepDecision(
                    action="answer",
                    query="",
                    reasoning="done searching",
                )  # type: ignore[return-value]

            if is_round_1:
                return RetrievalStepDecision(
                    action="vector_search",
                    query="Scaled Dot-Product Attention softmax gradients",
                    reasoning="locate semantic explanation",
                )  # type: ignore[return-value]
            if is_round_2:
                return RetrievalStepDecision(
                    action="text_search",
                    query="sqrt(d_k)",
                    reasoning="verify exact symbol sqrt(d_k) in paper",
                )  # type: ignore[return-value]
            return RetrievalStepDecision(
                action="answer",
                query="",
                reasoning="vector + text evidence is sufficient",
            )  # type: ignore[return-value]

        if response_model is FeynmanEvaluation:
            self.recorded_eval_prompts.append(messages[-1]["content"])
            score = self.eval_scores[min(self._eval_call_idx, len(self.eval_scores) - 1)]
            self._eval_call_idx += 1
            if score < 80:
                return FeynmanEvaluation(
                    score=score,
                    is_mastered=True,  # Intentionally wrong; validator must fix to False
                    missing_points=["未提到除以 sqrt(d_k) 防止 softmax 梯度消失"],
                    correction=(
                        "你抓住了 Q 与 K 点积的核心，但漏掉了缩放因子 1/sqrt(d_k)，"
                        "原文指出它能避免点积过大导致 softmax 进入极小梯度区 [Page 2]。"
                    ),
                    follow_up_question="如果 d_k 很大且不除以 sqrt(d_k)，softmax 的梯度会发生什么变化？",
                )  # type: ignore[return-value]
            return FeynmanEvaluation(
                score=score,
                is_mastered=False,  # Intentionally wrong; validator must fix to True
                missing_points=[],
                correction="解释完整准确，正确说明了缩放因子 sqrt(d_k) 与 softmax 加权机制 [Page 2]。",
                follow_up_question=None,
            )  # type: ignore[return-value]

        raise AssertionError(f"Unexpected response_model: {response_model}")


def _create_sample_pdf(pdf_path: Path) -> Path:
    doc = pymupdf.open()
    pages = [
        (
            "Attention Is All You Need\n\n"
            "The Transformer is a sequence transduction model architecture based solely "
            "on attention mechanisms, dispensing with recurrence and convolutions entirely. "
            "It achieves superior quality while being more parallelizable and requiring "
            "significantly less time to train."
        ),
        (
            "3.2.1 Scaled Dot-Product Attention\n\n"
            "We compute the dot products of the query with all keys, divide each by "
            "sqrt(d_k), and apply a softmax function to obtain the weights on the values. "
            "For large values of d_k, the dot products grow large in magnitude, pushing "
            "the softmax function into regions where it has extremely small gradients."
        ),
        (
            "3.2.2 Multi-Head Attention\n\n"
            "Multi-head attention allows the model to jointly attend to information from "
            "different representation subspaces at different positions. Queries, keys, "
            "and values are linearly projected h times with different learned projections."
        ),
    ]
    for content in pages:
        page = doc.new_page()
        page.insert_text((72, 72), content, fontsize=11)
    doc.save(pdf_path)
    doc.close()
    return pdf_path


def test_extract_json_payload_handles_think_tags_and_fences() -> None:
    raw = (
        "<think>Let me analyze the schema carefully...</think>\n"
        "Here is your JSON:\n"
        "```json\n"
        '{"score": 85, "is_mastered": true, "missing_points": [], '
        '"correction": "Good [Page 1]", "follow_up_question": null}\n'
        "```\n"
        "Hope this helps!"
    )
    payload = extract_json_payload(raw)
    ev = FeynmanEvaluation.model_validate_json(payload)
    assert ev.score == 85
    assert ev.is_mastered is True


def test_feynman_evaluation_enforces_deterministic_mastery_rule() -> None:
    ev_low = FeynmanEvaluation(
        score=79,
        is_mastered=True,
        missing_points=["missing detail"],
        correction="Needs work [Page 2]",
    )
    assert ev_low.is_mastered is False

    ev_high = FeynmanEvaluation(
        score=80,
        is_mastered=False,
        missing_points=[],
        correction="Solid understanding [Page 2]",
    )
    assert ev_high.is_mastered is True


def test_llm_client_structured_retry_and_json_mode_fallback(tmp_path: Path) -> None:
    settings = Settings(DATA_DIR=tmp_path / "data", LLM_API_KEY="test-key")
    responses = iter(
        [
            BadRequestError(
                message="response_format json_object unsupported",
                response=httpx.Response(400, request=httpx.Request("POST", "https://example.test")),
                body={"error": {"message": "unsupported"}},
            ),
            "not valid json at all",
            '```json\n{"rewritten_query": "scaled dot product attention", "reasoning": "ok"}\n```',
        ]
    )

    class _DummyCompletions:
        def create(self, **kwargs):
            nxt = next(responses)
            if isinstance(nxt, Exception):
                raise nxt

            class _Msg:
                content = nxt

            class _Choice:
                message = _Msg()

            class _Resp:
                choices = [_Choice()]

            return _Resp()

    class _DummyChat:
        completions = _DummyCompletions()

    class _DummyOpenAI:
        chat = _DummyChat()

    client = LLMClient(settings=settings, client=_DummyOpenAI())  # type: ignore[arg-type]
    parsed = client.chat_structured(
        messages=[{"role": "user", "content": "rewrite this"}],
        response_model=QueryRewriteOutput,
        max_retries=3,
    )
    assert client._supports_json_object is False
    assert parsed.rewritten_query == "scaled dot product attention"


def test_scanned_pdf_detection(tmp_path: Path) -> None:
    empty_pdf = tmp_path / "scanned.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(empty_pdf)
    doc.close()

    settings = Settings(DATA_DIR=tmp_path / "data")
    rag = RAGEngine(settings=settings, embedder=DeterministicHashEmbedder())
    with pytest.raises(ScannedPDFError):
        rag.index_document(empty_pdf)


def test_end_to_end_core_flow_qa_and_feynman_loop(tmp_path: Path) -> None:
    pdf_path = _create_sample_pdf(tmp_path / "attention_mini.pdf")
    settings = Settings(
        DATA_DIR=tmp_path / "data",
        RETRIEVAL_MIN_SCORE=0.15,
    )
    rag = RAGEngine(settings=settings, embedder=DeterministicHashEmbedder())
    memory = MemoryStore(settings=settings)
    llm = FakeLLMClient(settings=settings)
    core = FeynmanAgentCore(
        settings=settings,
        llm_client=llm,
        rag_engine=rag,
        memory_store=memory,
    )

    # 1. Ingest document
    state = core.ingest_document(pdf_path)
    assert state.total_pages == 3
    assert len(state.concepts) == 3
    assert state.concepts[1].id == "concept_2"
    assert state.concepts[1].status == "unstarted"

    # Re-ingest should be idempotent and preserve doc_id
    state_again = core.ingest_document(pdf_path)
    assert state_again.doc_id == state.doc_id
    assert len(core.list_documents()) == 1

    # 2. QA Mode (autonomous multi-round vector + text retrieval grounded with [Page X])
    qa_resp = core.answer_question(
        state.doc_id,
        "Why does Scaled Dot-Product Attention divide by sqrt(d_k)?",
    )
    assert qa_resp.mode == "qa"
    assert "[Page 2]" in qa_resp.answer
    assert len(qa_resp.citations) > 0
    assert any(c.page == 2 for c in qa_resp.citations)
    assert any("[vector_search]" in log for log in qa_resp.tool_logs)
    assert any("[text_search]" in log for log in qa_resp.tool_logs)
    assert any("自主决策：证据已充分" in log for log in qa_resp.tool_logs)

    # Direct lexical & hybrid search verification
    lex_hits = core.search_document(state.doc_id, "sqrt(d_k)", mode="text")
    assert lex_hits and lex_hits[0].page == 2
    hyb_hits = core.search_document(state.doc_id, "Multi-Head Attention subspaces", mode="hybrid")
    assert hyb_hits and any(h.page == 3 for h in hyb_hits)

    # 3. QA Mode gating rejection for unrelated question
    high_gate_settings = Settings(
        DATA_DIR=tmp_path / "data",
        RETRIEVAL_MIN_SCORE=0.95,
    )
    core.settings = high_gate_settings
    rejected = core.answer_question(
        state.doc_id,
        "Explain quantum gravity in black hole thermodynamics",
    )
    assert "文档中未提及" in rejected.answer
    assert rejected.citations == []
    assert any("[text_search]" in log for log in rejected.tool_logs)
    core.settings = settings

    # 4. Feynman Mode — Attempt 1 (struggling)
    feynman_1 = core.evaluate_feynman(
        state.doc_id,
        "concept_2",
        "It multiplies Q and K to get attention weights.",
    )
    assert feynman_1.mode == "feynman"
    assert feynman_1.evaluation is not None
    assert feynman_1.evaluation.score == 65
    assert feynman_1.evaluation.is_mastered is False
    assert "[Page 2]" in feynman_1.evaluation.correction

    persisted_1 = core.get_learning_state(state.doc_id)
    concept_2_after_1 = persisted_1.concepts[1]
    assert concept_2_after_1.status == "struggling"
    assert len(concept_2_after_1.misconceptions) == 1

    # 5. Feynman Mode — Attempt 2 (mastered, must carry Attempt 1 history in prompt!)
    feynman_2 = core.evaluate_feynman(
        state.doc_id,
        "concept_2",
        "It divides by sqrt(d_k) before softmax so gradients do not vanish.",
    )
    assert feynman_2.evaluation is not None
    assert feynman_2.evaluation.score == 90
    assert feynman_2.evaluation.is_mastered is True
    assert len(llm.recorded_eval_prompts) == 2
    assert "It multiplies Q and K to get attention weights." in llm.recorded_eval_prompts[1]
    assert "如果 d_k 很大且不除以 sqrt(d_k)" in llm.recorded_eval_prompts[1]
    # Anti-anchoring: past numeric score must NOT be fed back into the grading prompt
    assert "65/100" not in llm.recorded_eval_prompts[1]
    # Strict concept boundary: sibling concepts must be explicitly marked out-of-scope
    assert "concept_1: Transformer Architecture" in llm.recorded_eval_prompts[1]
    assert "concept_3: Multi-Head Attention" in llm.recorded_eval_prompts[1]
    assert any("前 1 轮费曼对话上下文" in log for log in feynman_2.tool_logs)

    persisted_2 = core.get_learning_state(state.doc_id)
    assert persisted_2.concepts[1].status == "mastered"
    assert persisted_2.concepts[1].misconceptions == []
    assert len(persisted_2.concepts[1].feynman_history) == 2

    # 6. Reset concept history for fresh closed-book retell
    reset_node = core.reset_feynman_concept(state.doc_id, "concept_2")
    assert reset_node.status == "unstarted"
    assert reset_node.feynman_history == []
    assert reset_node.misconceptions == []

    # 7. Switch study profile without re-embedding (isolated progress per profile)
    skim_state = core.switch_document_profile(state.doc_id, "paper_skim")
    assert skim_state.study_profile == "paper_skim"
    assert skim_state.doc_type == "paper"
    assert len(skim_state.concepts) == 3
    assert "论文·粗读模式" in llm.recorded_outline_prompts[-1]
    assert set(core.list_document_profiles(state.doc_id)) == {"paper_review", "paper_skim"}

    # Switching again to an already-generated profile should reuse without calling LLM
    outline_calls_before = len(llm.recorded_outline_prompts)
    skim_again = core.switch_document_profile(state.doc_id, "paper_skim")
    assert skim_again.study_profile == "paper_skim"
    assert len(llm.recorded_outline_prompts) == outline_calls_before


def test_all_six_study_profiles_and_legacy_session_compatibility(tmp_path: Path) -> None:
    from feynman_agent.profiles import list_profiles

    all_profiles = list_profiles()
    assert len(all_profiles) == 6
    assert {p.id for p in list_profiles("paper")} == {
        "paper_skim",
        "paper_review",
        "paper_reproduce",
    }
    assert {p.id for p in list_profiles("tutorial")} == {
        "tutorial_intuition",
        "tutorial_rigor",
        "tutorial_practice",
    }
    for spec in list_profiles("paper"):
        assert "防抠字眼" in spec.feynman_rubric

    # Legacy v0.1 JSON without study_profile / feynman_history should load seamlessly
    settings = Settings(DATA_DIR=tmp_path / "data")
    store = MemoryStore(settings=settings)
    legacy_file = settings.sessions_dir / "abc123def456.json"
    legacy_file.write_text(
        '{"doc_id":"abc123def456","filename":"legacy.pdf","total_pages":5,'
        '"concepts":[{"id":"concept_1","name":"Test","summary":"Def","source_pages":[1]}]}',
        encoding="utf-8",
    )
    loaded = store.load_document_state("abc123def456")
    assert loaded is not None
    assert loaded.study_profile == "paper_review"
    assert loaded.concepts[0].feynman_history == []


def test_adapters_do_not_import_openai_or_chromadb() -> None:
    """Enforce architecture rule: adapters/ must strictly talk to agent_core only."""
    adapters_dir = Path(__file__).resolve().parents[1] / "src" / "feynman_agent" / "adapters"
    forbidden = {"openai", "chromadb"}
    for py_file in adapters_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    assert root_mod not in forbidden, f"{py_file.name} imports {root_mod}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                assert root_mod not in forbidden, f"{py_file.name} imports {root_mod}"


def test_mcp_server_registers_all_expected_tools() -> None:
    from feynman_agent.adapters import mcp_server

    expected = {
        "ingest_document",
        "list_documents",
        "get_learning_state",
        "search_document",
        "submit_feynman_explanation",
        "switch_document_profile",
        "reset_feynman_concept",
    }
    # Support both fastmcp v1/v2 tool manager structures
    tool_manager = getattr(mcp_server.mcp, "_tool_manager", None)
    if tool_manager is not None and hasattr(tool_manager, "_tools"):
        registered = set(tool_manager._tools.keys())
    else:
        import asyncio

        tools = asyncio.run(mcp_server.mcp.list_tools())
        registered = {t.name for t in tools}

    assert expected.issubset(registered), f"Missing MCP tools: {expected - registered}"
    assert "web_search" not in registered, "MCP mode must defer web search to the host Harness"
    assert mcp_server._get_core().runtime_mode == "mcp"


def test_web_search_standalone_works_and_mcp_mode_defers_to_host(tmp_path: Path) -> None:
    pdf_path = _create_sample_pdf(tmp_path / "web_test.pdf")
    settings = Settings(
        DATA_DIR=tmp_path / "data",
        RETRIEVAL_MIN_SCORE=0.95,  # Force local miss to test web fallback cleanly
    )
    rag = RAGEngine(settings=settings, embedder=DeterministicHashEmbedder())
    memory = MemoryStore(settings=settings)
    llm = FakeLLMClient(settings=settings)

    class _FakeWebSearcher:
        def __init__(self) -> None:
            self.calls = 0

        def search(self, query: str, *, max_results: int = 4, doc_type: str = "paper"):
            self.calls += 1
            return [
                WebSearchResult(
                    title="[arXiv] Background Paper on Residual Connections",
                    url="https://arxiv.org/abs/1512.03385",
                    snippet="Deep residual learning eases training of substantially deeper networks.",
                    source="arxiv",
                )
            ]

    fake_web = _FakeWebSearcher()

    # 1. Standalone mode: uses built-in web search in both QA and Feynman when enabled
    standalone_core = FeynmanAgentCore(
        settings=settings,
        llm_client=llm,
        rag_engine=rag,
        memory_store=memory,
        web_searcher=fake_web,
        runtime_mode="standalone",
    )
    state = standalone_core.ingest_document(pdf_path)
    resp_standalone = standalone_core.answer_question(
        state.doc_id,
        "Explain quantum gravity background",
        use_web_search=True,
    )
    assert fake_web.calls == 1
    assert len(resp_standalone.web_citations) == 1
    assert resp_standalone.web_citations[0].source == "arxiv"
    assert any("[web_search]" in log for log in resp_standalone.tool_logs)

    feynman_standalone = standalone_core.evaluate_feynman(
        state.doc_id,
        "concept_2",
        "Scaled dot-product divides by sqrt(d_k) before softmax.",
        use_web_search=True,
    )
    assert fake_web.calls == 2
    assert len(feynman_standalone.web_citations) == 1

    # 2. MCP mode: must NEVER invoke internal web search (defers to Host Harness)
    mcp_core = FeynmanAgentCore(
        settings=settings,
        llm_client=llm,
        rag_engine=rag,
        memory_store=memory,
        web_searcher=fake_web,
        runtime_mode="mcp",
    )
    assert mcp_core.search_web("residual connections") == []
    resp_mcp = mcp_core.answer_question(
        state.doc_id,
        "Explain quantum gravity background",
        use_web_search=True,
    )
    feynman_mcp = mcp_core.evaluate_feynman(
        state.doc_id,
        "concept_2",
        "Scaled dot-product divides by sqrt(d_k) before softmax.",
        use_web_search=True,
    )
    assert fake_web.calls == 2  # Still 2 — never called in MCP mode!
    assert resp_mcp.web_citations == []
    assert feynman_mcp.web_citations == []
    assert "文档中未提及" in resp_mcp.answer
    assert any("MCP 宿主模式" in log for log in resp_mcp.tool_logs)
    assert any("MCP 宿主模式" in log for log in feynman_mcp.tool_logs)


def test_mcp_stdio_handshake_and_list_documents(tmp_path: Path) -> None:
    """Spawn real FastMCP stdio server and verify clean JSON-RPC handshake & tool call."""
    import asyncio
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def _run() -> tuple[set[str], bool]:
        env = dict(os.environ)
        env["DATA_DIR"] = str(tmp_path / "mcp_data")
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "feynman_agent.adapters.mcp_server"],
            env=env,
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                names = {t.name for t in tools_resp.tools}
                call_resp = await session.call_tool("list_documents", {})
                is_err = (
                    call_resp.is_error
                    if hasattr(call_resp, "is_error")
                    else call_resp.isError
                )
                return names, bool(is_err)

    tool_names, is_error = asyncio.run(_run())
    assert not is_error
    assert {
        "ingest_document",
        "list_documents",
        "get_learning_state",
        "search_document",
        "submit_feynman_explanation",
    }.issubset(tool_names)


def test_streamlit_app_smoke_render() -> None:
    """Verify Streamlit thin-shell UI boots cleanly and isolates QA vs Feynman histories."""
    from streamlit.testing.v1 import AppTest

    from feynman_agent.adapters.app_streamlit import _chat_history_key

    qa_key = _chat_history_key("doc1", "paper_review", "qa", "concept_1")
    feynman_c1_key = _chat_history_key("doc1", "paper_review", "feynman", "concept_1")
    feynman_c2_key = _chat_history_key("doc1", "paper_review", "feynman", "concept_2")
    assert qa_key != feynman_c1_key
    assert feynman_c1_key != feynman_c2_key
    assert qa_key == _chat_history_key("doc1", "paper_review", "qa", "concept_2")

    app_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "feynman_agent"
        / "adapters"
        / "app_streamlit.py"
    )
    at = AppTest.from_file(str(app_path), default_timeout=15)
    at.run()
    assert not at.exception, f"Streamlit app raised exception: {at.exception}"


def test_local_fastembed_model_autodiscovery(tmp_path: Path) -> None:
    from feynman_agent.rag_engine import FastEmbedProvider

    model_dir = tmp_path / "models" / "paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
    model_dir.mkdir(parents=True)
    (model_dir / "model_optimized.onnx").write_bytes(b"fake-onnx")

    provider = FastEmbedProvider(
        model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        models_dir=tmp_path / "models",
    )
    assert provider._resolve_local_model_dir() == model_dir


def test_encrypted_config_store_dpapi_and_passphrase_roundtrip(tmp_path: Path) -> None:
    from feynman_agent.config import reload_settings, save_encrypted_settings
    from feynman_agent.secret_store import (
        EncryptedConfigStore,
        PassphraseRequiredError,
        SecretStoreError,
        mask_secret,
    )

    secret_val = "sk-demo-super-secret-value-987654"
    store_path = tmp_path / "data" / "secrets.enc.json"
    store = EncryptedConfigStore(store_path)

    # 1. Default OS-bound encryption (Windows DPAPI + Fernet)
    mode = store.save(
        {
            "llm_base_url": "https://api.example.test/v1",
            "llm_model": "demo-model",
            "llm_api_key": secret_val,
        }
    )
    assert mode in {"dpapi_fernet", "local_key_fernet"}
    raw_disk = store_path.read_text(encoding="utf-8")
    assert secret_val not in raw_disk
    assert "api.example.test" not in raw_disk
    loaded = store.load()
    assert loaded["llm_api_key"] == secret_val
    assert mask_secret(secret_val) == "sk-d••••7654"

    # Settings hydration from encrypted store without any .env file
    hydrated = reload_settings(DATA_DIR=tmp_path / "data")
    assert hydrated.llm_api_key == secret_val
    assert hydrated.llm_model == "demo-model"

    # 2. Custom passphrase encryption (PBKDF2-HMAC-SHA256 + Fernet)
    pass_store = EncryptedConfigStore(tmp_path / "data2" / "secrets.enc.json")
    pass_mode = pass_store.save({"llm_api_key": secret_val}, passphrase="my-strong-pass")
    assert pass_mode == "passphrase_fernet"
    assert secret_val not in pass_store.store_path.read_text(encoding="utf-8")

    with pytest.raises(PassphraseRequiredError):
        pass_store.load()
    with pytest.raises(SecretStoreError):
        pass_store.load(passphrase="wrong-pass")
    assert pass_store.load(passphrase="my-strong-pass")["llm_api_key"] == secret_val

    # 3. save_encrypted_settings helper updates cleanly without losing untouched fields
    save_encrypted_settings({"llm_model": "updated-model"}, data_dir=tmp_path / "data")
    reloaded = reload_settings(DATA_DIR=tmp_path / "data")
    assert reloaded.llm_model == "updated-model"
    assert reloaded.llm_api_key == secret_val


def test_portable_feynman_home_and_launcher_port(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from feynman_agent.config import detect_home_dir, reload_settings
    from feynman_agent.launcher import find_available_port

    portable_root = tmp_path / "PortableBundle"
    portable_root.mkdir()
    monkeypatch.setenv("FEYNMAN_HOME", str(portable_root))

    assert detect_home_dir() == portable_root.resolve()
    settings = reload_settings()
    assert settings.data_dir == (portable_root / "data").resolve()
    assert settings.models_dir == (portable_root / "models").resolve()

    port = find_available_port(18501, max_tries=10)
    assert 18501 <= port < 18511


@pytest.mark.live
def test_live_llm_structured_output() -> None:
    from feynman_agent.config import reload_settings

    settings = reload_settings()
    if not settings.llm_api_key or settings.llm_api_key == "sk-your-api-key":
        pytest.skip("LLM_API_KEY not configured for live test.")
    client = LLMClient(settings=settings)
    result = client.chat_structured(
        messages=[
            {"role": "system", "content": "Rewrite the user query for vector search."},
            {"role": "user", "content": "Transformer 为什么要除以根号 dk？"},
        ],
        response_model=QueryRewriteOutput,
    )
    assert result.rewritten_query.strip()
