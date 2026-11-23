# Typed Sources, Shared Retry, and Groq SDK Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every company-endpoint and LLM failure specific and diagnosable, retry transient 429/5xx automatically, and validate JSON payloads with pydantic.

**Architecture:** `client.py` builds the shared `HTTP` client on a retrying transport. `errors.describe_error` turns any exception into one readable line used for email footer notes. JSON adapters validate payloads with co-located pydantic models (`extra="ignore"`, only the fields they read) and still return `list[dict]`. `filter.py` calls Groq through the `groq` SDK and maps each SDK exception class to a specific note.

**Tech Stack:** Python ≥ 3.12, `httpx`, `httpx-retries`, `pydantic`, `groq`, `pytest`, `ruff`, `pyrefly` (lefthook pre-commit runs typecheck + tests).

**Spec:** `docs/superpowers/specs/2026-11-23-typed-sources-and-retry-design.md`

## Global Constraints

- Retry policy: `total=3`, `backoff_factor=0.5`, `status_forcelist=[429, 500, 502, 503, 504]`, honour `Retry-After`, cap each wait at 30 s (`max_backoff_wait=30.0`).
- Adapters keep returning `list[dict]` with keys `{id, title, company, location, url}`; `state.py`, `mailer.py`, `runner.py`, city filtering and `preferences.md` behaviour do not change.
- Pydantic models: co-located in the source file, `extra="ignore"`, declare only fields the adapter reads, `Optional`/default exactly where the current code uses `.get(...)`.
- LLM fallback unchanged: any LLM failure → all regex survivors under `OTHER TECH ROLES` plus one `llm filter broke: ...` note; missing `LLM_API_KEY` still falls back with no crash.
- LLM notes: rate limit, bad request (with Groq's `error.code`), connection, other status are distinct; `json_validate_failed` is retried once per chunk.
- XML/HTML adapters (`personio`, `teamtailor`, `successfactors`, `rinf`) keep their parsing; they get output validation only.
- No test touches the network; no test sleeps for real (use `backoff_factor=0` / tiny `max_backoff_wait`).
- Every task ends with `uv run pytest -q`, `uv run ruff check .` and `uv run ruff format --check .` green before its commit.

## Review Focus

Failure modes the spec implies but the main tests don't exercise (each pinned by a test in the owning task):

1. A 429 with a huge `Retry-After` (e.g. 3600) must not stall the run → Task 1.
2. A JSON endpoint returning a non-JSON 200 body (maintenance or bot-check HTML page) → readable "not valid JSON" note, not a decoder traceback → Task 2.
3. Request timeouts (`httpx.ReadTimeout`, whose `str()` is empty) → note names the exception kind and host → Task 2.
4. Groq returns empty/`None` message content, or `json_validate_failed` twice → clean fallback note, no crash → Task 4.
5. `LLM_API_KEY` unset → regex-only fallback without constructing the Groq client; and `LLM_BASE_URL=https://api.groq.com/openai/v1` (today's documented value) keeps working → Task 4.

---

### Task 1: Dependencies and retrying HTTP client

**Files:**
- Modify: `pyproject.toml` (add `httpx-retries`, `pydantic`, `groq` to `dependencies`), `uv.lock`
- Modify: `src/job_radar/client.py`
- Create: `tests/test_client.py`

**Interfaces:**
- Produces: `RETRY: httpx_retries.Retry` (the policy above); `build_client(transport: httpx.BaseTransport | None = None, retry: Retry = RETRY) -> httpx.Client`; module-level `HTTP = build_client()` (same name and headers/timeout/redirect settings as today, so every `monkeypatch.setattr(..., "HTTP", client)` in existing tests keeps working).

- [ ] **Step 1: Add dependencies** with `uv add httpx-retries pydantic groq`; confirm `uv run python -c "import httpx_retries, pydantic, groq"` exits 0 and `uv.lock` changed.
- [ ] **Step 2: Confirm the library API** (spec's open item): read `httpx_retries` in `.venv` and note (a) the `RetryTransport` constructor parameter for the wrapped transport, (b) whether an exhausted retry returns the last response or raises. Decision pinned here: callers must see the last response so existing `raise_for_status()` calls produce `httpx.HTTPStatusError`; if the library raises on exhaustion, wrap it in a thin `RetryTransport` subclass that returns the last response. If the library cannot satisfy this, replace it with a ~25-line retry loop in `client.py` (same `build_client` interface, drop the dependency).
- [ ] **Step 3: Write failing tests in `tests/test_client.py`** using `build_client(transport=httpx.MockTransport(handler), retry=Retry(total=3, backoff_factor=0, status_forcelist=[429, 500, 502, 503, 504], respect_retry_after_header=True, max_backoff_wait=0.05))`:
  - `test_429_then_200_succeeds_after_retry` (handler returns 429, then 200; assert body and 2 calls)
  - `test_429_forever_stops_after_total_retries` (handler counts calls; assert 4 calls = 1 + `total`, then `raise_for_status()` raises `httpx.HTTPStatusError` with `status_code == 429`)
  - `test_500_is_retried_and_404_is_not` (404 → exactly 1 call)
  - `test_post_is_retried` (POST 503 then 200)
  - `test_huge_retry_after_is_capped` (Retry-After `3600`, 429 then 200; assert completes in < 5 s)
- [ ] **Step 4: Run** `uv run pytest tests/test_client.py -v`. Expected: FAIL (`build_client` not defined).
- [ ] **Step 5: Implement `RETRY`, `build_client`, `HTTP`** in `client.py`, keeping the existing User-Agent header, `timeout=30`, `follow_redirects=True`.
- [ ] **Step 6: Run** `uv run pytest -q`. Expected: all tests pass (existing + 5 new).
- [ ] **Step 7: Commit** `git add pyproject.toml uv.lock src/job_radar/client.py tests/test_client.py && git commit -m "feat: shared retrying HTTP client"`

---

### Task 2: Readable error notes (`describe_error`)

**Files:**
- Create: `src/job_radar/errors.py`, `tests/test_errors.py`
- Modify: `src/job_radar/state.py` (use it in `collect_results`), `tests/test_state.py`

**Interfaces:**
- Consumes: `httpx.HTTPStatusError`, `httpx.TimeoutException`, `httpx.TransportError`, `json.JSONDecodeError`, `pydantic.ValidationError`.
- Produces: `describe_error(exc: Exception) -> str`. Mapping (exact strings the tests assert):
  - `HTTPStatusError` → `"{status} {reason} from {host}"` with `" after retries"` appended when the status is 429 or ≥ 500 (e.g. `429 Too Many Requests from careers.qualcomm.com after retries`)
  - `TimeoutException` → `"timed out reaching {host}"` (host from `exc.request.url.host`)
  - other `TransportError` → `"could not reach {host}: {type name}"`
  - `JSONDecodeError` → `"response was not valid JSON (endpoint may be down or blocking requests)"`
  - `pydantic.ValidationError` → `"response shape changed: {loc}: {msg}"` for the first error, `loc` joined with `.` (e.g. `data.positions.0.name: Field required`)
  - anything else → `str(exc) or type(exc).__name__` (today's behaviour)
  `collect_results` builds notes as `f"{source} check broke: {describe_error(result)}"`.

- [ ] **Step 1: Write failing tests** in `tests/test_errors.py`, one per mapping above (build the exceptions directly; `HTTPStatusError(…, request=httpx.Request("GET","https://careers.qualcomm.com/x"), response=httpx.Response(429, request=…))`; ReadTimeout with a request attached; a real `ValidationError` from a throwaway pydantic model for the `loc` assertion; a non-JSON body test via `json.loads("<html>")`). Add one `tests/test_state.py` test asserting `collect_results({"Qualcomm": <429 HTTPStatusError>})` yields the note `Qualcomm check broke: 429 Too Many Requests from careers.qualcomm.com after retries`. The existing `RuntimeError("key expired")` and empty-message tests must still pass unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/test_errors.py tests/test_state.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `describe_error` in `errors.py`** and call it from `state.collect_results`.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `git add src/job_radar/errors.py src/job_radar/state.py tests && git commit -m "feat: readable per-source error notes"`

---

### Task 3: Output validation for every adapter

**Files:**
- Modify: `src/job_radar/state.py`, `tests/test_state.py`

**Interfaces:**
- Consumes: `describe_error`-style notes from Task 2.
- Produces: `collect_results` rejects a source whose returned jobs have, after `str()` normalisation of `id`, an empty/whitespace `id`, `title` or `url` (or a missing key): the whole source becomes a note `"{source} check broke: job missing {field}: {job!r}"` and contributes no jobs. Int ids stay valid (existing `test_int_ids_normalized_to_str`).

- [ ] **Step 1: Write failing tests**: empty `url` → note names `url` and no jobs; empty `title` → note; missing `id` key → note; int id still passes; one bad source does not affect a good source in the same call.
- [ ] **Step 2: Run** `uv run pytest tests/test_state.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the validation inside `collect_results`**, before dedup.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: all pass (fix any shared `tests/helpers.job` fixtures that are now invalid).
- [ ] **Step 5: Commit** `git add src/job_radar/state.py tests && git commit -m "feat: validate adapter output fields"`

---

### Task 4: Groq SDK for the LLM step

**Files:**
- Modify: `src/job_radar/filter.py` (the LLM response model lives here too), `tests/test_filter.py`, `tests/helpers.py`

**Interfaces:**
- Consumes: `describe_error` (fallback for non-Groq exceptions).
- Produces in `filter.py`:
  - `_client() -> groq.Groq`: raises `RuntimeError("LLM_API_KEY not set")` when the key is unset/empty (before constructing `Groq`); builds `Groq(api_key=..., max_retries=3, timeout=30, base_url=<see below>)`. `base_url` = `LLM_BASE_URL` with trailing `/` and a trailing `/openai/v1` removed (the SDK appends that path itself); omitted when `LLM_BASE_URL` is unset/empty.
  - `class LlmTiers(pydantic.BaseModel)`: `best: list[Any] | None = None`, `other: list[Any] | None = None`; invalid when neither key is present or a present value is not a list. The existing per-index guards (int only, not bool, in range, no duplicates) stay in the loop.
  - `describe_llm_error(exc: Exception) -> str`: `RateLimitError` → `rate limited (429) after retries; retry-after={header or "?"}s`; `BadRequestError` → `bad request: {error.code}: {error.message}` read from `exc.body["error"]` when available, else `str(exc)`; `APIConnectionError` → `could not reach Groq: {cause}`; other `APIStatusError` → `Groq {status_code}: {message}`; else `describe_error(exc)`.
  - `llm_filter` classifies each chunk of 200 via `_client().chat.completions.create(model, temperature=0, response_format={"type": "json_object"}, messages=[...])`; on `BadRequestError` whose code is `json_validate_failed`, it retries that chunk once, then lets the error propagate. `filter_jobs` writes `llm filter broke: {describe_llm_error(e)}` and keeps the existing fallback and `filter:` summary line.
- `tests/helpers.py` adds `fake_groq(*responses: str | Exception)`: an object whose `.chat.completions.create(**kwargs)` pops the next item, raising it if it is an exception, else returning `SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=item))])`; it records `kwargs` of every call.

- [ ] **Step 1: Rewrite the Groq-facing tests in `tests/test_filter.py`** to monkeypatch `job_radar.filter._client` with `fake_groq(...)`; keep every behavioural assertion of the existing tests (classification and index de-duplication, empty-env defaults, chunking over 200, zero survivors skips LLM, malformed JSON, wrong-schema JSON cases). Add:
  - `test_rate_limit_note` (`groq.RateLimitError("x", response=httpx.Response(429, headers={"retry-after": "7"}, request=httpx.Request("POST","https://api.groq.com")), body=None)` → note contains `rate limited (429)` and `retry-after=7s`; jobs fall back to `other`)
  - `test_bad_request_note_includes_code` (body `{"error": {"code": "model_not_found", "message": "m"}}`)
  - `test_json_validate_failed_retried_once_then_succeeds` and `..._twice_falls_back` (assert 2 calls in both)
  - `test_connection_error_note`, `test_other_status_error_note` (e.g. 503)
  - `test_none_content_falls_back` (content `None` → fallback note, no crash)
  - `test_missing_api_key_never_builds_client` (no `LLM_API_KEY` → `llm filter broke: LLM_API_KEY not set`, `groq.Groq` never called)
  - `test_client_base_url_strips_openai_v1_suffix` (`_client()` with `LLM_BASE_URL=https://api.groq.com/openai/v1/` has `str(client.base_url)` starting `https://api.groq.com` and not ending `/openai/v1/openai/v1`)
