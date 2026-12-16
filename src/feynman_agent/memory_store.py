"""Atomic local JSON persistence for per-(doc_id, study_profile) learning states."""

from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from feynman_agent.config import Settings, get_settings
from feynman_agent.profiles import StudyProfileId, get_profile_spec
from feynman_agent.schemas import ConceptNode, DocumentState, FeynmanTurn

logger = logging.getLogger(__name__)

_SAFE_DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_STORED_TURNS = 12


class MemoryStore:
    """Persists DocumentState objects as atomic JSON files under DATA_DIR/sessions."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.sessions_dir: Path = self.settings.sessions_dir
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def _validate_doc_id(self, doc_id: str) -> str:
        if not _SAFE_DOC_ID_RE.match(doc_id):
            raise ValueError(f"Invalid doc_id format: {doc_id!r}")
        return doc_id

    def _legacy_state_path(self, doc_id: str) -> Path:
        self._validate_doc_id(doc_id)
        return self.sessions_dir / f"{doc_id}.json"

    def _profile_state_path(self, doc_id: str, profile: StudyProfileId) -> Path:
        self._validate_doc_id(doc_id)
        spec = get_profile_spec(profile)
        return self.sessions_dir / f"{doc_id}__{spec.id}.json"

    def exists(
        self,
        doc_id: str,
        profile: Optional[StudyProfileId] = None,
    ) -> bool:
        return self.load_document_state(doc_id, profile=profile) is not None

    def save_document_state(self, state: DocumentState) -> Path:
        """Atomically persist DocumentState under `{doc_id}__{study_profile}.json`."""
        target = self._profile_state_path(state.doc_id, state.study_profile)
        payload = state.model_dump_json(indent=2)

        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.sessions_dir,
                prefix=f".{state.doc_id}.{state.study_profile}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

        # Clean up legacy `{doc_id}.json` once migrated to matching profiled file
        legacy = self._legacy_state_path(state.doc_id)
        if legacy.exists():
            try:
                legacy_state = DocumentState.model_validate_json(
                    legacy.read_text(encoding="utf-8")
                )
                if legacy_state.study_profile == state.study_profile:
                    legacy.unlink()
            except Exception:
                pass

        return target

    def load_document_state(
        self,
        doc_id: str,
        profile: Optional[StudyProfileId] = None,
    ) -> Optional[DocumentState]:
        """Load DocumentState for `doc_id` (optionally scoped to `profile`)."""
        self._validate_doc_id(doc_id)

        if profile is not None:
            profile_path = self._profile_state_path(doc_id, profile)
            if profile_path.exists():
                return DocumentState.model_validate_json(
                    profile_path.read_text(encoding="utf-8")
                )
            legacy_path = self._legacy_state_path(doc_id)
            if legacy_path.exists():
                legacy_state = DocumentState.model_validate_json(
                    legacy_path.read_text(encoding="utf-8")
                )
                if legacy_state.study_profile == profile:
                    return legacy_state
            return None

        # No profile specified: prefer most recently updated profiled file, else legacy
        candidates = list(self.sessions_dir.glob(f"{doc_id}__*.json"))
        legacy_path = self._legacy_state_path(doc_id)
        if legacy_path.exists():
            candidates.append(legacy_path)
        if not candidates:
            return None
        latest = max(candidates, key=lambda p: p.stat().st_mtime)
        return DocumentState.model_validate_json(latest.read_text(encoding="utf-8"))

    def list_documents(self) -> List[DocumentState]:
        """Return all persisted DocumentState records sorted by most recently updated."""
        entries = sorted(
            self.sessions_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        states: List[DocumentState] = []
        seen: set[Tuple[str, str]] = set()
        for path in entries:
            try:
                state = DocumentState.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
                key = (state.doc_id, state.study_profile)
                if key not in seen:
                    seen.add(key)
                    states.append(state)
            except Exception as exc:
                logger.warning("Skipping corrupted session file %s: %s", path.name, exc)
        return states

    def list_document_profiles(self, doc_id: str) -> List[StudyProfileId]:
        """Return all study profiles currently persisted for `doc_id`."""
        self._validate_doc_id(doc_id)
        return [
            s.study_profile for s in self.list_documents() if s.doc_id == doc_id
        ]

    def delete_document_state(
        self,
        doc_id: str,
        profile: Optional[StudyProfileId] = None,
    ) -> bool:
        self._validate_doc_id(doc_id)
        deleted = False
        if profile is not None:
            path = self._profile_state_path(doc_id, profile)
            if path.exists():
                path.unlink()
                deleted = True
            return deleted

        for path in list(self.sessions_dir.glob(f"{doc_id}__*.json")) + [
            self._legacy_state_path(doc_id)
        ]:
            if path.exists():
                path.unlink()
                deleted = True
        return deleted

    def update_concept_progress(
        self,
        doc_id: str,
        concept_id: str,
        *,
        is_mastered: bool,
        missing_points: List[str],
        turn: Optional[FeynmanTurn] = None,
        profile: Optional[StudyProfileId] = None,
    ) -> ConceptNode:
        """Update concept mastery status, misconceptions, and multi-turn history."""
        state = self.load_document_state(doc_id, profile=profile)
        if state is None:
            raise KeyError(
                f"Document not found: doc_id={doc_id!r}, profile={profile!r}"
            )

        target_concept = next((c for c in state.concepts if c.id == concept_id), None)
        if target_concept is None:
            available = [c.id for c in state.concepts]
            raise KeyError(
                f"Concept {concept_id!r} not found in document {doc_id!r}. "
                f"Available concept IDs: {available}"
            )

        if turn is not None:
            target_concept.feynman_history.append(turn)
            if len(target_concept.feynman_history) > _MAX_STORED_TURNS:
                target_concept.feynman_history = target_concept.feynman_history[
                    -_MAX_STORED_TURNS:
                ]

        if is_mastered:
            target_concept.status = "mastered"
            target_concept.misconceptions = []
        else:
            target_concept.status = "struggling"
            # Keep only the latest active gaps instead of accumulating stale nitpicks
            cleaned_points: List[str] = []
            seen: set[str] = set()
            for point in missing_points:
                cleaned = point.strip()
                if cleaned and cleaned not in seen:
                    cleaned_points.append(cleaned)
                    seen.add(cleaned)
            target_concept.misconceptions = cleaned_points

        self.save_document_state(state)
        return target_concept

    def reset_concept_history(
        self,
        doc_id: str,
        concept_id: str,
        *,
        profile: Optional[StudyProfileId] = None,
        reset_status: bool = True,
    ) -> ConceptNode:
        """Clear a concept's Feynman turn history (and optionally status/misconceptions)."""
        state = self.load_document_state(doc_id, profile=profile)
        if state is None:
            raise KeyError(
                f"Document not found: doc_id={doc_id!r}, profile={profile!r}"
            )

        target_concept = next((c for c in state.concepts if c.id == concept_id), None)
        if target_concept is None:
            available = [c.id for c in state.concepts]
            raise KeyError(
                f"Concept {concept_id!r} not found in document {doc_id!r}. "
                f"Available concept IDs: {available}"
            )

        target_concept.feynman_history = []
        if reset_status:
            target_concept.status = "unstarted"
            target_concept.misconceptions = []

        self.save_document_state(state)
        return target_concept
