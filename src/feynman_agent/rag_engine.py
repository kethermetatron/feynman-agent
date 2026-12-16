"""PDF parsing (PyMuPDF), embedding (fastembed / OpenAI), and ChromaDB retrieval."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional, Protocol, Sequence, Tuple

import chromadb
import pymupdf
from chromadb.config import Settings as ChromaSettings
from openai import OpenAI

from feynman_agent.config import Settings, get_settings
from feynman_agent.schemas import RetrievedChunk

logger = logging.getLogger(__name__)

_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?])\s+|\n+")
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_+-]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

SearchMode = Literal["vector", "text", "hybrid"]


def _tokenize_for_lexical(text: str) -> List[str]:
    """Mixed English word/symbol + Chinese unigram/bigram tokenizer for lexical search."""
    lowered = text.lower()
    tokens: List[str] = [t for t in _ASCII_TOKEN_RE.findall(lowered) if len(t) >= 2 or t.isdigit()]
    for run in _CJK_RUN_RE.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
        else:
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
    return tokens


class PDFParseError(RuntimeError):
    """Raised when a PDF cannot be opened or contains no extractable text."""


class ScannedPDFError(PDFParseError):
    """Raised when a PDF appears to be scanned/image-only without text layer."""


@dataclass(frozen=True)
class PageChunk:
    """Single text chunk anchored to an exact 1-based PDF page number."""

    chunk_id: str
    page: int
    text: str


@dataclass(frozen=True)
class IngestedDocument:
    """Result of parsing and indexing a PDF into ChromaDB."""

    doc_id: str
    filename: str
    total_pages: int
    chunk_count: int
    pages: List[Tuple[int, str]]
    reused_index: bool = False


class Embedder(Protocol):
    """Protocol for pluggable text embedders."""

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]: ...

    def embed_query(self, query: str) -> List[float]: ...


class FastEmbedProvider:
    """Local ONNX embedding provider powered by fastembed (zero external API needed)."""

    def __init__(
        self,
        model_name: str,
        local_model_path: Optional[Path] = None,
        models_dir: Optional[Path] = None,
    ) -> None:
        self.model_name = model_name
        self.local_model_path = local_model_path
        self.models_dir = models_dir
        self._model: object | None = None
        self._is_e5 = "e5" in model_name.lower()

    def _resolve_local_model_dir(self) -> Optional[Path]:
        if self.local_model_path is not None:
            if not self.local_model_path.exists():
                raise FileNotFoundError(
                    f"EMBEDDING_LOCAL_PATH does not exist: {self.local_model_path}"
                )
            return self.local_model_path

        # Auto-detect manually downloaded model under ./models/<repo_name>
        if self.models_dir is not None and self.models_dir.exists():
            short_name = self.model_name.split("/")[-1]
            candidates = [
                self.models_dir / f"{short_name}-onnx-Q",
                self.models_dir / short_name,
            ]
            for cand in candidates:
                if (cand / "model_optimized.onnx").exists() or (cand / "model.onnx").exists():
                    return cand
        return None

    def _get_model(self):
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
            from fastembed import TextEmbedding

            local_dir = self._resolve_local_model_dir()
            if local_dir is not None:
                logger.info(
                    "Loading local fastembed model %s from offline directory: %s",
                    self.model_name,
                    local_dir,
                )
                self._model = TextEmbedding(
                    model_name=self.model_name,
                    specific_model_path=str(local_dir),
                    local_files_only=True,
                )
            else:
                logger.info("Loading local fastembed model: %s", self.model_name)
                self._model = TextEmbedding(model_name=self.model_name)
        return self._model

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        if not texts:
            return []
        prepared = [f"passage: {t}" if self._is_e5 else t for t in texts]
        model = self._get_model()
        return [vec.tolist() for vec in model.embed(prepared)]

    def embed_query(self, query: str) -> List[float]:
        prepared = f"query: {query}" if self._is_e5 else query
        model = self._get_model()
        vectors = list(model.embed([prepared]))
        return vectors[0].tolist()


class OpenAIEmbedProvider:
    """OpenAI-compatible /embeddings provider."""

    def __init__(self, settings: Settings) -> None:
        api_key = settings.embedding_api_key or settings.llm_api_key
        base_url = settings.embedding_base_url or settings.llm_base_url
        if not api_key:
            raise ValueError(
                "EMBEDDING_API_KEY (or LLM_API_KEY) is required when "
                "EMBEDDING_PROVIDER=openai_compatible."
            )
        self.model_name = settings.embedding_model
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=settings.llm_timeout)

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        if not texts:
            return []
        response = self._client.embeddings.create(
            model=self.model_name,
            input=list(texts),
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in ordered]

    def embed_query(self, query: str) -> List[float]:
        return self.embed_documents([query])[0]


def compute_doc_id(file_path: Path) -> str:
    """Compute deterministic 12-char SHA-256 content ID for idempotent ingestion."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            hasher.update(block)
    return hasher.hexdigest()[:12]


