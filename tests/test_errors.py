import json

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from job_radar.errors import describe_error

REQ = httpx.Request("GET", "https://careers.qualcomm.com/api/x")


def status_error(code: int) -> httpx.HTTPStatusError:
    resp = httpx.Response(code, request=REQ)
    try:
        resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        return e
    raise AssertionError("expected an error status")


def test_429_names_status_host_and_retries():
    assert (
        describe_error(status_error(429))
        == "429 Too Many Requests from careers.qualcomm.com after retries"
    )


def test_5xx_mentions_retries():
    assert (
        describe_error(status_error(503))
        == "503 Service Unavailable from careers.qualcomm.com after retries"
    )


def test_404_does_not_mention_retries():
    assert (
        describe_error(status_error(404)) == "404 Not Found from careers.qualcomm.com"
    )


def test_timeout_has_empty_str_but_names_host():
    exc = httpx.ReadTimeout("", request=REQ)
    assert describe_error(exc) == "timed out reaching careers.qualcomm.com"


def test_other_transport_error_names_host_and_kind():
    exc = httpx.ConnectError("boom", request=REQ)
    assert describe_error(exc) == "could not reach careers.qualcomm.com: ConnectError"


def test_non_json_body():
    with pytest.raises(json.JSONDecodeError) as exc:
        json.loads("<html>maintenance</html>")
    assert describe_error(exc.value) == (
        "response was not valid JSON (endpoint may be down or blocking requests)"
    )


def test_validation_error_shows_first_path_and_message():
    class Pos(BaseModel):
        name: str

    class Data(BaseModel):
        positions: list[Pos]

    class Resp(BaseModel):
        data: Data

    with pytest.raises(ValidationError) as exc:
        Resp.model_validate({"data": {"positions": [{"id": 1}]}})
    assert (
        describe_error(exc.value)
        == "response shape changed: data.positions.0.name: Field required"
    )


def test_other_exceptions_keep_message_or_class_name():
    assert describe_error(RuntimeError("key expired")) == "key expired"
    assert describe_error(RuntimeError()) == "RuntimeError"


def test_httpx_error_without_request_falls_back_to_class_name():
    assert describe_error(httpx.ReadTimeout("")) == "ReadTimeout"
