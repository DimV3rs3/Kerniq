"""OpenAI-compatible provider (LM Studio, llama.cpp server, vLLM, ...).

Uses httpx (already a Kerniq core dependency). API tokens come from the
environment (LM_API_TOKEN) or explicit configuration — CIE never persists
secrets to disk. Image input is attempted only when the caller passes images
and the backend accepts them; failures are surfaced, not hidden.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Optional

import httpx

from ..base import ChatMessage, ChatResult, ModelError, ModelTimeout


class OpenAICompatibleProvider:
    provider_id = "openai_compat"
    backend = "openai_http"

    def __init__(self, base_url: str = "http://127.0.0.1:1235/v1",
                 api_token: Optional[str] = None,
                 timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token if api_token is not None else os.environ.get("LM_API_TOKEN", "")
        self.default_timeout = timeout
        self._client: Optional[httpx.Client] = None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.default_timeout)
        return self._client

    def list_models(self) -> list[str]:
        try:
            resp = self._http().get(f"{self.base_url}/models", headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            return [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        except httpx.HTTPError as exc:
            raise ModelError(f"LM Studio/models request failed: {exc}") from exc

    def chat(self, messages: list[ChatMessage], *, model: str,
             tools: Optional[list[dict[str, Any]]] = None,
             response_format: Optional[dict[str, Any]] = None,
             temperature: float = 0.2,
             timeout: float = 60.0,
             images: Optional[list[bytes]] = None) -> ChatResult:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [self._serialize_message(m, images) for m in messages],
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
        if response_format:
            payload["response_format"] = response_format

        started = time.monotonic()
        try:
            resp = self._http().post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=self._headers(),
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise ModelTimeout(f"chat completion timed out after {timeout}s") from exc
        except httpx.HTTPError as exc:
            raise ModelError(f"chat completion request failed: {exc}") from exc

        if resp.status_code != 200:
            raise ModelError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        return self._parse_response(data, model, time.monotonic() - started)

    # ---- serialization -----------------------------------------------------------------

    def _serialize_message(self, msg: ChatMessage, images: Optional[list[bytes]]) -> dict[str, Any]:
        if msg.role == "user" and images:
            content: list[dict[str, Any]] = [{"type": "text", "text": msg.content}]
            for img in images:
                b64 = base64.b64encode(img).decode("ascii")
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                })
            return {"role": msg.role, "content": content}
        out: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.tool_calls:
            out["tool_calls"] = msg.tool_calls
        if msg.tool_call_id:
            out["tool_call_id"] = msg.tool_call_id
        return out

    def _parse_response(self, data: dict[str, Any], model: str,
                         latency: float) -> ChatResult:
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            tool_calls.append({
                "id": tc.get("id", ""),
                "name": fn.get("name", ""),
                "arguments": fn.get("arguments", "{}"),
            })
        return ChatResult(
            content=message.get("content") or "",
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason") or "",
            usage=data.get("usage") or {},
            latency_seconds=latency,
            model_id=model,
        )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None