- [ ] **Step 2: Confirm SDK shapes before coding:** run `uv run python -c "import groq; c=groq.Groq(api_key='x'); print(c.base_url)"` and read `groq.BadRequestError.body` handling in `.venv`; adjust the `describe_llm_error` body access to what the SDK actually exposes.
- [ ] **Step 3: Run** `uv run pytest tests/test_filter.py -v`. Expected: FAIL.
- [ ] **Step 4: Implement** `_client`, `LlmTiers`, `describe_llm_error`, and the new `llm_filter`/`filter_jobs` flow in `filter.py`; remove the now-unused raw-httpx call and the `RuntimeError(f"LLM API {status}...")` added earlier.
- [ ] **Step 5: Run** `uv run pytest -q` and `uv run pyrefly check`. Expected: all green.
- [ ] **Step 6: Commit** `git add src/job_radar/filter.py tests && git commit -m "feat: call Groq via its SDK with typed error notes"`

---

### Task 5: Pydantic models, batch 1 (eightfold, telekom, greenhouse, lever)

**Files:**
- Create: `src/job_radar/sources/_base.py`, `tests/test_lever.py`
- Test: `tests/test_eightfold.py`, `tests/test_telekom.py`, `tests/test_greenhouse.py`
- Modify: `src/job_radar/sources/eightfold.py`, `telekom.py`, `greenhouse.py`, `lever.py`

