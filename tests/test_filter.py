import groq
import httpx
import pytest
from helpers import fake_groq, job

from job_radar.filter import (
    DEFAULT_PREFERENCES_PATH,
    _client,
    filter_jobs,
    llm_filter,
    regex_prefilter,
)


@pytest.fixture(autouse=True)
def _clean_llm_env(monkeypatch):
    for var in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)


def titled_job(id: str, title: str, company: str = "Nokia") -> dict:
    return {**job(id, company), "title": title}


@pytest.mark.parametrize(
    "title",
    [
        "Software Engineer Intern",
        "Working Student Python & AI (m/f/d)",
        "Werkstudent Softwareentwicklung (m/w/d)",
        "Junior Backend Developer (Python/FastAPI)",
        "Full Stack Engineer (TypeScript / React)",
        "AI / Machine Learning Engineer",
        "Data Engineer (Python, SQL)",
        "Data Warehouse Engineer",
        "Data-Warehouse Engineer",
        "Security Audit Intern",
        "Plant IT Working Student",
        "Manufacturing Software Engineer",
        "Domain Controller Software Engineer",
        "Rust Systems Programmer",
        "AI Embeddings Engineer",
        "Manufacturing Execution Systems Engineer",
        "Platform & Threading Engineer",
        "Syntax & Compiler Engineer",
        "Software Developer (SRL)",
        "MVP Backend Engineer",
    ],
)
def test_regex_prefilter_keeps_target_roles(title):
    j = titled_job("1", title)
    assert regex_prefilter([j]) == [j]


@pytest.mark.parametrize(
    "title",
    [
        "Senior Software Engineer",
        "Sr. Backend Developer",
        "Lead Data Engineer",
        "Team Lead Software Development",
        "Tech Lead Java",
        "Principal Systems Architect",
        "Staff Software Engineer",
        "Solution Architect",
        "Engineering Manager",
        "Director of Engineering",
        "Head of IT",
        "VP of Engineering",
        "HR Specialist",
        "Talent Acquisition Partner",
        "Junior Accountant",
        "Financial Controller",
        "Procurement Specialist",
        "Sachbearbeiter Einkauf (m/w/d)",
        "Legal Counsel",
        "Sales Representative",
        "Marketing Specialist",
        "Supply Chain Planner",
        "Warehouse Manager",
        "Mechanical Design Engineer",
        "Manufacturing Engineer",
        "IT Support Specialist with German",
        "Helpdesk Analyst (German Speaker)",
        "Embedded C++ Developer",
        "Firmware Engineer",
        "AUTOSAR Software Developer",
        "Microcontroller Software Intern",
        "MCU Software Engineer",
        "ECU Integration Engineer",
        "RTOS Engineer",
        "FreeRTOS Developer",
        "FPGA Design Engineer",
    ],
)
def test_regex_prefilter_drops_excluded_roles(title):
    assert regex_prefilter([titled_job("1", title)]) == []


REQ = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def use(monkeypatch, client):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr("job_radar.filter._client", lambda: client)
    return client


def test_llm_filter_empty_jobs_skips_http():
    assert llm_filter([], "prefs") == {"best": [], "other": []}


def test_llm_filter_classifies_and_deduplicates_indices(monkeypatch):
    client = use(
        monkeypatch,
        fake_groq('{"best": [0, 0, 99, "bad", true], "other": [0, 2, -1]}'),
    )
    j0 = titled_job("1", "Software Engineer Intern", "Nokia")
    j1 = titled_job("2", "SAP FI Consultant", "SAP")
    j2 = titled_job("3", "Embedded C Developer", "Bosch")

    res = llm_filter([j0, j1, j2], "my preferences")
    assert res == {"best": [j0], "other": [j2]}
    assert len(client.calls) == 1
    kwargs = client.calls[0]
    assert kwargs["model"] == "openai/gpt-oss-120b"
    assert kwargs["temperature"] == 0
    assert kwargs["response_format"] == {"type": "json_object"}
    user = kwargs["messages"][1]["content"]
    assert "0: [Nokia] Software Engineer Intern (Timișoara)" in user
    assert "u1" not in user


def test_llm_filter_empty_model_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "")
    client = use(monkeypatch, fake_groq('{"best": [0], "other": []}'))
    j0 = titled_job("1", "Software Engineer Intern", "Nokia")
    assert llm_filter([j0], "prefs") == {"best": [j0], "other": []}
    assert client.calls[0]["model"] == "openai/gpt-oss-120b"


