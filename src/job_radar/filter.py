import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import groq
from pydantic import BaseModel, model_validator

from job_radar.errors import describe_error

DEFAULT_PREFERENCES_PATH = Path(__file__).resolve().parents[2] / "preferences.md"
_CHUNK_SIZE = 200

_DROP_RE = re.compile(
    r"\b("
    r"senior|sr|lead|team\s*lead|tech\s*lead|principal|staff|architect|manager|director|head\s+of|vp|vice\s+president|chief|expert"
    r"|hr|human\s+resources|recruiter|recruiting|talent\s+acquisition|payroll"
    r"|finance|financial|accountant|accounting|controlling|cost\s+controller|tax|(?<!security\s)(?<!it\s)audit|treasury"
    r"|procurement|purchasing|buyer|einkauf"
    r"|legal|counsel|paralegal"
    r"|sales|account\s+executive|marketing|copywriter"
    r"|logistics|supply\s+chain|(?<!data[\s-])warehouse|customs"
    r"|mechanical|electrical\s+design|wiring|harness|manufacturing(?!\s+(?:it|software|execution|systems)\b)|production\s+planner|plant(?!\s+(?:it|software)\b)|facility|receptionist|assistant\s+to"
    r"|embedded|firmware|autosar|microcontrollers?|mcu|ecu|(?:free)?rtos|fpga"
    r"|german\s+speaker|with\s+german|german\s+language"
    r")\b",
    re.IGNORECASE,
)

_SYSTEM_SUFFIX = (
    "\n\nReturn ONLY a JSON object with two integer arrays: "
    '{"best": [<index>, ...], "other": [<index>, ...]}. '
    "Each index corresponds to a numbered job in the user prompt. "
    "Omit indices of jobs that should be dropped."
)


def regex_prefilter(jobs: list[dict]) -> list[dict]:
    """Drop jobs whose title matches excluded seniority, department, embedded, or language terms."""
    return [j for j in jobs if not _DROP_RE.search(j["title"])]


class LlmTiers(BaseModel):
    """The model's answer: indices into the numbered job list."""

    best: list[Any] | None = None
    other: list[Any] | None = None

    @model_validator(mode="after")
    def _has_a_tier(self) -> "LlmTiers":
        if not self.model_fields_set & {"best", "other"}:
            raise ValueError("LLM response JSON missing 'best'/'other' keys")
        return self


def _client() -> groq.Groq:
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        raise RuntimeError("LLM_API_KEY not set")
    # The SDK appends /openai/v1 itself; older configs include it in LLM_BASE_URL.
    base_url = (
        (os.environ.get("LLM_BASE_URL") or "").rstrip("/").removesuffix("/openai/v1")
    )
    return groq.Groq(
        api_key=api_key, base_url=base_url or None, max_retries=3, timeout=30
    )


def _classify(client: groq.Groq, payload: dict) -> LlmTiers:
    """One chunk. Groq sometimes fails JSON mode at random, so that one 400 gets a second try."""
    try:
        resp = client.chat.completions.create(**payload)
    except groq.BadRequestError as e:
        if _error_code(e) != "json_validate_failed":
            raise
        resp = client.chat.completions.create(**payload)
    content = resp.choices[0].message.content
    if content is None:
        raise ValueError("LLM returned empty content")
    return LlmTiers.model_validate(json.loads(content))


def _error_code(exc: groq.APIStatusError) -> str | None:
    error = exc.body.get("error") if isinstance(exc.body, dict) else None
    return error.get("code") if isinstance(error, dict) else None


def describe_llm_error(exc: Exception) -> str:
    """One readable line per Groq failure class."""
    if isinstance(exc, groq.RateLimitError):
        retry_after = exc.response.headers.get("retry-after") or "?"
        return f"rate limited (429) after retries; retry-after={retry_after}s"
    if isinstance(exc, groq.BadRequestError):
        error = exc.body.get("error") if isinstance(exc.body, dict) else None
        if isinstance(error, dict):
            return f"bad request: {error.get('code')}: {error.get('message')}"
        return f"bad request: {exc.message}"
    if isinstance(exc, groq.APIConnectionError):
        cause = (
            (str(exc.__cause__) if exc.__cause__ else "")
            or (type(exc.__cause__).__name__ if exc.__cause__ else "")
            or exc.message
        )
        return f"could not reach Groq: {cause}"
    if isinstance(exc, groq.APIStatusError):
        return f"Groq {exc.status_code}: {exc.message}"
    return describe_error(exc)


def llm_filter(jobs: list[dict], preferences: str) -> dict[str, list[dict]]:
    """Classify jobs into 'best' and 'other' tiers via the Groq API."""
    if not jobs:
        return {"best": [], "other": []}
    client = _client()
    model = os.environ.get("LLM_MODEL") or "openai/gpt-oss-120b"

    best: list[dict] = []
    other: list[dict] = []
    # Batch in chunks of 200 to stay comfortably under Groq's 12,000 TPM free-tier limit.
    for start in range(0, len(jobs), _CHUNK_SIZE):
        chunk = jobs[start : start + _CHUNK_SIZE]
        lines = "\n".join(
            f"{idx}: [{j['company']}] {j['title']} ({j['location']})"
            for idx, j in enumerate(chunk)
        )
        parsed = _classify(
            client,
            {
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": preferences.strip() + _SYSTEM_SUFFIX},
                    {"role": "user", "content": lines},
                ],
            },
        )
        seen_in_chunk: set[int] = set()
        for raw_indices, target in ((parsed.best, best), (parsed.other, other)):
            for idx in raw_indices or []:
                # bool is a subclass of int in Python; exclude it explicitly.
                if (
                    isinstance(idx, int)
                    and not isinstance(idx, bool)
                    and 0 <= idx < len(chunk)
                    and idx not in seen_in_chunk
                ):
                    seen_in_chunk.add(idx)
                    target.append(chunk[idx])
    return {"best": best, "other": other}


def filter_jobs(
    jobs: list[dict],
    preferences_path: Path = DEFAULT_PREFERENCES_PATH,
) -> tuple[dict[str, list[dict]], list[str]]:
    """Apply regex prefiltering and LLM tiering, falling back to 'other' on LLM failure."""
    surviving = regex_prefilter(jobs)
    notes: list[str] = []
    if not surviving:
        tiered = {"best": [], "other": []}
    else:
        try:
            preferences = preferences_path.read_text(encoding="utf-8")
            tiered = llm_filter(surviving, preferences)
        except Exception as e:  # noqa: BLE001
            print(f"llm filter: {e!r}", file=sys.stderr)
            notes.append(f"llm filter broke: {describe_llm_error(e)}")
            tiered = {"best": [], "other": surviving}
    print(
        f"filter: {len(jobs)} total -> {len(surviving)} after regex -> "
        f"{len(tiered['best'])} best, {len(tiered['other'])} other"
    )
    return tiered, notes