**Interfaces:**
- Produces: `ApiModel(pydantic.BaseModel)` in `sources/_base.py` with `model_config = ConfigDict(extra="ignore")`. Each adapter defines private models that subclass `ApiModel` and calls `Model.model_validate(response.json())` at the single place it currently indexes the payload:
  - eightfold: `{data: {count: int, positions: [{id: int|str, name: str, locations: list[str] = [], standardizedLocations: list[str] = []}]}}`
  - telekom: `{data: [{requisition_id: str, title: str, city: str | None = None}], pagination_info: {number_of_pages: int}}`
  - greenhouse: `{jobs: [{id: int|str, title: str, absolute_url: str, location: {name: str | None = None} | None = None}]}`
  - lever: `[ {id: str, text: str, hostedUrl: str, categories: {allLocations: list[str] | None = None, location: str | None = None}} ]`
- Output (job dicts) is byte-for-byte what each adapter returns today.

- [ ] **Step 1: Write failing tests** per adapter in its test file: `test_<adapter>_payload_missing_field_raises_validation_error_with_path` (payload missing a required field → `pytest.raises(pydantic.ValidationError)` and `"<field path>" in str(exc.value)`, e.g. `data.positions.0.name`, `jobs.0.absolute_url`) and `test_<adapter>_tolerates_extra_and_optional_fields` (extra keys and null optional fields still produce the same jobs). `tests/test_lever.py` also gets the happy path (EU host, `allLocations` fallback to `location`) since lever has no test file today.
- [ ] **Step 2: Run** the four test files. Expected: FAIL.
- [ ] **Step 3: Implement `ApiModel` and the four models/adapter changes.** Eightfold's `standardizedLocations`/`locations` default to `[]` so a position without them no longer errors.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: all pass; fix existing fixtures only by adding fields now declared required.
- [ ] **Step 5: Commit** `git add src/job_radar/sources tests && git commit -m "feat: pydantic models for eightfold, telekom, greenhouse, lever"`