def test_llm_filter_uses_custom_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "custom-model")
    client = use(monkeypatch, fake_groq('{"best": [], "other": []}'))
    llm_filter([titled_job("1", "Developer")], "prefs")
    assert client.calls[0]["model"] == "custom-model"


def test_llm_filter_chunks_over_200_jobs(monkeypatch):
    client = use(
        monkeypatch,
        fake_groq('{"best": [0], "other": [1]}', '{"best": [0], "other": [1]}'),
    )
    jobs = [titled_job(str(i), f"Developer {i}") for i in range(205)]
    res = llm_filter(jobs, "prefs")
    assert len(client.calls) == 2
    assert [j["id"] for j in res["best"]] == ["0", "200"]
    assert [j["id"] for j in res["other"]] == ["1", "201"]


def test_filter_jobs_zero_survivors_skips_llm_and_preferences(tmp_path, capsys):
    j_drop = titled_job("1", "Senior HR Manager", "Nokia")

    tiered, notes = filter_jobs([j_drop], preferences_path=tmp_path / "missing.md")
    assert tiered == {"best": [], "other": []}
    assert notes == []
    assert (
        "filter: 1 total -> 0 after regex -> 0 best, 0 other" in capsys.readouterr().out
    )


def test_filter_jobs_fallback_when_api_key_missing(capsys):
    j_keep = titled_job("1", "Python Intern", "Nokia")
    j_drop = titled_job("2", "Senior HR Manager", "Nokia")
    tiered, notes = filter_jobs([j_keep, j_drop])
    assert tiered == {"best": [], "other": [j_keep]}
    assert len(notes) == 1
    assert notes[0].startswith("llm filter broke:")
    assert (
        "filter: 2 total -> 1 after regex -> 0 best, 1 other" in capsys.readouterr().out
    )


