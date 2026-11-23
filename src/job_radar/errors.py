import json

import httpx
from pydantic import ValidationError


def _host(exc: httpx.RequestError) -> str | None:
    try:
        return exc.request.url.host
    except RuntimeError:  # httpx raises if no request was attached
        return None


def describe_error(exc: Exception) -> str:
    """One readable line for the email footer, instead of a bare repr or an empty message."""
    if isinstance(exc, httpx.HTTPStatusError):
        resp = exc.response
        text = f"{resp.status_code} {resp.reason_phrase} from {exc.request.url.host}"
        if resp.status_code == 429 or resp.status_code >= 500:
            text += " after retries"
        return text
    if isinstance(exc, httpx.TransportError) and (host := _host(exc)):
        if isinstance(exc, httpx.TimeoutException):
            return f"timed out reaching {host}"
        return f"could not reach {host}: {type(exc).__name__}"
    if isinstance(exc, json.JSONDecodeError):
        return "response was not valid JSON (endpoint may be down or blocking requests)"
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        path = ".".join(str(part) for part in first["loc"])
        return f"response shape changed: {path}: {first['msg']}"
    return str(exc) or type(exc).__name__