---

### Task 6: Pydantic models, batch 2 (oracle, smartrecruiters, workday, beesite)

**Files:**
- Modify: `src/job_radar/sources/oracle.py`, `smartrecruiters.py`, `workday.py`, `beesite.py` and their existing tests (`tests/test_oracle.py`, `test_smartrecruiters.py`, `test_workday.py`, `test_beesite.py`)

**Interfaces:**
- Consumes: `ApiModel` from Task 5.
- Produces (same validate-at-the-indexing-point approach; output unchanged):
  - oracle: `{items: [{TotalJobsCount: int, requisitionList: [{Id: str|int, Title: str, PrimaryLocation: str | None = None, secondaryLocations: list[{Name: str | None = None}] | None = None}]}]}` (first item is used)
  - smartrecruiters: `{totalFound: int, content: [{id: str, name: str, location: {remote: bool | None = None, city: str | None = None, fullLocation: str | None = None}, company: {identifier: str}}]}`
  - workday facets response: `{facets: [{facetParameter: str, values: list[Facet] = []}], total: int = 0, jobPostings: [{externalPath: str | None = None, title: str | None = None, locationsText: str | None = None}]}` where recursive `Facet = {facetParameter: str | None = None, id: str | None = None, descriptor: str | None = None, values: list[Facet] = []}`. Postings missing `externalPath` or `title` are still skipped, not errors (today's behaviour).
  - beesite: `{SearchResult: {SearchResultItems: [{MatchedObjectDescriptor: {ID: str|int, PositionTitle: str, PositionURI: str, ParentOrganizationName: str, PositionLocation: list[Any] | None = None}}]}}` (non-dict location entries are still ignored by the existing loop)

- [ ] **Step 1: Write failing tests** per adapter file, mirroring Task 5: missing required field → `ValidationError` naming the path; extra/null optional fields tolerated; plus workday `test_workday_posting_without_external_path_is_skipped_not_an_error`.
- [ ] **Step 2: Run** the four files. Expected: FAIL.
- [ ] **Step 3: Implement the models and adapter changes.**
- [ ] **Step 4: Run** `uv run pytest -q`, `uv run pyrefly check`. Expected: all green.
- [ ] **Step 5: Commit** `git add src/job_radar/sources tests && git commit -m "feat: pydantic models for oracle, smartrecruiters, workday, beesite"`

---

### Task 7: Docs and a full local check

**Files:**
- Modify: `README.md`, `.env.example`

- [ ] **Step 1: Update README:** the "Zero-cost stack / minimal runtime footprint" wording (runtime deps are now `httpx`, `httpx-retries`, `pydantic`, `groq`, `python-dotenv`); `LLM_BASE_URL` description (Groq API root; a trailing `/openai/v1` is accepted; arbitrary OpenAI-compatible providers are no longer supported); add a short "Errors you may see" section listing the note formats from Tasks 2 and 4. Update the `LLM_BASE_URL` comment in `.env.example`.
- [ ] **Step 2: Run the full suite:** `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run pyrefly check`. Expected: all green.
- [ ] **Step 3: Live dry run** (one run only; Qualcomm may still rate-limit): `uv run python -m job_radar --dry-run`. Expected: a digest prints; any broken source appears as a specific `... check broke: ...` line, not a bare `HTTPStatusError`/`KeyError`.
- [ ] **Step 4: Commit** `git add README.md .env.example && git commit -m "docs: document retry, typed errors, and Groq SDK"`
