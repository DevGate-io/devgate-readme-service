import json
import uuid

import httpx
import pytest

from app.domain.errors import UpstreamError, UpstreamNotFoundError
from app.infrastructure.clients import CatalogClient, IntegrationClient

INTEGRATION_ID = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
AUTH = "Bearer user-token"


class Upstream:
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


def _integration() -> IntegrationClient:
    return IntegrationClient("http://integration:8083/", timeout_s=5)


def _problem(status: int, detail: str) -> httpx.Response:
    """Spring ``ProblemDetail`` body as produced by integration-service."""
    return httpx.Response(status, json={"type": "about:blank", "status": status, "detail": detail})


@pytest.mark.asyncio
async def test_get_file_passes_query_and_original_authorization(mock_http) -> None:
    upstream = Upstream(httpx.Response(200, json={"content": "# Hi", "sha": "abc"}))
    mock_http(upstream)

    result = await _integration().get_file(
        INTEGRATION_ID, "acme/payments-api", "docs/README.md", "release/1", AUTH
    )

    assert result == {"content": "# Hi", "sha": "abc"}
    request = upstream.requests[0]
    assert request.url.path == f"/integrations/{INTEGRATION_ID}/repository/contents"
    assert dict(request.url.params) == {
        "project": "acme/payments-api",
        "path": "docs/README.md",
        "ref": "release/1",
    }
    assert request.headers["authorization"] == AUTH


@pytest.mark.asyncio
async def test_empty_authorization_sends_no_header(mock_http) -> None:
    upstream = Upstream(httpx.Response(200, json=[]))
    mock_http(upstream)

    await _integration().list_branches(INTEGRATION_ID, "acme/payments-api", "")

    assert "authorization" not in upstream.requests[0].headers


@pytest.mark.asyncio
async def test_missing_file_is_none_when_allowed(mock_http) -> None:
    mock_http(Upstream(_problem(404, "file_not_found")))

    result = await _integration().get_file(
        INTEGRATION_ID, "acme/x", "README.md", "main", AUTH, allow_not_found=True
    )

    assert result is None


@pytest.mark.asyncio
async def test_missing_file_raises_not_found_by_default(mock_http) -> None:
    mock_http(Upstream(_problem(404, "file_not_found")))

    with pytest.raises(UpstreamNotFoundError) as exc:
        await _integration().get_file(INTEGRATION_ID, "acme/x", "README.md", "main", AUTH)

    assert exc.value.status_code == 404
    assert "file_not_found" in str(exc.value)


@pytest.mark.asyncio
async def test_get_is_retried_once_on_server_error(mock_http, sleeps) -> None:
    upstream = Upstream(_problem(502, "bad gateway"), httpx.Response(200, json={"entries": []}))
    mock_http(upstream)

    result = await _integration().get_tree(INTEGRATION_ID, "acme/x", "main", AUTH)

    assert result == {"entries": []}
    assert len(upstream.requests) == 2
    assert sleeps == [0.25]


@pytest.mark.asyncio
async def test_get_server_error_after_retry_is_upstream_error(mock_http, sleeps) -> None:
    upstream = Upstream(_problem(503, "GitHub rate limit"))
    mock_http(upstream)

    with pytest.raises(UpstreamError) as exc:
        await _integration().get_tree(INTEGRATION_ID, "acme/x", "main", AUTH)

    assert exc.value.status_code == 503
    assert exc.value.detail == "GitHub rate limit"
    assert len(upstream.requests) == 2


@pytest.mark.asyncio
async def test_get_is_retried_on_network_error(mock_http, sleeps) -> None:
    upstream = Upstream(httpx.ConnectError("refused"), httpx.Response(200, json=[]))
    mock_http(upstream)

    assert await _integration().list_commits(INTEGRATION_ID, "acme/x", "main", AUTH) == []
    assert len(upstream.requests) == 2


@pytest.mark.asyncio
async def test_get_network_error_after_retry_is_status_zero(mock_http, sleeps) -> None:
    upstream = Upstream(httpx.ConnectError("refused"))
    mock_http(upstream)

    with pytest.raises(UpstreamError) as exc:
        await _integration().list_commits(INTEGRATION_ID, "acme/x", "main", AUTH)

    assert exc.value.status_code == 0
    assert len(upstream.requests) == 2


@pytest.mark.asyncio
async def test_commit_is_never_retried(mock_http, sleeps) -> None:
    """A repeated POST could create the commit twice, so only GETs are retried."""
    upstream = Upstream(httpx.ReadTimeout("slow"))
    mock_http(upstream)

    with pytest.raises(UpstreamError) as exc:
        await _commit(_integration())

    assert exc.value.status_code == 0
    assert len(upstream.requests) == 1
    assert sleeps == []


