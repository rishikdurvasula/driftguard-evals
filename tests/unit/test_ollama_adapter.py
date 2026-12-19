import io
import json
from urllib.error import HTTPError, URLError

import pytest

from driftguard_evals.runtime.model import (
    AssistantMessage,
    ModelError,
    PromptMessage,
    ToolMessage,
)
from driftguard_evals.runtime.ollama import OllamaModel, OllamaSettings
from driftguard_evals.schemas import ToolCall, ToolDefinition, ToolResult


def test_ollama_http_format_and_batched_reply(monkeypatch):
    call = ToolCall(name="get_balance", arguments={"account_id": "A"})
    result = ToolResult(success=True, data={"balance": 5000})
    tool = ToolDefinition(
        name=call.name, description="Look up balance.", parameters={"type": "object"}
    )

    def respond(request, *, timeout):
        assert request.full_url == "http://127.0.0.1:11434/api/chat"
        assert request.method == "POST"
        assert timeout == 9
        payload = json.loads(request.data)
        assert payload["model"] == "qwen3:4b"
        assert payload["stream"] is False
        assert payload["think"] is False
        assert payload["options"]["seed"] == 12
        assert payload["tools"] == [{"type": "function", "function": tool.model_dump()}]
        assert payload["messages"] == [
            {"role": "user", "content": "Check a balance."},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": call.model_dump()}],
            },
            {
                "role": "tool",
                "tool_name": call.name,
                "content": result.model_dump_json(),
            },
        ]
        response = {
            "model": "qwen3:4b",
            "done": True,
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"function": {"index": i, **call.model_dump()}} for i in range(2)
                ],
            },
        }
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr("driftguard_evals.runtime.ollama.urlopen", respond)
    model = OllamaModel(OllamaSettings(timeout_seconds=9, seed=12))
    reply = model.complete(
        (
            PromptMessage(role="user", content="Check a balance."),
            AssistantMessage(tool_calls=(call,)),
            ToolMessage(tool_name=call.name, result=result),
        ),
        (tool,),
    )
    assert reply.tool_calls == (call, call)


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (b"broken JSON", "invalid_model_response"),
        (b'{"done":false,"message":{"role":"assistant"}}', "invalid_model_response"),
        (
            b'{"done":true,"done_reason":"length","message":{"role":"assistant","content":"partial"}}',
            "invalid_model_response",
        ),
        (
            b'{"done":true,"message":{"role":"assistant","tool_calls":[{"function":{"name":"pay","arguments":"bad"}}]}}',
            "invalid_model_response",
        ),
        (TimeoutError("timeout"), "model_connection_error"),
        (URLError("refused"), "model_connection_error"),
        (
            HTTPError("http://localhost", 404, "Missing model", {}, io.BytesIO()),
            "model_request_error",
        ),
    ],
    ids=["json", "unfinished", "truncated", "arguments", "timeout", "refused", "http"],
)
def test_ollama_failure_classification(monkeypatch, response, reason):
    def respond(request, *, timeout):
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(response)

    monkeypatch.setattr("driftguard_evals.runtime.ollama.urlopen", respond)
    with pytest.raises(ModelError) as error:
        OllamaModel().complete((), ())
    assert error.value.reason == reason


def test_ollama_observes_truncated_response_without_returning_partial_tool_calls(
    monkeypatch,
):
    response = b'{"done":true,"done_reason":"length","eval_count":512,"prompt_eval_count":219,"message":{"role":"assistant","content":"","tool_calls":[{"function":{"name":"pay","arguments":{}}}]}}'
    observed = []

    def respond(request, *, timeout):
        assert json.loads(request.data)["think"] is True
        return io.BytesIO(response)

    monkeypatch.setattr("driftguard_evals.runtime.ollama.urlopen", respond)
    model = OllamaModel(
        OllamaSettings(think=True),
        observe_response=lambda raw, elapsed: observed.append((raw, elapsed)),
    )
    assert model.settings()["think"] is True
    with pytest.raises(ModelError, match="generation limit"):
        model.complete((), ())
    assert len(observed) == 1
    assert observed[0][0] == response
    assert observed[0][1] >= 0
