import time

import httpx
import pytest
from httpx_retries import Retry

from job_radar.client import build_client

URL = "https://example.com/x"


def fast_retry(max_wait: float = 0.05) -> Retry:
    return Retry(
        total=3,
        backoff_factor=0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
        respect_retry_after_header=True,
        max_backoff_wait=max_wait,
    )


def client_for(responses: list[httpx.Response], retry: Retry | None = None):
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return responses[min(len(calls), len(responses)) - 1]

    return build_client(httpx.MockTransport(handler), retry or fast_retry()), calls


def test_429_then_200_succeeds_after_retry():
    client, calls = client_for([httpx.Response(429), httpx.Response(200, text="ok")])
    resp = client.get(URL)
    assert resp.text == "ok"
    assert len(calls) == 2


def test_429_forever_stops_after_total_retries():
    client, calls = client_for([httpx.Response(429)])
    resp = client.get(URL)
    assert len(calls) == 4  # 1 attempt + total=3 retries
    with pytest.raises(httpx.HTTPStatusError) as exc:
        resp.raise_for_status()
    assert exc.value.response.status_code == 429


def test_500_is_retried_and_404_is_not():
    client, calls = client_for([httpx.Response(500), httpx.Response(200)])
    assert client.get(URL).status_code == 200
    assert len(calls) == 2

    client, calls = client_for([httpx.Response(404)])
    assert client.get(URL).status_code == 404
    assert len(calls) == 1


def test_post_is_retried():
    client, calls = client_for([httpx.Response(503), httpx.Response(200)])
    assert client.post(URL, json={}).status_code == 200
    assert len(calls) == 2


def test_huge_retry_after_is_capped():
    client, calls = client_for(
        [httpx.Response(429, headers={"Retry-After": "3600"}), httpx.Response(200)]
    )
    start = time.monotonic()
    assert client.get(URL).status_code == 200
    assert time.monotonic() - start < 5
    assert len(calls) == 2


def test_default_client_keeps_headers_and_redirects():
    from job_radar.client import HTTP

    assert "Mozilla" in HTTP.headers["User-Agent"]
    assert HTTP.follow_redirects is True


def test_default_retry_caps_huge_retry_after_at_30s(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("httpx_retries.retry.time.sleep", sleeps.append)
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "3600"})
        return httpx.Response(200, text="ok")

    client = build_client(httpx.MockTransport(handler))
    assert client.get(URL).text == "ok"
    assert sleeps == [30.0]
