"""Headless deterministic state machine for Feynman Agent (QA + multi-turn Feynman loop)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Literal, Optional, Tuple

from feynman_agent.config import Settings, get_settings
from feynman_agent.llm_client import LLMClient
from feynman_agent.memory_store import MemoryStore
from feynman_agent.profiles import (
    DEFAULT_PROFILE,
    DocumentType,
    StudyProfileId,
    StudyProfileSpec,
    get_profile_spec,
)
from feynman_agent.prompts import (
    CONCEPT_EXTRACTION_SYSTEM,
    FEYNMAN_EVAL_SYSTEM,
    QA_ANSWER_SYSTEM,
    QUERY_REWRITE_SYSTEM,
    RETRIEVAL_PLANNER_SYSTEM,
    build_concept_extraction_prompt,
    build_feynman_eval_prompt,
    build_qa_answer_prompt,
    build_query_rewrite_prompt,
    build_retrieval_planner_prompt,
)
from feynman_agent.rag_engine import RAGEngine, SearchMode, extract_pdf_pages
from feynman_agent.schemas import (
    AgentResponse,
    ConceptNode,
    ConceptOutlineOutput,
    DocumentState,
    FeynmanEvaluation,
    FeynmanTurn,
    QueryRewriteOutput,
    RetrievalStepDecision,
    RetrievedChunk,
    WebSearchResult,
)
from feynman_agent.web_search import WebSearchClient, WebSearcher

logger = logging.getLogger(__name__)

LogCallback = Callable[[str], None]
RuntimeMode = Literal["standalone", "mcp"]


def sample_document_pages(
    pages: List[Tuple[int, str]],
    *,
    max_chars: int = 24000,
) -> str:
    """Build a page-marked text sample within token budget for outline extraction."""
    formatted_pages = [
        f"--- [Page {page_num}] ---\n{text}"
        for page_num, text in pages
        if text.strip()
    ]
    full_text = "\n\n".join(formatted_pages)
    if len(full_text) <= max_chars:
        return full_text

    selected_indices: List[int] = list(range(min(4, len(formatted_pages))))
    remaining = list(range(len(selected_indices), len(formatted_pages)))
    if remaining:
        target_extra = min(8, len(remaining))
        step = max(1, len(remaining) // target_extra)
        for idx in remaining[::step]:
            if idx not in selected_indices:
                selected_indices.append(idx)
        if remaining[-1] not in selected_indices:
            selected_indices.append(remaining[-1])

    selected_indices.sort()
    parts: List[str] = []
    consumed = 0
    for idx in selected_indices:
        block = formatted_pages[idx]
        budget = max_chars - consumed
        if budget <= 200:
            break
        if len(block) > budget:
            block = block[:budget] + "\n...[截断]"
        parts.append(block)
        consumed += len(block) + 2

    return "\n\n".join(parts)


class FeynmanAgentCore:
    """Headless orchestrator powering CLI, MCP Server, and Streamlit UI."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        llm_client: Optional[LLMClient] = None,
        rag_engine: Optional[RAGEngine] = None,
        memory_store: Optional[MemoryStore] = None,
        web_searcher: Optional[WebSearcher] = None,
        runtime_mode: RuntimeMode = "standalone",
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_data_dirs()
        self.runtime_mode: RuntimeMode = runtime_mode
        self.llm = llm_client or LLMClient(self.settings)
        self.rag = rag_engine or RAGEngine(self.settings)
        self.memory = memory_store or MemoryStore(self.settings)
        self.web_search: Optional[WebSearcher] = (
            None
            if runtime_mode == "mcp"
            else (web_searcher or WebSearchClient(self.settings))
        )

    @staticmethod
    def _emit_log(
        logs: List[str],
        message: str,
        on_log: Optional[LogCallback] = None,
    ) -> None:
        logs.append(message)
        logger.info("%s", message)
        if on_log is not None:
            on_log(message)

    def _extract_concepts(
        self,
        *,
        filename: str,
        total_pages: int,
        pages: List[Tuple[int, str]],
        profile_spec: StudyProfileSpec,
    ) -> List[ConceptNode]:
        sampled_text = sample_document_pages(pages)
        outline = self.llm.chat_structured(
            messages=[
                {"role": "system", "content": CONCEPT_EXTRACTION_SYSTEM},
                {
                    "role": "user",
                    "content": build_concept_extraction_prompt(
                        filename=filename,
                        total_pages=total_pages,
                        sampled_text=sampled_text,
                        profile_spec=profile_spec,
                    ),
                },
            ],
            response_model=ConceptOutlineOutput,
        )
        concepts: List[ConceptNode] = []
        for idx, item in enumerate(outline.concepts, start=1):
            valid_pages = sorted(
                {
                    p
                    for p in item.source_pages
                    if isinstance(p, int) and 1 <= p <= total_pages
                }
            )
            if not valid_pages:
                valid_pages = [1]
            concepts.append(
                ConceptNode(
                    id=f"concept_{idx}",
                    name=item.name.strip(),
                    summary=item.summary.strip(),
                    source_pages=valid_pages,
                    status="unstarted",
                    misconceptions=[],
                    feynman_history=[],
                )
            )
        return concepts

    def ingest_document(
        self,
        file_path: str | Path,
        *,
        profile: StudyProfileId = DEFAULT_PROFILE,
        force: bool = False,
        skip_outline: bool = False,
        on_log: Optional[LogCallback] = None,
    ) -> DocumentState:
        """Parse PDF, build Chroma index, extract profile-tailored concepts, and persist."""
        logs: List[str] = []
        spec = get_profile_spec(profile)
        path = Path(file_path).resolve()
        self._emit_log(logs, f"开始摄取文档：{path.name}（学习模式：{spec.label}）", on_log)

        ingested = self.rag.index_document(
            path,
            force=force,
            on_log=lambda msg: self._emit_log(logs, msg, on_log),
        )

        existing_state = self.memory.load_document_state(ingested.doc_id, profile=spec.id)
        if existing_state is not None and not force:
            if existing_state.concepts or skip_outline:
                self._emit_log(
                    logs,
                    f"检测到已有【{spec.label}】学习进度 ({ingested.doc_id})，"
                    f"保留 {len(existing_state.concepts)} 个知识点记录。",
                    on_log,
                )
                return existing_state

        concepts: List[ConceptNode] = []
        if not skip_outline:
            self._emit_log(
                logs,
                f"正在按【{spec.label}】策略采样全文并提炼 5-8 个核心知识点大纲...",
                on_log,
            )
            concepts = self._extract_concepts(
                filename=ingested.filename,
                total_pages=ingested.total_pages,
                pages=ingested.pages,
                profile_spec=spec,
            )
            self._emit_log(logs, f"已提炼 {len(concepts)} 个核心知识点。", on_log)
        else:
            self._emit_log(logs, "已跳过 LLM 大纲提取（skip_outline=True）。", on_log)

        state = DocumentState(
            doc_id=ingested.doc_id,
            filename=ingested.filename,
            total_pages=ingested.total_pages,
            doc_type=spec.doc_type,
            study_profile=spec.id,
            source_path=str(path),
            concepts=concepts,
        )
        self.memory.save_document_state(state)
        self._emit_log(logs, f"文档状态已持久化：{state.doc_id} ({spec.id})", on_log)
        return state

    def switch_document_profile(
        self,
        doc_id: str,
        profile: StudyProfileId,
        *,
        force: bool = False,
        on_log: Optional[LogCallback] = None,
    ) -> DocumentState:
        """Switch an already-ingested document to another StudyProfile without re-embedding."""
        logs: List[str] = []
        spec = get_profile_spec(profile)

        existing_target = self.memory.load_document_state(doc_id, profile=spec.id)
        if existing_target is not None and existing_target.concepts and not force:
            self._emit_log(
                logs,
                f"已加载《{existing_target.filename}》在【{spec.label}】模式下的已有进度。",
                on_log,
            )
            return existing_target

        base_state = self.memory.load_document_state(doc_id)
        if base_state is None:
            raise KeyError(f"Document {doc_id!r} not found. Please ingest it first.")

        self._emit_log(
            logs,
            f"正在复用向量索引，为《{base_state.filename}》生成【{spec.label}】模式专属大纲...",
            on_log,
        )

        pages: List[Tuple[int, str]]
        if base_state.source_path and Path(base_state.source_path).exists():
            pages = extract_pdf_pages(Path(base_state.source_path))
        else:
            pages = self.rag.get_document_pages(doc_id)

        concepts = self._extract_concepts(
            filename=base_state.filename,
            total_pages=base_state.total_pages,
            pages=pages,
            profile_spec=spec,
        )
        new_state = DocumentState(
            doc_id=base_state.doc_id,
            filename=base_state.filename,
            total_pages=base_state.total_pages,
            doc_type=spec.doc_type,
            study_profile=spec.id,
            source_path=base_state.source_path,
            concepts=concepts,
        )
        self.memory.save_document_state(new_state)
        self._emit_log(
            logs,
            f"【{spec.label}】大纲生成完成（共 {len(concepts)} 个知识点），已独立持久化。",
            on_log,
        )
        return new_state

    def list_documents(self) -> List[DocumentState]:
        """List all ingested (document, study_profile) states."""
        return self.memory.list_documents()

    def list_document_profiles(self, doc_id: str) -> List[StudyProfileId]:
        """List all study profiles already initialized for `doc_id`."""
        return self.memory.list_document_profiles(doc_id)

    def get_learning_state(
        self,
        doc_id: str,
        *,
        profile: Optional[StudyProfileId] = None,
    ) -> DocumentState:
        """Retrieve persisted learning state for a document (optionally under a profile)."""
        state = self.memory.load_document_state(doc_id, profile=profile)
        if state is None:
            raise KeyError(
                f"Document {doc_id!r} (profile={profile!r}) not found. "
                "Use ingest_document() or switch_document_profile() first."
            )
        return state

    def search_document(
        self,
        doc_id: str,
        query: str,
        top_k: Optional[int] = None,
        *,
        mode: SearchMode = "hybrid",
    ) -> List[RetrievedChunk]:
        """Search document via vector, lexical text, or hybrid RRF fusion."""
        if mode == "vector":
            return self.rag.search(doc_id, query, top_k=top_k)
        if mode == "text":
            return self.rag.lexical_search(doc_id, query, top_k=top_k)
        return self.rag.hybrid_search(doc_id, query, top_k=top_k)

    def search_web(
        self,
        query: str,
        *,
        max_results: Optional[int] = None,
        doc_type: DocumentType = "paper",
    ) -> List[WebSearchResult]:
        """Run standalone web search; strictly disabled in MCP mode (host handles web)."""
        if self.runtime_mode == "mcp" or self.web_search is None:
            logger.info(
                "Internal web search skipped in MCP runtime mode; deferring to host Harness."
            )
            return []
        return self.web_search.search(
            query,
            max_results=max_results or self.settings.web_search_max_results,
            doc_type=doc_type,
        )

    def _rewrite_query(
        self,
        state: DocumentState,
        question: str,
        *,
        attempt: int = 1,
        previous_query: str = "",
    ) -> QueryRewriteOutput:
        concept_names = [c.name for c in state.concepts]
        try:
            result = self.llm.chat_structured(
                messages=[
                    {"role": "system", "content": QUERY_REWRITE_SYSTEM},
                    {
                        "role": "user",
                        "content": build_query_rewrite_prompt(
                            filename=state.filename,
                            concept_names=concept_names,
                            question=question,
                            attempt=attempt,
                            previous_query=previous_query,
                        ),
                    },
                ],
                response_model=QueryRewriteOutput,
                temperature=0.1,
            )
            if result.rewritten_query.strip():
                return result
        except Exception as exc:
            logger.warning("Query rewrite failed (attempt %d): %s", attempt, exc)
        return QueryRewriteOutput(rewritten_query=question, reasoning="fallback")

    def _plan_retrieval_step(
        self,
        *,
        state: DocumentState,
        spec: StudyProfileSpec,
        question: str,
        round_num: int,
        max_rounds: int,
        past_steps: List[str],
        evidence_chunks: List[RetrievedChunk],
        web_results: List[WebSearchResult],
        allow_web_search: bool,
    ) -> RetrievalStepDecision:
        concept_names = [c.name for c in state.concepts]
        try:
            return self.llm.chat_structured(
                messages=[
                    {"role": "system", "content": RETRIEVAL_PLANNER_SYSTEM},
                    {
                        "role": "user",
                        "content": build_retrieval_planner_prompt(
                            filename=state.filename,
                            concept_names=concept_names,
                            question=question,
                            profile_spec=spec,
                            round_num=round_num,
                            max_rounds=max_rounds,
                            past_steps=past_steps,
                            evidence_chunks=evidence_chunks,
                            web_results=web_results,
                            allow_web_search=allow_web_search,
                        ),
                    },
                ],
                response_model=RetrievalStepDecision,
                temperature=0.1,
            )
        except Exception as exc:
            logger.warning("Retrieval planner failed on round %d: %s", round_num, exc)
            if round_num == 1:
                return RetrievalStepDecision(
                    action="hybrid_search",
                    query=question,
                    reasoning="fallback to hybrid search",
                )
            return RetrievalStepDecision(
                action="answer",
                query="",
                reasoning="planner fallback to answer",
            )

    def answer_question(
        self,
        doc_id: str,
        question: str,
        *,
        profile: Optional[StudyProfileId] = None,
        top_k: Optional[int] = None,
        use_web_search: Optional[bool] = None,
        max_rounds: int = 3,
        on_log: Optional[LogCallback] = None,
    ) -> AgentResponse:
        """Run bounded autonomous multi-round retrieval (vector + text + hybrid + optional web)."""
        logs: List[str] = []
        state = self.get_learning_state(doc_id, profile=profile)
        spec = get_profile_spec(state.study_profile)
        k = top_k or self.settings.retrieval_top_k
        min_score = self.settings.retrieval_min_score
        rounds = max(1, min(4, max_rounds))
        effective_web = (
            self.settings.web_search_enabled
            if use_web_search is None
            else use_web_search
        )

        allow_web = False
        if effective_web:
            if self.runtime_mode == "mcp" or self.web_search is None:
                self._emit_log(
                    logs,
                    "检测到当前为 MCP 宿主模式，已禁用内置联网搜索（外部背景由宿主 Agent 自身联网工具负责）。",
                    on_log,
                )
            else:
                allow_web = True

        self._emit_log(
            logs,
            f"进入多轮自主检索模式（{spec.label}，上限 {rounds} 轮，支持向量 + 文字 + 混合检索）...",
            on_log,
        )

        evidence_pool: dict[str, RetrievedChunk] = {}
        web_pool: dict[str, WebSearchResult] = {}
        past_steps: List[str] = []
        executed_keys: set[Tuple[str, str]] = set()
        last_query = question

        for round_num in range(1, rounds + 1):
            current_evidence = sorted(
                evidence_pool.values(),
                key=lambda c: c.score,
                reverse=True,
            )
            current_web = list(web_pool.values())
            decision = self._plan_retrieval_step(
                state=state,
                spec=spec,
                question=question,
                round_num=round_num,
                max_rounds=rounds,
                past_steps=past_steps,
                evidence_chunks=current_evidence,
                web_results=current_web,
                allow_web_search=allow_web,
            )

            action = decision.action
            query = decision.query.strip() or question
            reason = decision.reasoning.strip()

            # Guardrail 1: Round 1 must execute at least one retrieval
            if round_num == 1 and action == "answer":
                action = "hybrid_search"
                query = question
                reason = reason or "首轮默认执行向量+文字混合检索"

            # Guardrail 2: Strictly enforce MCP / disabled web search boundary
            if action == "web_search" and not allow_web:
                if round_num == 1:
                    self._emit_log(
                        logs,
                        "当前模式未开启或禁止内置联网，自动切换为本地混合检索。",
                        on_log,
                    )
                    action = "hybrid_search"
                else:
                    self._emit_log(
                        logs,
                        f"第 {round_num} 轮跳过内置联网动作（MCP/未启用），进入生成阶段。",
                        on_log,
                    )
                    break

            if action == "answer":
                self._emit_log(
                    logs,
                    f"第 {round_num} 轮自主决策：证据已充分（{reason or '可覆盖用户问题'}），进入溯源生成。",
                    on_log,
                )
                break

            dedup_key = (action, query.lower())
            if dedup_key in executed_keys:
                self._emit_log(
                    logs,
                    f"第 {round_num} 轮检测到重复检索 [{action}] `{query}`，提前结束检索。",
                    on_log,
                )
                break
            executed_keys.add(dedup_key)
            last_query = query

            reason_suffix = f"（理由：{reason}）" if reason else ""
            if action == "web_search":
                self._emit_log(
                    logs,
                    f"第 {round_num} 轮自主检索 [web_search]：`{query}`{reason_suffix}",
                    on_log,
                )
                hits = self.search_web(query, doc_type=state.doc_type)
                added = 0
                for item in hits:
                    if item.url and item.url not in web_pool:
                        web_pool[item.url] = item
                        added += 1
                sources = sorted({r.source for r in hits})
                step_summary = (
                    f"第 {round_num} 轮 [web_search] `{query}` -> 召回 {len(hits)} 条"
                    + (f"（来源：{', '.join(sources)}）" if sources else "（无可用结果）")
                )
                past_steps.append(step_summary)
                self._emit_log(
                    logs,
                    f"→ 外部联网召回 {len(hits)} 条（新增 {added} 条，累计 {len(web_pool)} 条）。",
                    on_log,
                )
                continue

            mode_map: dict[str, SearchMode] = {
                "vector_search": "vector",
                "text_search": "text",
                "hybrid_search": "hybrid",
            }
            search_mode = mode_map.get(action, "hybrid")
            self._emit_log(
                logs,
                f"第 {round_num} 轮自主检索 [{action}]：`{query}`{reason_suffix}",
                on_log,
            )
            hits = self.search_document(doc_id, query, top_k=k, mode=search_mode)
            added = 0
            for chunk in hits:
                ckey = f"{chunk.page}:{chunk.text[:160]}"
                if ckey not in evidence_pool:
                    evidence_pool[ckey] = chunk
                    added += 1
                elif chunk.score > evidence_pool[ckey].score:
                    evidence_pool[ckey] = chunk

            round_best = hits[0].score if hits else 0.0
            pages_str = sorted({c.page for c in hits})
            step_summary = (
                f"第 {round_num} 轮 [{action}] `{query}` -> 召回 {len(hits)} 条"
                f"（页码 {pages_str}，最高相关性 {round_best:.2f}）"
            )
            past_steps.append(step_summary)
            self._emit_log(
                logs,
                f"→ 召回 {len(hits)} 条片段（新增 {added} 条，累计 {len(evidence_pool)} 条，本轮最高相关性 {round_best:.2f}）。",
                on_log,
            )

        ranked_chunks = sorted(
            evidence_pool.values(),
            key=lambda c: c.score,
            reverse=True,
        )
        best_score = ranked_chunks[0].score if ranked_chunks else 0.0
        local_passed = bool(ranked_chunks) and best_score >= min_score
        usable_chunks = ranked_chunks[: max(6, k + 2)] if local_passed else []

        # Automatic standalone web fallback if user enabled web toggle and local PDF missed
        if allow_web and not local_passed and not web_pool:
            self._emit_log(
                logs,
                f"本地多轮检索最高相关性 {best_score:.2f} < {min_score:.2f}，自动触发独立模式联网补充：`{last_query}`...",
                on_log,
            )
            for item in self.search_web(last_query, doc_type=state.doc_type):
                if item.url and item.url not in web_pool:
                    web_pool[item.url] = item

        web_results = list(web_pool.values())
        if not usable_chunks and not web_results:
            self._emit_log(
                logs,
                f"多轮检索后最高相关性 {best_score:.2f} < 阈值 {min_score:.2f} 且无联网补充，触发防幻觉拒答。",
                on_log,
            )
            return AgentResponse(
                answer=(
                    "文档中未提及与您问题高度相关的内容（多轮检索最高相关性 "
                    f"{best_score:.2f} < 阈值 {min_score:.2f}）。"
                    "请尝试使用文档中的具体术语提问，或确认该内容是否属于当前 PDF。"
                ),
                mode="qa",
                evaluation=None,
                citations=[],
                web_citations=[],
                tool_logs=logs,
            )

        # Grounded Generation with strict [Page X] vs [Web] attribution
        pages_hit = sorted({c.page for c in usable_chunks})
        if usable_chunks and web_results:
            gen_msg = (
                f"正在综合第 {pages_hit} 页共 {len(usable_chunks)} 条原文与 {len(web_results)} 条联网资料，"
                f"按【{spec.label}】风格生成分区溯源回答..."
            )
        elif usable_chunks:
            gen_msg = (
                f"正在基于第 {pages_hit} 页共 {len(usable_chunks)} 条原文片段按【{spec.label}】风格生成溯源回答..."
            )
        else:
            gen_msg = (
                f"本地文档未直接提及，正在基于 {len(web_results)} 条联网资料生成背景补充回答..."
            )
        self._emit_log(logs, gen_msg, on_log)

        answer = self.llm.chat_text(
            messages=[
                {"role": "system", "content": QA_ANSWER_SYSTEM},
                {
                    "role": "user",
                    "content": build_qa_answer_prompt(
                        filename=state.filename,
                        question=question,
                        chunks=usable_chunks,
                        profile_spec=spec,
                        web_results=web_results,
                    ),
                },
            ]
        )
        self._emit_log(logs, "溯源回答生成完成。", on_log)

        return AgentResponse(
            answer=answer,
            mode="qa",
            evaluation=None,
            citations=usable_chunks,
            web_citations=web_results,
            tool_logs=logs,
        )

    def evaluate_feynman(
        self,
        doc_id: str,
        concept_id: str,
        explanation: str,
        *,
        profile: Optional[StudyProfileId] = None,
        top_k: Optional[int] = None,
        use_web_search: Optional[bool] = None,
        on_log: Optional[LogCallback] = None,
    ) -> AgentResponse:
        """Evaluate user's Feynman explanation with page-anchored grounding & strict concept scope."""
        logs: List[str] = []
        state = self.get_learning_state(doc_id, profile=profile)
        spec = get_profile_spec(state.study_profile)
        concept = next((c for c in state.concepts if c.id == concept_id), None)
        if concept is None:
            available = [c.id for c in state.concepts]
            raise KeyError(
                f"Concept {concept_id!r} not found in document {doc_id!r} ({spec.id}). "
                f"Available: {available}"
            )

        effective_web = (
            self.settings.web_search_enabled
            if use_web_search is None
            else use_web_search
        )
        prior_turns = len(concept.feynman_history)
        self._emit_log(
            logs,
            f"进入费曼检验模式（{spec.label}）：目标知识点 `{concept.name}` ({concept.id})。",
            on_log,
        )
        if prior_turns > 0:
            self._emit_log(
                logs,
                f"已自动载入本知识点前 {min(prior_turns, 4)} 轮费曼对话上下文进行累积评估。",
                on_log,
            )

        # 1. Retrieve ground-truth passages anchored to concept.source_pages + hybrid search
        k = top_k or self.settings.retrieval_top_k
        retrieval_query = f"{concept.name} {concept.summary}"
        semantic_chunks = self.rag.hybrid_search(doc_id, retrieval_query, top_k=k)
        page_chunks = self.rag.get_chunks_for_pages(
            doc_id,
            concept.source_pages,
            max_chunks=max(3, k),
        )

        # Merge while preserving page-anchored ground truth first and avoiding duplicates
        chunks: List[RetrievedChunk] = []
        seen_texts: set[str] = set()
        for chunk in list(semantic_chunks) + list(page_chunks):
            key = chunk.text[:160]
            if key not in seen_texts:
                seen_texts.add(key)
                chunks.append(chunk)
            if len(chunks) >= max(6, k + 2):
                break
        chunks.sort(key=lambda c: (c.page not in set(concept.source_pages), -c.score))

        pages_hit = sorted({c.page for c in chunks})
        self._emit_log(
            logs,
            f"已检索到 {len(chunks)} 条标准答案依据片段（锚定来源页 {concept.source_pages}，实际覆盖页码：{pages_hit}）。",
            on_log,
        )

        # 2. Optional Standalone Web Search to verify external domain terminology (disabled in MCP)
        web_results: List[WebSearchResult] = []
        if effective_web:
            if self.runtime_mode == "mcp" or self.web_search is None:
                self._emit_log(
                    logs,
                    "检测到 MCP 宿主模式，费曼检验跳过内置联网（外部背景核验交由宿主联网）。",
                    on_log,
                )
            else:
                web_query = f"{concept.name} {state.filename.rsplit('.', 1)[0]}"
                self._emit_log(
                    logs,
                    f"独立模式已开启联网核验，正在检索外部背景术语：`{web_query[:80]}`...",
                    on_log,
                )
                web_results = self.search_web(web_query, max_results=3, doc_type=state.doc_type)
                if web_results:
                    sources = sorted({r.source for r in web_results})
                    self._emit_log(
                        logs,
                        f"联网核验召回 {len(web_results)} 条外部参考（来源：{', '.join(sources)}）。",
                        on_log,
                    )
                else:
                    self._emit_log(
                        logs,
                        "联网核验未返回外部结果，继续严格依据本地原文批改。",
                        on_log,
                    )

        # 3. Structured Feynman Evaluation with strict scope boundaries & anti-hallucination
        sibling_concepts = [c for c in state.concepts if c.id != concept.id]
        self._emit_log(logs, f"正在按【{spec.label}】标尺对照原文批改...", on_log)
        evaluation = self.llm.chat_structured(
            messages=[
                {"role": "system", "content": FEYNMAN_EVAL_SYSTEM},
                {
                    "role": "user",
                    "content": build_feynman_eval_prompt(
                        concept=concept,
                        explanation=explanation,
                        chunks=chunks,
                        profile_spec=spec,
                        sibling_concepts=sibling_concepts,
                        web_results=web_results,
                    ),
                },
            ],
            response_model=FeynmanEvaluation,
        )

        # 4. Persist updated mastery state, active gaps, and multi-turn record
        turn = FeynmanTurn(
            user_explanation=explanation,
            score=evaluation.score,
            is_mastered=evaluation.is_mastered,
            missing_points=list(evaluation.missing_points),
            correction=evaluation.correction,
            follow_up_question=evaluation.follow_up_question,
        )
        updated = self.memory.update_concept_progress(
            doc_id,
            concept_id,
            is_mastered=evaluation.is_mastered,
            missing_points=evaluation.missing_points,
            turn=turn,
            profile=state.study_profile,
        )
        self._emit_log(
            logs,
            f"批改完成（第 {len(updated.feynman_history)} 轮）：得分 {evaluation.score}/100，"
            f"状态已更新为 `{updated.status}`。",
            on_log,
        )

        status_label = "已掌握" if evaluation.is_mastered else "待巩固"
        lines: List[str] = [
            f"### {concept.name} · 第 {len(updated.feynman_history)} 轮反馈",
            f"- **得分**：`{evaluation.score} / 100`（**{status_label}**）",
            f"- **点评与补充**：{evaluation.correction}",
        ]
        if evaluation.missing_points:
            missing_md = "\n".join(f"  - {pt}" for pt in evaluation.missing_points)
            lines.append(f"- **建议补充的要点**：\n{missing_md}")
        if evaluation.follow_up_question:
            lines.append(f"- **思考追问**：{evaluation.follow_up_question}")

        return AgentResponse(
            answer="\n".join(lines),
            mode="feynman",
            evaluation=evaluation,
            citations=chunks,
            web_citations=web_results,
            tool_logs=logs,
        )

    def reset_feynman_concept(
        self,
        doc_id: str,
        concept_id: str,
        *,
        profile: Optional[StudyProfileId] = None,
        reset_status: bool = True,
    ) -> ConceptNode:
        """Reset a concept's Feynman history so the user can do a fresh closed-book retell."""
        return self.memory.reset_concept_history(
            doc_id,
            concept_id,
            profile=profile,
            reset_status=reset_status,
        )

    def test_llm_connection(self) -> Tuple[bool, str]:
        """Run a minimal chat ping to verify LLM endpoint, model, and API key."""
        try:
            reply = self.llm.chat_text(
                messages=[
                    {"role": "system", "content": "Reply with OK only."},
                    {"role": "user", "content": "ping"},
                ],
                temperature=0.0,
            )
            preview = reply.strip()[:60] or "OK"
            return True, f"连接成功（模型 `{self.settings.llm_model}` 返回：`{preview}`）"
        except Exception as exc:
            return False, f"连接失败：{exc}"
