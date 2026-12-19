"""The PortWatch client retries passing failures and still reports lasting ones."""

from __future__ import annotations

import httpx
import pytest
import respx

from logjam.config import settings
from logjam.ingest.arcgis import query_all

URL = "https://example.test/query"
BAD = {"error": {"code": 400, "message": "Cannot perform query."}}
GOOD = {"features": [{"attributes": {"n": 1}}]}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "http_retry_wait_s", 0.0)


@respx.mock
def test_recovers_after_passing_errors() -> None:
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(200, json=BAD),
            httpx.Response(503),
            httpx.Response(200, json=GOOD),
        ]
    )
    assert list(query_all(URL)) == [{"n": 1}]
    assert route.call_count == 3


@respx.mock
def test_gives_up_after_the_last_attempt() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BAD))
    with pytest.raises(RuntimeError, match="ArcGIS error"):
        list(query_all(URL))
    assert route.call_count == settings.http_attempts


@respx.mock
def test_does_not_retry_a_missing_page() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(404))
    with pytest.raises(httpx.HTTPStatusError):
        list(query_all(URL))
    assert route.call_count == 1