def test_missing_api_key_never_builds_client(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("Groq() must not be constructed without a key")

    monkeypatch.setattr("job_radar.filter.groq.Groq", boom)
    _tiered, notes = filter_jobs([titled_job("1", "Python Intern")])
    assert notes == ["llm filter broke: LLM_API_KEY not set"]


def test_filter_jobs_fallback_on_malformed_llm_json(monkeypatch):
    use(monkeypatch, fake_groq("not json"))
    j_keep = titled_job("1", "Python Intern", "Nokia")
    tiered, notes = filter_jobs([j_keep])
    assert tiered == {"best": [], "other": [j_keep]}
    assert len(notes) == 1
    assert notes[0].startswith("llm filter broke:")


@pytest.mark.parametrize(
    "content",
    [
        '{"error": "rate limit"}',
        '{"best_matches": [0]}',
        '{"best": "0, 1", "other": "2"}',
        "[0, 1]",
    ],
)
def test_filter_jobs_fallback_on_wrong_schema_json(monkeypatch, content):
    use(monkeypatch, fake_groq(content))
    j_keep = titled_job("1", "Python Intern", "Nokia")
    tiered, notes = filter_jobs([j_keep])
    assert tiered == {"best": [], "other": [j_keep]}
    assert len(notes) == 1
    assert notes[0].startswith("llm filter broke:")


def test_filter_jobs_fallback_with_empty_exception_message_uses_class_name(
    monkeypatch,
):
    use(monkeypatch, fake_groq(httpx.ReadTimeout("")))
    j_keep = titled_job("1", "Python Intern", "Nokia")
    tiered, notes = filter_jobs([j_keep])
    assert tiered == {"best": [], "other": [j_keep]}
    assert notes == ["llm filter broke: ReadTimeout"]


def test_default_preferences_file_exists():
    assert DEFAULT_PREFERENCES_PATH.is_file()
    text = DEFAULT_PREFERENCES_PATH.read_text(encoding="utf-8")
    assert "best" in text and "other" in text


def fallback(monkeypatch, *responses):
    use(monkeypatch, fake_groq(*responses))
    j = titled_job("1", "Python Intern")
    tiered, notes = filter_jobs([j])
    assert tiered == {"best": [], "other": [j]}
    assert len(notes) == 1
    return notes[0]


def test_rate_limit_note(monkeypatch):
    err = groq.RateLimitError(
        "slow down",
        response=httpx.Response(429, headers={"retry-after": "7"}, request=REQ),
        body=None,
    )
    note = fallback(monkeypatch, err)
    assert note.startswith("llm filter broke: rate limited (429)")
    assert "retry-after=7s" in note


def test_rate_limit_note_without_retry_after_header(monkeypatch):
    err = groq.RateLimitError(
        "slow down", response=httpx.Response(429, request=REQ), body=None
    )
    assert "retry-after=?s" in fallback(monkeypatch, err)


def test_bad_request_note_includes_code(monkeypatch):
    body = {"error": {"code": "model_not_found", "message": "no such model"}}
    err = groq.BadRequestError(
        "bad", response=httpx.Response(400, request=REQ, json=body), body=body
    )
    assert (
        fallback(monkeypatch, err)
        == "llm filter broke: bad request: model_not_found: no such model"
    )


def test_bad_request_without_body_uses_message(monkeypatch):
    err = groq.BadRequestError(
        "plain bad", response=httpx.Response(400, request=REQ), body=None
    )
    assert "bad request:" in fallback(monkeypatch, err)
    assert "plain bad" in fallback(monkeypatch, err)


def json_validate_failed() -> groq.BadRequestError:
    body = {
        "error": {"code": "json_validate_failed", "message": "Failed to generate JSON"}
    }
    return groq.BadRequestError(
        "bad", response=httpx.Response(400, request=REQ, json=body), body=body
    )


def test_json_validate_failed_retried_once_then_succeeds(monkeypatch):
    client = use(
        monkeypatch, fake_groq(json_validate_failed(), '{"best": [0], "other": []}')
    )
    j = titled_job("1", "Python Intern")
    tiered, notes = filter_jobs([j])
    assert tiered == {"best": [j], "other": []}
    assert notes == []
    assert len(client.calls) == 2


def test_json_validate_failed_twice_falls_back(monkeypatch):
    client = use(monkeypatch, fake_groq(json_validate_failed(), json_validate_failed()))
    j = titled_job("1", "Python Intern")
    tiered, notes = filter_jobs([j])
    assert tiered == {"best": [], "other": [j]}
    assert "json_validate_failed" in notes[0]
    assert len(client.calls) == 2


def test_other_bad_request_is_not_retried(monkeypatch):
    body = {"error": {"code": "context_length_exceeded", "message": "too long"}}
    err = groq.BadRequestError(
        "bad", response=httpx.Response(400, request=REQ, json=body), body=body
    )
    client = use(monkeypatch, fake_groq(err))
    filter_jobs([titled_job("1", "Python Intern")])
    assert len(client.calls) == 1


def test_connection_error_note(monkeypatch):
    err = groq.APIConnectionError(request=REQ)
    err.__cause__ = httpx.ConnectError("dns fail")
    note = fallback(monkeypatch, err)
    assert note.startswith("llm filter broke: could not reach Groq:")
    assert "dns fail" in note


def test_other_status_error_note(monkeypatch):
    err = groq.InternalServerError(
        "oops", response=httpx.Response(503, request=REQ), body=None
    )
    assert fallback(monkeypatch, err) == "llm filter broke: Groq 503: oops"


def test_none_content_falls_back(monkeypatch):
    note = fallback(monkeypatch, None)
    assert note.startswith("llm filter broke:")


def test_client_builds_with_key_retries_and_default_base_url(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    client = _client()
    assert isinstance(client, groq.Groq)
    assert client.api_key == "k"
    assert client.max_retries == 3
    assert str(client.base_url).rstrip("/") == "https://api.groq.com"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://api.groq.com/openai/v1", "https://api.groq.com"),
        ("https://api.groq.com/openai/v1/", "https://api.groq.com"),
        ("https://api.groq.com", "https://api.groq.com"),
        ("https://example.com/v1/", "https://example.com/v1"),
        ("", "https://api.groq.com"),
    ],
)
def test_client_base_url_strips_openai_v1_suffix(monkeypatch, raw, expected):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", raw)
    assert str(_client().base_url).rstrip("/") == expected


def test_timeout_error_with_empty_cause_str_does_not_render_blank(monkeypatch):
    err = groq.APITimeoutError(request=REQ)
    err.__cause__ = httpx.ReadTimeout("")
    note = fallback(monkeypatch, err)
    assert note == "llm filter broke: could not reach Groq: ReadTimeout"
