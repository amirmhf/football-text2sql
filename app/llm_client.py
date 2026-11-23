from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from app.config import settings


@dataclass
class LLMResponse:
    content: str
    parsed_json: dict[str, Any] | None
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Robustly extract a JSON object from model output, even if wrapped in markdown fences."""
    if not text:
        return None
    stripped = text.strip()

    # Try direct parse
    try:
        obj = json.loads(stripped)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # Strip ```json ... ``` fences
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            obj = json.loads(fenced.group(1))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    # Fallback: find outermost { ... }
    first = stripped.find("{")
    last = stripped.rfind("}")
    if first != -1 and last != -1 and last > first:
        try:
            obj = json.loads(stripped[first : last + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    return None


class GapGPTClient:
    """OpenAI-compatible client configured for GapGPT (or any OpenAI-compatible gateway)."""

    def __init__(self) -> None:
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI:
        if not settings.llm_api_key:
            raise RuntimeError(
                "LLM_API_KEY is not set. Please configure LLM_API_KEY in .env or environment variables."
            )
        if self._client is None:
            self._client = OpenAI(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                timeout=settings.llm_timeout_sec,
            )
        return self._client

    def chat(
        self,
        messages: list[dict[str, str]],
        expect_json: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        client = self._get_client()
        temp = settings.llm_temperature if temperature is None else temperature
        start = time.perf_counter()

        kwargs: dict[str, Any] = {
            "model": settings.llm_model,
            "messages": messages,
            "temperature": temp,
        }
        if expect_json:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = client.chat.completions.create(**kwargs)
        except Exception as exc:
            # Some providers/models behind gateways reject response_format={"type":"json_object"}.
            if expect_json and "response_format" in str(exc).lower():
                kwargs.pop("response_format", None)
                resp = client.chat.completions.create(**kwargs)
            else:
                raise

        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        content = (resp.choices[0].message.content or "").strip()
        usage = getattr(resp, "usage", None)
        prompt_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        comp_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        tot_tok = int(getattr(usage, "total_tokens", prompt_tok + comp_tok) or 0)

        parsed = _extract_json_object(content) if expect_json else None
        return LLMResponse(
            content=content,
            parsed_json=parsed,
            model=getattr(resp, "model", settings.llm_model) or settings.llm_model,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=tot_tok,
            latency_ms=latency_ms,
        )


llm_client = GapGPTClient()