def _clean_page_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _MULTI_SPACE_RE.sub(" ", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def extract_pdf_pages(file_path: Path) -> List[Tuple[int, str]]:
    """Extract cleaned 1-based (page_num, text) pairs from a PDF via PyMuPDF."""
    if not file_path.exists():
        raise FileNotFoundError(f"PDF file not found: {file_path}")
    if file_path.suffix.lower() != ".pdf":
        raise PDFParseError(f"Unsupported file format (expected .pdf): {file_path.name}")

    pages: List[Tuple[int, str]] = []
    try:
        with pymupdf.open(file_path) as doc:
            for idx in range(len(doc)):
                page = doc[idx]
                cleaned = _clean_page_text(page.get_text("text"))
                pages.append((idx + 1, cleaned))
    except Exception as exc:
        raise PDFParseError(f"Failed to parse PDF {file_path.name}: {exc}") from exc

    if not pages:
        raise PDFParseError(f"PDF has 0 pages: {file_path.name}")

    non_ws_chars = sum(len(re.sub(r"\s+", "", text)) for _, text in pages)
    avg_chars = non_ws_chars / len(pages)
    if avg_chars < 30:
        raise ScannedPDFError(
            f"PDF '{file_path.name}' average extractable text is only {avg_chars:.1f} chars/page. "
            "It appears to be a scanned/image-only PDF (OCR is not enabled)."
        )

    return pages


def chunk_page_text(
    text: str,
    page_num: int,
    *,
    chunk_size: int = 900,
    chunk_overlap: int = 120,
) -> List[PageChunk]:
    """Split a single page's text into overlapping sentence-aware chunks."""
    if not text.strip():
        return []

    overlap = min(chunk_overlap, max(0, chunk_size // 3))
    units: List[str] = []
    for paragraph in text.split("\n\n"):
        para = paragraph.strip()
        if not para:
            continue
        if len(para) <= chunk_size:
            units.append(para)
        else:
            for piece in _SENTENCE_SPLIT_RE.split(para):
                piece = piece.strip()
                if not piece:
                    continue
                if len(piece) <= chunk_size:
                    units.append(piece)
                else:
                    step = max(1, chunk_size - overlap)
                    for start in range(0, len(piece), step):
                        units.append(piece[start : start + chunk_size].strip())

    chunks: List[PageChunk] = []
    current = ""

    def _flush(buf: str) -> None:
        buf = buf.strip()
        if buf:
            idx = len(chunks)
            chunks.append(
                PageChunk(
                    chunk_id=f"p{page_num}_c{idx}",
                    page=page_num,
                    text=buf,
                )
            )

    for unit in units:
        if not current:
            current = unit
            continue
        if len(current) + 1 + len(unit) <= chunk_size:
            current = f"{current}\n{unit}"
        else:
            _flush(current)
            tail = current[-overlap:].strip() if overlap > 0 else ""
            if tail and len(tail) + 1 + len(unit) <= chunk_size:
                current = f"{tail}\n{unit}"
            else:
                current = unit

    _flush(current)
    return chunks


class RAGEngine:
    """Manages PDF chunking, embedding, and per-document ChromaDB collections."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        embedder: Optional[Embedder] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_data_dirs()
        self._embedder = embedder or self._build_embedder()
        self._chroma = chromadb.PersistentClient(
            path=str(self.settings.chroma_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    def _build_embedder(self) -> Embedder:
        if self.settings.embedding_provider == "openai_compatible":
            return OpenAIEmbedProvider(self.settings)
        return FastEmbedProvider(
            model_name=self.settings.embedding_model,
            local_model_path=self.settings.embedding_local_path,
            models_dir=self.settings.models_dir,
        )

    @staticmethod
    def _collection_name(doc_id: str) -> str:
        return f"doc_{doc_id}"

    def has_collection(self, doc_id: str) -> bool:
        name = self._collection_name(doc_id)
        existing = {c.name for c in self._chroma.list_collections()}
        return name in existing

    def index_document(
        self,
        file_path: Path | str,
        *,
        force: bool = False,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> IngestedDocument:
        """Parse a PDF and persist its page-attributed chunks in ChromaDB."""
        path = Path(file_path).resolve()
        doc_id = compute_doc_id(path)
        pages = extract_pdf_pages(path)
        collection_name = self._collection_name(doc_id)

        if self.has_collection(doc_id) and not force:
            collection = self._chroma.get_collection(name=collection_name)
            count = collection.count()
            if count > 0:
                if on_log:
                    on_log(
                        f"检测到已有向量索引 ({doc_id}, {count} 个切片)，复用现有 Chroma 集合。"
                    )
                return IngestedDocument(
                    doc_id=doc_id,
                    filename=path.name,
                    total_pages=len(pages),
                    chunk_count=count,
                    pages=pages,
                    reused_index=True,
                )

        if self.has_collection(doc_id) and force:
            self._chroma.delete_collection(name=collection_name)

        chunks: List[PageChunk] = []
        for page_num, page_text in pages:
            chunks.extend(
                chunk_page_text(
                    page_text,
                    page_num,
                    chunk_size=self.settings.chunk_size,
                    chunk_overlap=self.settings.chunk_overlap,
                )
            )

        if not chunks:
            raise PDFParseError(f"No chunks generated from PDF: {path.name}")

        if on_log:
            on_log(
                f"PDF 解析完成：共 {len(pages)} 页，切分为 {len(chunks)} 个带页码切片，正在生成向量..."
            )

        collection = self._chroma.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine", "filename": path.name},
        )

        batch_size = 64
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            texts = [c.text for c in batch]
            embeddings = self._embedder.embed_documents(texts)
            collection.upsert(
                ids=[c.chunk_id for c in batch],
                documents=texts,
                embeddings=embeddings,
                metadatas=[{"page": c.page, "filename": path.name} for c in batch],
            )

        if on_log:
            on_log(f"已写入 ChromaDB 本地持久化集合 `{collection_name}`。")

        return IngestedDocument(
            doc_id=doc_id,
            filename=path.name,
            total_pages=len(pages),
            chunk_count=len(chunks),
            pages=pages,
            reused_index=False,
        )

    def search(
        self,
        doc_id: str,
        query: str,
        top_k: Optional[int] = None,
    ) -> List[RetrievedChunk]:
        """Retrieve top-k page-attributed chunks sorted by cosine similarity descending."""
        if not query.strip():
            return []

        collection_name = self._collection_name(doc_id)
        if not self.has_collection(doc_id):
            raise KeyError(
                f"No vector index found for doc_id={doc_id!r}. Please ingest the document first."
            )

        collection = self._chroma.get_collection(name=collection_name)
        total = collection.count()
        if total == 0:
            return []

        k = min(top_k or self.settings.retrieval_top_k, total)
        query_vec = self._embedder.embed_query(query)
        raw = collection.query(
            query_embeddings=[query_vec],
            n_results=k,
            include=["documents", "metadatas", "distances"],
        )

        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        results: List[RetrievedChunk] = []
        for text, meta, dist in zip(docs, metas, dists):
            similarity = max(0.0, min(1.0, 1.0 - float(dist)))
            page_num = int((meta or {}).get("page", 1))
            results.append(
                RetrievedChunk(
                    text=text,
                    page=page_num,
                    score=round(similarity, 4),
                )
            )

        results.sort(key=lambda item: item.score, reverse=True)
        return results

    def lexical_search(
        self,
        doc_id: str,
        query: str,
        top_k: Optional[int] = None,
    ) -> List[RetrievedChunk]:
        """Exact substring + BM25 lexical text search over all persisted chunks of `doc_id`."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        collection_name = self._collection_name(doc_id)
        if not self.has_collection(doc_id):
            raise KeyError(
                f"No vector index found for doc_id={doc_id!r}. Please ingest the document first."
            )

        collection = self._chroma.get_collection(name=collection_name)
        payload = collection.get(include=["documents", "metadatas"])
        docs = payload.get("documents") or []
        metas = payload.get("metadatas") or []
        if not docs:
            return []

        query_tokens = _tokenize_for_lexical(cleaned_query)
        query_lower = cleaned_query.lower()
        exact_phrases = [
            p.strip().lower()
            for p in re.split(r"[\s,，;；]+", cleaned_query)
            if len(p.strip()) >= 2
        ]
        if not query_tokens and not exact_phrases:
            return []

        doc_tokens_list = [_tokenize_for_lexical(d) for d in docs]
        doc_count = len(docs)
        avg_dl = sum(len(toks) for toks in doc_tokens_list) / max(1, doc_count)

        df: Counter[str] = Counter()
        for toks in doc_tokens_list:
            for tok in set(toks):
                df[tok] += 1

        k1 = 1.5
        b = 0.75
        scored: List[Tuple[float, int, str]] = []
        unique_q_tokens = list(dict.fromkeys(query_tokens))

        for text, meta, toks in zip(docs, metas, doc_tokens_list):
            tf = Counter(toks)
            dl = max(1, len(toks))
            bm25 = 0.0
            matched_terms = 0
            for q_tok in unique_q_tokens:
                freq = tf.get(q_tok, 0)
                if freq <= 0:
                    continue
                matched_terms += 1
                idf = math.log(1.0 + (doc_count - df[q_tok] + 0.5) / (df[q_tok] + 0.5))
                bm25 += idf * (freq * (k1 + 1.0)) / (freq + k1 * (1.0 - b + b * dl / max(1.0, avg_dl)))

            text_lower = text.lower()
            phrase_hits = sum(1 for p in exact_phrases if p in text_lower)
            full_phrase_bonus = 2.0 if (len(query_lower) >= 3 and query_lower in text_lower) else 0.0
            raw_score = bm25 + 0.6 * phrase_hits + full_phrase_bonus
            if raw_score <= 0.0:
                continue

            # Coverage-weighted saturation into [0, 1] so strong exact hits score ~0.65-0.95
            coverage = (
                max(
                    matched_terms / max(1, len(unique_q_tokens)),
                    phrase_hits / max(1, len(exact_phrases)),
                )
                if (unique_q_tokens or exact_phrases)
                else 0.0
            )
            norm_score = (raw_score / (raw_score + 2.5)) * (0.45 + 0.55 * coverage)
            page_num = int((meta or {}).get("page", 1))
            scored.append((round(min(0.99, norm_score), 4), page_num, text))

        scored.sort(key=lambda item: item[0], reverse=True)
        k = top_k or self.settings.retrieval_top_k
        return [
            RetrievedChunk(text=text, page=page, score=score)
            for score, page, text in scored[:k]
        ]

    def hybrid_search(
        self,
        doc_id: str,
        query: str,
        top_k: Optional[int] = None,
    ) -> List[RetrievedChunk]:
        """Combine vector search and lexical text search via Reciprocal Rank Fusion (RRF)."""
        k = top_k or self.settings.retrieval_top_k
        vec_hits = self.search(doc_id, query, top_k=max(k * 2, 6))
        lex_hits = self.lexical_search(doc_id, query, top_k=max(k * 2, 6))

        rrf_k = 60.0
        fused_rrf: Dict[str, float] = {}
        best_chunk: Dict[str, RetrievedChunk] = {}

        for rank, chunk in enumerate(vec_hits, start=1):
            key = f"{chunk.page}:{chunk.text[:160]}"
            fused_rrf[key] = fused_rrf.get(key, 0.0) + 1.0 / (rrf_k + rank)
            if key not in best_chunk or chunk.score > best_chunk[key].score:
                best_chunk[key] = chunk

        for rank, chunk in enumerate(lex_hits, start=1):
            key = f"{chunk.page}:{chunk.text[:160]}"
            fused_rrf[key] = fused_rrf.get(key, 0.0) + 1.0 / (rrf_k + rank)
            if key not in best_chunk or chunk.score > best_chunk[key].score:
                best_chunk[key] = chunk

        ordered_keys = sorted(
            fused_rrf.keys(),
            key=lambda key: (fused_rrf[key], best_chunk[key].score),
            reverse=True,
        )
        return [best_chunk[key] for key in ordered_keys[:k]]

    def get_chunks_for_pages(
        self,
        doc_id: str,
        pages: Sequence[int],
        *,
        max_chunks: int = 4,
    ) -> List[RetrievedChunk]:
        """Fetch ordered chunks directly from specified source_pages for reliable grounding."""
        if not pages or not self.has_collection(doc_id):
            return []
        target_pages = {int(p) for p in pages}
        collection = self._chroma.get_collection(name=self._collection_name(doc_id))
        payload = collection.get(include=["documents", "metadatas"])
        ids = payload.get("ids") or []
        docs = payload.get("documents") or []
        metas = payload.get("metadatas") or []

        def _sort_key(item: Tuple[str, str, dict]) -> Tuple[int, int]:
            cid, _, meta = item
            page_num = int((meta or {}).get("page", 1))
            chunk_idx = 0
            if "_c" in cid:
                try:
                    chunk_idx = int(cid.rsplit("_c", 1)[1])
                except ValueError:
                    chunk_idx = 0
            return (page_num, chunk_idx)

        matched: List[RetrievedChunk] = []
        for _, text, meta in sorted(zip(ids, docs, metas), key=_sort_key):
            page_num = int((meta or {}).get("page", 1))
            if page_num in target_pages:
                matched.append(RetrievedChunk(text=text, page=page_num, score=1.0))
                if len(matched) >= max_chunks:
                    break
        return matched

    def get_document_pages(self, doc_id: str) -> List[Tuple[int, str]]:
        """Reconstruct ordered (page_num, text) pairs from an existing Chroma collection."""
        collection_name = self._collection_name(doc_id)
        if not self.has_collection(doc_id):
            raise KeyError(
                f"No vector index found for doc_id={doc_id!r}. Please ingest the document first."
            )

        collection = self._chroma.get_collection(name=collection_name)
        payload = collection.get(include=["documents", "metadatas"])
        ids = payload.get("ids") or []
        docs = payload.get("documents") or []
        metas = payload.get("metadatas") or []

        def _chunk_sort_key(item: Tuple[str, str, dict]) -> Tuple[int, int]:
            cid, _, meta = item
            page_num = int((meta or {}).get("page", 1))
            chunk_idx = 0
            if "_c" in cid:
                try:
                    chunk_idx = int(cid.rsplit("_c", 1)[1])
                except ValueError:
                    chunk_idx = 0
            return (page_num, chunk_idx)

        grouped: dict[int, List[str]] = {}
        for cid, text, meta in sorted(zip(ids, docs, metas), key=_chunk_sort_key):
            page_num = int((meta or {}).get("page", 1))
            grouped.setdefault(page_num, []).append(text)

        return [(p, "\n".join(parts)) for p, parts in sorted(grouped.items())]