@pytest.mark.asyncio
async def test_commit_server_error_is_not_retried(mock_http, sleeps) -> None:
    upstream = Upstream(_problem(502, "GitHub отклонил коммит (HTTP 500)"))
    mock_http(upstream)

    with pytest.raises(UpstreamError) as exc:
        await _commit(_integration())

    assert exc.value.status_code == 502
    assert len(upstream.requests) == 1


async def _commit(client: IntegrationClient, expected_sha: str | None = "blob-sha"):
    return await client.commit_file(
        INTEGRATION_ID,
        AUTH,
        project="acme/payments-api",
        branch="release",
        path="README.md",
        content="# New\n",
        expected_content_sha=expected_sha,
        message="docs(readme): update [devgate-readme]",
        author_name="DevGate",
        author_email="devgate@devgate.local",
    )


@pytest.mark.asyncio
async def test_commit_request_body_checks_content_sha(mock_http) -> None:
    upstream = Upstream(httpx.Response(200, json={"commitSha": "c" * 40}))
    mock_http(upstream)

    result = await _commit(_integration())

    assert result == {"commitSha": "c" * 40}
    request = upstream.requests[0]
    assert request.method == "POST"
    assert request.url.path == f"/integrations/{INTEGRATION_ID}/repository/commit"
    assert request.headers["authorization"] == AUTH
    assert json.loads(request.content) == {
        "project": "acme/payments-api",
        "branch": "release",
        "path": "README.md",
        "content": "# New\n",
        "expectedContentSha": "blob-sha",
        "checkContentSha": True,
        "message": "docs(readme): update [devgate-readme]",
        "authorName": "DevGate",
        "authorEmail": "devgate@devgate.local",
    }


@pytest.mark.asyncio
async def test_commit_of_new_file_sends_explicit_null_sha(mock_http) -> None:
    """``null`` means "the file must not exist"; the key must still be present."""
    upstream = Upstream(httpx.Response(200, json={"commitSha": "c" * 40}))
    mock_http(upstream)

    await _commit(_integration(), expected_sha=None)

    body = json.loads(upstream.requests[0].content)
    assert "expectedContentSha" in body
    assert body["expectedContentSha"] is None
    assert body["checkContentSha"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("detail", ["content_conflict", "branch_protected"])
async def test_commit_conflict_carries_integration_error_code(mock_http, detail) -> None:
    mock_http(Upstream(_problem(409, detail)))

    with pytest.raises(UpstreamError) as exc:
        await _commit(_integration())

    assert exc.value.status_code == 409
    assert exc.value.detail == detail


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="plain text failure"),
        httpx.Response(500, json={"unexpected": "shape"}),
    ],
)
async def test_error_without_known_json_keys_falls_back_to_body(
    mock_http, sleeps, response
) -> None:
    mock_http(Upstream(response))

    with pytest.raises(UpstreamError) as exc:
        await _integration().get_tree(INTEGRATION_ID, "acme/x", "main", AUTH)

    assert exc.value.status_code == 500
    assert exc.value.detail


@pytest.mark.asyncio
async def test_invalid_json_success_body_is_upstream_error(mock_http) -> None:
    mock_http(Upstream(httpx.Response(200, text="<html>not json</html>")))

    with pytest.raises(UpstreamError, match="invalid JSON"):
        await _integration().get_tree(INTEGRATION_ID, "acme/x", "main", AUTH)


@pytest.mark.asyncio
async def test_unexpected_payload_shape_is_bad_gateway(mock_http) -> None:
    mock_http(Upstream(httpx.Response(200, json=["not", "a", "tree"])))

    with pytest.raises(UpstreamError) as exc:
        await _integration().get_tree(INTEGRATION_ID, "acme/x", "main", AUTH)

    assert exc.value.status_code == 502


@pytest.mark.asyncio
async def test_list_endpoints_tolerate_non_list_payload(mock_http) -> None:
    mock_http(Upstream(httpx.Response(204)))

    assert await _integration().list_branches(INTEGRATION_ID, "acme/x", AUTH) == []


@pytest.mark.asyncio
async def test_catalog_missing_team_is_empty_dict(mock_http) -> None:
    mock_http(Upstream(_problem(404, "team not found")))
    client = CatalogClient("http://core:8092", timeout_s=5)

    assert await client.get_team(uuid.uuid4(), AUTH) == {}


@pytest.mark.asyncio
async def test_catalog_missing_service_is_not_found(mock_http) -> None:
    mock_http(Upstream(_problem(404, "service not found")))
    client = CatalogClient("http://core:8092", timeout_s=5)

    with pytest.raises(UpstreamNotFoundError):
        await client.get_service(uuid.uuid4(), AUTH)
