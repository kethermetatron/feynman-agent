"""OpenAI-compatible LLM client with defensive structured-output parsing and retries."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Type, TypeVar

from openai import BadRequestError, OpenAI
from pydantic import BaseModel, ValidationError

from feynman_agent.config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_CODE_FENCE_RE = re.compile(
    r"```(?:json)?\s*([\s\S]*?)\s*```",
    re.IGNORECASE,
)


class LLMConfigurationError(RuntimeError):
    """Raised when required LLM credentials or configuration are missing."""


class StructuredOutputError(RuntimeError):
    """Raised when LLM output fails schema validation after all retries."""


def strip_think_tags(text: str) -> str:
    """Remove reasoning <think>...</think> blocks emitted by reasoning models."""
    return _THINK_TAG_RE.sub("", text).strip()


def _extract_balanced_json(text: str) -> Optional[str]:
    """Extract the first outermost balanced JSON object or array from arbitrary text."""
    for start_idx, ch in enumerate(text):
        if ch not in "{[":
            continue
        open_ch = ch
        close_ch = "}" if ch == "{" else "]"
        depth = 0
        in_string = False
        escaped = False
        for end_idx in range(start_idx, len(text)):
            cur = text[end_idx]
            if in_string:
                if escaped:
                    escaped = False
                elif cur == "\\":
                    escaped = True
                elif cur == '"':
                    in_string = False
                continue
            if cur == '"':
                in_string = True
            elif cur == open_ch:
                depth += 1
            elif cur == close_ch:
                depth -= 1
                if depth == 0:
                    candidate = text[start_idx : end_idx + 1]
                    try:
                        json.loads(candidate)
                        return candidate
                    except json.JSONDecodeError:
                        break
    return None


def extract_json_payload(raw_text: str) -> str:
    """Defensively extract a JSON string from LLM output (handles think tags & fences)."""
    cleaned = strip_think_tags(raw_text)
    if not cleaned:
        raise ValueError("Model returned empty response after stripping think tags.")

    # 1. Direct JSON fast path
    try:
        json.loads(cleaned)
        return cleaned
    except json.JSONDecodeError:
        pass

    # 2. Markdown code fence extraction (try all fences in order)
    for match in _CODE_FENCE_RE.finditer(cleaned):
        candidate = match.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            balanced = _extract_balanced_json(candidate)
            if balanced is not None:
                return balanced

    # 3. Balanced JSON object/array fallback anywhere in text
    balanced = _extract_balanced_json(cleaned)
    if balanced is not None:
        return balanced

    raise ValueError(f"Could not locate valid JSON in model output: {cleaned[:300]!r}")


class LLMClient:
    """Thin OpenAI-compatible client with schema-enforced JSON retry loop."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        client: Optional[OpenAI] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._supports_json_object: bool = True

    def _get_client(self) -> OpenAI:
        if self._client is None:
            if not self.settings.llm_api_key:
                raise LLMConfigurationError(
                    "LLM_API_KEY 尚未配置。请在左侧栏「⚙️ API 与加密配置」中加密保存，"
                    "或运行 `feynman-cli config set --base-url ... --model ... --api-key ...`"
                    "（本地 Ollama/vLLM 可填任意占位符如 'ollama'）。"
                )
            self._client = OpenAI(
                base_url=self.settings.llm_base_url,
                api_key=self.settings.llm_api_key,
                timeout=self.settings.llm_timeout,
            )
        return self._client

    def _call_completion(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> str:
        client = self._get_client()
        kwargs: Dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": (
                self.settings.llm_temperature if temperature is None else temperature
            ),
        }
        if json_mode and self._supports_json_object:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = client.chat.completions.create(**kwargs)
        except BadRequestError as exc:
            if json_mode and self._supports_json_object:
                logger.warning(
                    "Provider rejected response_format=json_object (%s); "
                    "falling back to prompt-enforced JSON mode.",
                    exc,
                )
                self._supports_json_object = False
                kwargs.pop("response_format", None)
                response = client.chat.completions.create(**kwargs)
            else:
                raise

        content = response.choices[0].message.content or ""
        return content

    def chat_text(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
    ) -> str:
        """Send chat messages and return cleaned plain text."""
        raw = self._call_completion(messages, temperature=temperature, json_mode=False)
        return strip_think_tags(raw)

    def chat_structured(
        self,
        messages: List[Dict[str, str]],
        response_model: Type[T],
        *,
        temperature: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> T:
        """Invoke LLM and validate output into `response_model` with auto-retry."""
        attempts = max_retries or self.settings.llm_max_retries
        schema_json = json.dumps(
            response_model.model_json_schema(),
            ensure_ascii=False,
            indent=2,
        )
        schema_instruction = (
            "你必须严格输出一个合法的 JSON 对象，不得包含多余解释或 Markdown 围栏，"
            f"且必须严格符合以下 JSON Schema：\n{schema_json}"
        )

        working_messages: List[Dict[str, str]] = [dict(m) for m in messages]
        if working_messages and working_messages[0].get("role") == "system":
            working_messages[0]["content"] = (
                f"{working_messages[0]['content'].rstrip()}\n\n{schema_instruction}"
            )
        else:
            working_messages.insert(
                0,
                {"role": "system", "content": schema_instruction},
            )

        last_error: Optional[Exception] = None
        for attempt in range(1, attempts + 1):
            raw = self._call_completion(
                working_messages,
                temperature=temperature,
                json_mode=True,
            )
            try:
                payload = extract_json_payload(raw)
                return response_model.model_validate_json(payload)
            except (ValueError, ValidationError) as exc:
                last_error = exc
                logger.warning(
                    "Structured output validation failed on attempt %d/%d for %s: %s",
                    attempt,
                    attempts,
                    response_model.__name__,
                    exc,
                )
                if attempt < attempts:
                    working_messages.append({"role": "assistant", "content": raw})
                    working_messages.append(
                        {
                            "role": "user",
                            "content": (
                                "你刚才的输出未通过 JSON/Schema 校验，报错如下：\n"
                                f"{exc}\n"
                                "请立即修正，并仅输出符合 Schema 的纯 JSON 对象。"
                            ),
                        }
                    )

        raise StructuredOutputError(
            f"Failed to parse structured output into {response_model.__name__} "
            f"after {attempts} attempts: {last_error}"
        )
