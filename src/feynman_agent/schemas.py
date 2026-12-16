"""Core Pydantic data contracts shared across all Feynman Agent modules."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from feynman_agent.profiles import DEFAULT_PROFILE, DocumentType, StudyProfileId


class FeynmanTurn(BaseModel):
    """单轮费曼检验的交互记录，用于多轮上下文累积评分"""

    user_explanation: str = Field(description="用户该轮提交的复述或追问补充")
    score: int = Field(ge=0, le=100, description="该轮综合得分")
    is_mastered: bool = Field(description="该轮是否判定掌握")
    missing_points: List[str] = Field(
        default_factory=list,
        description="该轮仍遗漏或存在偏差的要点",
    )
    correction: str = Field(description="该轮助教给出的点评与纠偏")
    follow_up_question: Optional[str] = Field(
        default=None,
        description="该轮助教提出的启发式追问",
    )


class ConceptNode(BaseModel):
    """单个核心知识点的状态与长期记忆"""

    id: str = Field(description="概念唯一标识，如 'concept_1'")
    name: str = Field(description="核心概念名称，如 'Self-Attention 机制'")
    summary: str = Field(description="原文中的一句话精准定义")
    source_pages: List[int] = Field(description="该概念在 PDF 中出现的页码列表")
    status: Literal["unstarted", "struggling", "mastered"] = "unstarted"
    misconceptions: List[str] = Field(
        default_factory=list,
        description="用户历史理解偏差记录",
    )
    feynman_history: List[FeynmanTurn] = Field(
        default_factory=list,
        description="该知识点的多轮费曼交互历史",
    )


class DocumentState(BaseModel):
    """单个文档在特定学习模式下的完整学习进度状态"""

    doc_id: str
    filename: str
    total_pages: int
    doc_type: DocumentType = "paper"
    study_profile: StudyProfileId = DEFAULT_PROFILE
    source_path: Optional[str] = None
    concepts: List[ConceptNode] = Field(default_factory=list)


class RetrievedChunk(BaseModel):
    """带页码溯源的检索片段"""

    text: str
    page: int
    score: float


class WebSearchResult(BaseModel):
    """外部网页/学术检索结果（严格与本地 PDF [Page X] 隔离）"""

    title: str
    url: str
    snippet: str
    source: str = "web"


class FeynmanEvaluation(BaseModel):
    """费曼学习法批改的结构化输出"""

    score: int = Field(ge=0, le=100, description="理解准确度打分 (0-100)")
    is_mastered: bool = Field(description="得分 >= 80 视为掌握")
    missing_points: List[str] = Field(
        default_factory=list,
        description="用户复述中漏掉的关键细节",
    )
    correction: str = Field(description="结合原文的温和纠偏，必须包含 [Page X] 引用")
    follow_up_question: Optional[str] = Field(
        default=None,
        description="未掌握时提出的启发式追问",
    )

    @model_validator(mode="after")
    def _enforce_mastery_threshold(self) -> "FeynmanEvaluation":
        """Guarantee deterministic mastery rule regardless of LLM drift."""
        self.is_mastered = self.score >= 80
        return self


class AgentResponse(BaseModel):
    """Agent 核心引擎的统一返回格式"""

    answer: str
    mode: Literal["qa", "feynman"]
    evaluation: Optional[FeynmanEvaluation] = None
    citations: List[RetrievedChunk] = Field(default_factory=list)
    web_citations: List[WebSearchResult] = Field(
        default_factory=list,
        description="独立模式下触发联网补充时的外部来源列表（MCP 模式下恒为空，由宿主联网负责）",
    )
    tool_logs: List[str] = Field(
        default_factory=list,
        description="Agent 思考与工具调用轨迹，供 UI 展示",
    )


class ConceptExtractionItem(BaseModel):
    """Structured item produced by LLM during concept outline extraction."""

    name: str = Field(description="核心概念名称")
    summary: str = Field(description="原文中的一句话精准定义")
    source_pages: List[int] = Field(description="出现的页码列表（从 1 开始的整数）")


class ConceptOutlineOutput(BaseModel):
    """Structured outline output produced during document ingestion."""

    concepts: List[ConceptExtractionItem] = Field(
        min_length=1,
        max_length=10,
        description="提取出的 5-8 个核心知识点",
    )


class QueryRewriteOutput(BaseModel):
    """Structured output for RAG query rewriting."""

    rewritten_query: str = Field(description="更适合向量检索的精准查询词")
    reasoning: str = Field(default="", description="改写理由的简短说明")


class RetrievalStepDecision(BaseModel):
    """Single step decision for bounded multi-round autonomous retrieval."""

    action: Literal[
        "vector_search",
        "text_search",
        "hybrid_search",
        "web_search",
        "answer",
    ] = Field(description="本轮执行的检索动作，或选择 'answer' 结束检索进入回答生成")
    query: str = Field(
        default="",
        description="当 action 不是 'answer' 时使用的简洁检索词（无注释）",
    )
    reasoning: str = Field(
        default="",
        description="一句话说明为何选择该检索方式或为何认为证据已充分",
    )
