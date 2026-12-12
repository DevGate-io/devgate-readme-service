import json

import httpx
import pytest

from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig
from app.infrastructure.llm import (
    AnthropicAdapter,
    LlmHttpOptions,
    OllamaAdapter,
    OpenAiCompatibleAdapter,
)

OLLAMA = LlmConfig(kind="ollama", base_url="http://ollama:11434", model="qwen")
OPENAI = LlmConfig(kind="openai", base_url="https://api.example.com", model="gpt", api_key="sk-1")


def _ollama_ok(content: str = "# Title") -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})


def _openai_ok(content: str = "# Title") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


class Recorder:
    """MockTransport handler that replays ``responses`` (exceptions are raised)."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self._responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def json_bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


# ---- Ollama ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_chat_builds_native_request(mock_http) -> None:
    handler = Recorder(_ollama_ok("# Hello"))
    mock_http(handler)
    adapter = OllamaAdapter(LlmHttpOptions(temperature=0.1, max_output_tokens=512))

    result = await adapter.chat(OLLAMA, "system prompt", "user prompt")

    assert result == "# Hello"
    request = handler.requests[0]
    assert str(request.url) == "http://ollama:11434/api/chat"
    assert "authorization" not in request.headers
    assert handler.json_bodies[0] == {
        "model": "qwen",
        "messages": [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "user prompt"},
        ],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 512},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("base", ["http://ollama:11434/", "http://ollama:11434/v1"])
async def test_ollama_base_url_with_v1_or_trailing_slash(mock_http, base) -> None:
    handler = Recorder(_ollama_ok())
    mock_http(handler)
    config = LlmConfig(kind="ollama", base_url=base, model="qwen")

    await OllamaAdapter(LlmHttpOptions()).chat(config, "s", "u")

    assert str(handler.requests[0].url) == "http://ollama:11434/api/chat"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [{"message": {"content": "   "}}, {"message": {}}, {"message": "oops"}, {}],
)
async def test_ollama_empty_response_is_an_error(mock_http, payload) -> None:
    mock_http(Recorder(httpx.Response(200, json=payload)))

    with pytest.raises(LlmError, match="empty response"):
        await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")


@pytest.mark.asyncio
async def test_ollama_ping(mock_http) -> None:
    handler = Recorder(httpx.Response(200, json={"models": []}))
    mock_http(handler)

    assert await OllamaAdapter(LlmHttpOptions()).ping(OLLAMA) == (True, None)
    assert str(handler.requests[0].url) == "http://ollama:11434/api/tags"


@pytest.mark.asyncio
async def test_ping_reports_http_error_and_network_failure(mock_http) -> None:
    adapter = OllamaAdapter(LlmHttpOptions())

    mock_http(Recorder(httpx.Response(503, text="model loading")))
    ok, detail = await adapter.ping(OLLAMA)
    assert ok is False
    assert detail is not None and "HTTP 503" in detail and "model loading" in detail

    mock_http(Recorder(httpx.ConnectError("connection refused")))
    ok, detail = await adapter.ping(OLLAMA)
    assert ok is False
    assert detail == "connection refused"


# ---- OpenAI-compatible ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_openai_chat_builds_chat_completions_request(mock_http) -> None:
    handler = Recorder(_openai_ok("# From OpenAI"))
    mock_http(handler)
    adapter = OpenAiCompatibleAdapter(LlmHttpOptions(temperature=0.3, max_output_tokens=256))

    result = await adapter.chat(OPENAI, "sys", "usr")

    assert result == "# From OpenAI"
    request = handler.requests[0]
    assert str(request.url) == "https://api.example.com/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-1"
    body = handler.json_bodies[0]
    assert body["model"] == "gpt"
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["temperature"] == 0.3
    assert body["max_tokens"] == 256
    assert body["stream"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("base", ["https://api.example.com/v1", "https://api.example.com/v1/"])
async def test_openai_does_not_duplicate_v1(mock_http, base) -> None:
    handler = Recorder(_openai_ok())
    mock_http(handler)
    config = LlmConfig(kind="openai", base_url=base, model="gpt", api_key="k")

    await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(config, "s", "u")

    assert str(handler.requests[0].url) == "https://api.example.com/v1/chat/completions"


@pytest.mark.asyncio
async def test_openai_without_api_key_sends_no_authorization(mock_http) -> None:
    handler = Recorder(_openai_ok())
    mock_http(handler)
    config = LlmConfig(kind="openai", base_url="http://vllm:8000", model="m")

    await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(config, "s", "u")

    assert "authorization" not in handler.requests[0].headers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"choices": []}, "no choices"),
        ({}, "no choices"),
        ({"choices": [{"message": {"content": ""}}]}, "empty response"),
        ({"choices": [{"message": None}]}, "empty response"),
        ({"choices": ["bad"]}, "empty response"),
    ],
)
async def test_openai_bad_payload_is_an_error(mock_http, payload, message) -> None:
    mock_http(Recorder(httpx.Response(200, json=payload)))

    with pytest.raises(LlmError, match=message):
        await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(OPENAI, "s", "u")


@pytest.mark.asyncio
async def test_openai_ping_sends_key_to_models_endpoint(mock_http) -> None:
    handler = Recorder(httpx.Response(200, json={"data": []}))
    mock_http(handler)

    assert await OpenAiCompatibleAdapter(LlmHttpOptions()).ping(OPENAI) == (True, None)
    request = handler.requests[0]
    assert str(request.url) == "https://api.example.com/v1/models"
    assert request.headers["authorization"] == "Bearer sk-1"


# ---- retry / error mapping (shared HttpLlmAdapter behaviour) --------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_transient_status_is_retried_once(mock_http, sleeps, status) -> None:
    handler = Recorder(httpx.Response(status), _ollama_ok("# Recovered"))
    mock_http(handler)

    result = await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")

    assert result == "# Recovered"
    assert len(handler.requests) == 2


@pytest.mark.asyncio
async def test_persistent_server_error_is_retryable_llm_error(mock_http, sleeps) -> None:
    handler = Recorder(httpx.Response(503))
    mock_http(handler)

    with pytest.raises(LlmError, match="HTTP 503") as exc:
        await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")

    assert exc.value.retryable is True
    assert len(handler.requests) == 2  # one retry, not more


@pytest.mark.asyncio
async def test_retry_after_header_is_honoured_and_capped(mock_http, sleeps) -> None:
    mock_http(Recorder(httpx.Response(429, headers={"Retry-After": "3"}), _openai_ok()))
    await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(OPENAI, "s", "u")
    assert sleeps == [3.0]

    sleeps.clear()
    mock_http(Recorder(httpx.Response(429, headers={"Retry-After": "600"}), _openai_ok()))
    await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(OPENAI, "s", "u")
    assert sleeps == [10]


@pytest.mark.asyncio
async def test_invalid_retry_after_is_ignored(mock_http, sleeps) -> None:
    mock_http(Recorder(httpx.Response(429, headers={"Retry-After": "soon"}), _openai_ok()))

    await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(OPENAI, "s", "u")

    assert sleeps == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_credentials_are_not_retried(mock_http, status) -> None:
    handler = Recorder(httpx.Response(status, text="nope"))
    mock_http(handler)

    with pytest.raises(LlmError, match="rejected the credentials") as exc:
        await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(OPENAI, "s", "u")

    assert exc.value.retryable is False
    assert len(handler.requests) == 1
    assert "sk-1" not in str(exc.value)


@pytest.mark.asyncio
async def test_client_error_is_not_retried_and_includes_body(mock_http) -> None:
    handler = Recorder(httpx.Response(400, text="model not found"))
    mock_http(handler)

    with pytest.raises(LlmError, match="HTTP 400: model not found") as exc:
        await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")

    assert exc.value.retryable is False
    assert len(handler.requests) == 1


@pytest.mark.asyncio
async def test_timeout_is_retried_then_reported(mock_http) -> None:
    handler = Recorder(httpx.ReadTimeout("slow"))
    mock_http(handler)

    with pytest.raises(LlmError, match="timed out") as exc:
        await OllamaAdapter(LlmHttpOptions(timeout_s=1)).chat(OLLAMA, "s", "u")

    assert exc.value.retryable is True
    assert len(handler.requests) == 2


@pytest.mark.asyncio
async def test_timeout_then_success(mock_http) -> None:
    handler = Recorder(httpx.ReadTimeout("slow"), _ollama_ok("# Ok"))
    mock_http(handler)

    assert await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u") == "# Ok"
    assert len(handler.requests) == 2


@pytest.mark.asyncio
async def test_connection_error_is_retried_then_reported(mock_http) -> None:
    handler = Recorder(httpx.ConnectError("refused"))
    mock_http(handler)

    with pytest.raises(LlmError, match="request failed: refused") as exc:
        await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")

    assert exc.value.retryable is True
    assert len(handler.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(200, text="<html>gateway</html>"), "invalid JSON"),
        (httpx.Response(200, json=["not", "an", "object"]), "unexpected payload"),
    ],
)
async def test_unparseable_success_body_is_an_error(mock_http, response, message) -> None:
    mock_http(Recorder(response))

    with pytest.raises(LlmError, match=message):
        await OllamaAdapter(LlmHttpOptions()).chat(OLLAMA, "s", "u")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter_type", "kind", "base_url", "path", "payload", "authorization"),
    [
        (
            OpenAiCompatibleAdapter,
            "openai",
            "https://provider.test/inference",
            "/inference/v1/models",
            {"data": [{"id": "second"}, {"id": "first"}, {"id": "first"}]},
            "Bearer api-key",
        ),
        (
            OllamaAdapter,
            "ollama",
            "http://ollama.test:11434/v1",
            "/api/tags",
            {"models": [{"name": "second"}, {"name": "first"}]},
            None,
        ),
    ],
)
async def test_list_models(mock_http, adapter_type, kind, base_url, path, payload, authorization):
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == path
        assert request.headers.get("authorization") == authorization
        return httpx.Response(200, json=payload)

    mock_http(handler)
    config = LlmConfig(kind=kind, base_url=base_url, model="", api_key="api-key")
    assert await adapter_type(LlmHttpOptions()).list_models(config) == ["first", "second"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter_type", "kind", "model_payload", "chat_reply"),
    [
        (OpenAiCompatibleAdapter, "openai", {"data": [{"id": "m"}]}, _openai_ok),
        (OllamaAdapter, "ollama", {"models": [{"name": "m"}]}, _ollama_ok),
    ],
)
async def test_custom_key_header_used_for_all_requests(
    mock_http, adapter_type, kind, model_payload, chat_reply
):
    calls = []

    def handler(request):
        calls.append(request.method)
        assert request.headers["x-api-key"] == "raw-key"
        assert "authorization" not in request.headers
        if request.method == "POST":
            assert request.headers["content-type"] == "application/json"
            return chat_reply()
        return httpx.Response(200, json=model_payload)

    mock_http(handler)
    config = LlmConfig(
        kind=kind,
        base_url="https://provider.test",
        model="m",
        api_key="raw-key",
        api_key_header="X-API-Key",
    )
    adapter = adapter_type(LlmHttpOptions())
    assert await adapter.list_models(config) == ["m"]
    assert await adapter.ping(config) == (True, None)
    assert await adapter.chat(config, "system", "user") == "# Title"
    assert calls == ["GET", "GET", "POST"]


@pytest.mark.asyncio
async def test_openai_uses_custom_chat_path_with_base_prefix(mock_http):
    def handler(request):
        assert request.url.path == "/proxy/custom/completions"
        return _openai_ok()

    mock_http(handler)
    config = LlmConfig(
        kind="openai",
        base_url="https://provider.test/proxy",
        model="m",
        chat_path="/custom/completions",
    )
    assert (
        await OpenAiCompatibleAdapter(LlmHttpOptions()).chat(config, "rules", "hello") == "# Title"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "chat_path", "expected_path"),
    [
        ("https://provider.test/proxy/anthropic", None, "/proxy/anthropic/v1/messages"),
        ("https://provider.test/proxy/anthropic/v1/", None, "/proxy/anthropic/v1/messages"),
        (
            "https://provider.test/proxy/anthropic",
            "/custom/messages",
            "/proxy/anthropic/custom/messages",
        ),
    ],
)
async def test_anthropic_messages_uses_native_format(
    mock_http, base_url, chat_path, expected_path
):
    def handler(request):
        assert request.url.path == expected_path
        assert request.headers["x-api-key"] == "test-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert "authorization" not in request.headers
        assert json.loads(request.content) == {
            "model": "claude",
            "system": "rules",
            "max_tokens": 1024,
            "messages": [{"role": "user", "content": "hello"}],
            "stream": False,
        }
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "thinking", "thinking": "ignored"},
                    {"type": "text", "text": "# Title"},
                    {"type": "text", "text": "Text"},
                ]
            },
        )

    mock_http(handler)
    config = LlmConfig(
        kind="anthropic",
        base_url=base_url,
        model="claude",
        api_key="test-key",
        chat_path=chat_path,
    )
    adapter = AnthropicAdapter(LlmHttpOptions(max_output_tokens=1024))
    assert await adapter.chat(config, "rules", "hello") == "# Title\nText"


@pytest.mark.asyncio
async def test_anthropic_catalog_uses_standard_path_and_version(mock_http):
    def handler(request):
        assert request.url.path == "/proxy/v1/models"
        assert request.headers["custom-api-key"] == "test-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(200, json={"data": [{"id": "claude"}]})

    mock_http(handler)
    config = LlmConfig(
        kind="anthropic",
        base_url="https://provider.test/proxy",
        model="claude",
        api_key="test-key",
        api_key_header="custom-api-key",
        chat_path="/custom/messages",
    )
    adapter = AnthropicAdapter(LlmHttpOptions())
    assert await adapter.list_models(config) == ["claude"]
    assert await adapter.ping(config) == (True, None)
