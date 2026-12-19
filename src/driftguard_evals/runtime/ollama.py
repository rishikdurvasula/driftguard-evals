"""Synchronous, non-streaming Ollama adapter using the native HTTP API."""

import json
from collections.abc import Callable
from http.client import HTTPException
from time import perf_counter
from typing import Annotated, Literal
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, ValidationError

from driftguard_evals.runtime.model import (
    AssistantMessage,
    ModelError,
    ModelMessage,
    ToolMessage,
)
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    SchemaVersion,
    ToolCall,
    ToolDefinition,
)


class OllamaSettings(DriftGuardModel):
    model: NonEmptyStr = "qwen3:4b"
    base_url: NonEmptyStr = "http://127.0.0.1:11434"
    timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 120
    seed: Annotated[int, Field(strict=True, ge=0)] = 42
    temperature: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0
    num_ctx: SchemaVersion = 4096
    num_predict: SchemaVersion = 512
    think: bool = False


class _OllamaFunction(BaseModel):
    name: NonEmptyStr
    arguments: Payload


class _OllamaToolCall(BaseModel):
    function: _OllamaFunction


class _OllamaMessage(BaseModel):
    role: Literal["assistant"]
    content: str = ""
    tool_calls: tuple[_OllamaToolCall, ...] = ()


class _OllamaResponse(BaseModel):
    done: Literal[True]
    done_reason: str | None = None
    message: _OllamaMessage


def _encode_message(message: ModelMessage) -> Payload:
    if isinstance(message, ToolMessage):
        return {
            "role": "tool",
            "tool_name": message.tool_name,
            "content": message.result.model_dump_json(),
        }
    if isinstance(message, AssistantMessage):
        encoded: Payload = {"role": "assistant", "content": message.content}
        if message.tool_calls:
            encoded["tool_calls"] = [
                {"function": call.model_dump(mode="json")}
                for call in message.tool_calls
            ]
        return encoded
    return message.model_dump(mode="json")


class OllamaModel:
    """Optionally observe raw provider replies before validating them for execution."""

    def __init__(
        self,
        config: OllamaSettings | None = None,
        *,
        observe_response: Callable[[bytes, float], None] | None = None,
    ) -> None:
        self.config = config if config is not None else OllamaSettings()
        self.observe_response = observe_response

    def settings(self) -> Payload:
        return {
            "provider": "ollama",
            **self.config.model_dump(mode="json"),
        }

    def complete(
        self, messages: tuple[ModelMessage, ...], tools: tuple[ToolDefinition, ...]
    ) -> AssistantMessage:
        payload = {
            "model": self.config.model,
            "stream": False,
            "think": self.config.think,
            "messages": [_encode_message(message) for message in messages],
            "tools": [
                {"type": "function", "function": tool.model_dump(mode="json")}
                for tool in tools
            ],
            "options": self.config.model_dump(
                include={"seed", "temperature", "num_ctx", "num_predict"}
            ),
        }
        started = perf_counter()
        try:
            request = Request(
                f"{self.config.base_url.rstrip('/')}/api/chat",
                data=json.dumps(payload, allow_nan=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read()
        except HTTPError as exc:
            exc.close()
            raise ModelError(
                "model_request_error", f"Ollama returned HTTP {exc.code}."
            ) from exc
        except (OSError, HTTPException) as exc:
            raise ModelError(
                "model_connection_error", f"Ollama connection failed: {exc}"
            ) from exc
        except ValueError as exc:
            raise ModelError(
                "model_request_error", f"Invalid Ollama request: {exc}"
            ) from exc

        if self.observe_response is not None:
            self.observe_response(raw, perf_counter() - started)
        try:
            parsed = _OllamaResponse.model_validate_json(raw)
        except ValidationError as exc:
            raise ModelError(
                "invalid_model_response", "Invalid Ollama chat response."
            ) from exc
        if parsed.done_reason == "length":
            raise ModelError(
                "invalid_model_response", "Ollama reached its generation limit."
            )
        return AssistantMessage(
            content=parsed.message.content,
            tool_calls=tuple(
                ToolCall(name=call.function.name, arguments=call.function.arguments)
                for call in parsed.message.tool_calls
            ),
        )
