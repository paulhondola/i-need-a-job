# Typed Sources, Shared Retry, and Groq SDK — Design Spec

Date: 2026-11-23

## Intent

A local `--dry-run` failed with `llm filter: HTTPStatusError("Client error '400 Bad Request' ...")`, which hides Groq's explanation of the failure. Qualcomm's careers API also returned `429 Too Many Requests`, and nothing retries or explains it. Failures are hard to diagnose and transient ones are fatal for the day's digest.

**Goals (agreed with Paul):**
- Visible, specific errors from the LLM provider: rate limit vs bad request vs `json_validate_failed` vs connection.
- Shared retry/backoff (honouring `Retry-After`) for **all** company endpoints, with a clear message when retries run out.
- Type-safe response handling for **all** adapters (Paul chose "B", not just new ones).
- Paul explicitly accepts the extra dependency cost (the `groq` SDK, `httpx-retries`, `pydantic`) and the Groq lock-in for the LLM step.

**Non-goals:**
- Changing the job dict shape (`{id, title, company, location, url}`) consumed by `state.py`, `filter.py`, `mailer.py`. Adapters keep returning `list[dict]`.
- Changing city filtering, the regex pre-filter, `preferences.md`, or email format.
- Adding pydantic models for XML/HTML sources (see "Scope of typing").

**Success:**
1. A 429 from any company endpoint is retried (up to 3 times); if it still fails, the email footer says e.g. `Qualcomm check broke: 429 Too Many Requests after 3 retries (careers.qualcomm.com)`.
2. A changed JSON payload names the missing field: `Qualcomm check broke: response shape changed: data.positions.0.name: Field required`.
3. An LLM failure yields a specific note per error class (see below) instead of an opaque `HTTPStatusError`.
4. All existing tests pass (updated where payload fixtures are too partial), plus new tests for each behaviour above.

## Architecture

```text
company endpoints ──► HTTP (httpx.Client + RetryTransport)   # client.py: 429/5xx retry, Retry-After
                        └─► per-source pydantic models        # sources/<name>.py: validate JSON payload
                              └─► list[dict] (unchanged)      # runner/state/filter/mailer untouched
LLM step ──► groq.Groq(max_retries=3)                         # filter.py: typed exceptions → notes
```

### 1. Shared retry — `client.py`
- `HTTP = httpx.Client(transport=RetryTransport(retry=Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503, 504], respect_retry_after_header=True)), ...)` (exact `httpx-retries` option names to be confirmed against its docs at implementation time).
- `Retry-After` is capped (e.g. 30 s) so one source cannot stall the 10-minute Actions job. Worst case per source stays well under the workflow's `timeout-minutes: 10`.
- Applies to GET and POST (Workday and Telekom POST to read-only search endpoints, so retrying is safe).
- Exhausted retries raise `httpx.HTTPStatusError` via the existing `raise_for_status()` calls; a small wrapper in `state.collect_results` (or an `httpx` event hook) turns it into the readable note above, including the host. Existing `HTTP` monkeypatching in tests keeps working because `HTTP` stays a module-level `httpx.Client`.

### 2. Typed payloads — `sources/*.py`
Scope of typing:

| Adapter (FETCHERS entries) | Payload | Treatment |
|---|---|---|
| `eightfold` (Qualcomm) | JSON | pydantic model |
| `telekom` | JSON | pydantic model |
| `beesite` (Porsche) | JSON | pydantic model |
| `greenhouse` (OPSWAT) | JSON | pydantic model |
| `lever` (Everseen) | JSON | pydantic model |
| `oracle` (Nokia, ACI) | JSON | pydantic model |
| `smartrecruiters` (Endava, Aumovio, Bosch, SAP, Nagarro) | JSON | pydantic model |
| `workday` (Intel, Accenture) | JSON | pydantic model |
| `personio`, `teamtailor`, `successfactors` (+ SAP old site, EY, Atos, ...) | XML/RSS | **keep `ElementTree` parsing**; pydantic adds nothing to XML. Validate the *output* job fields instead (see below). |
| `rinf` | HTML (regex) | keep as is; same output validation |

Rules for models:
- Co-located in each source file; `model_config = ConfigDict(extra="ignore")`.
- Declare **only the fields the adapter reads**, with `Optional`/defaults exactly where the current code uses `.get(...)`. This keeps the strictness equal to today's behaviour (no new false failures) while turning `KeyError` into a `ValidationError` with the field path.
- `ValidationError` is allowed to propagate; the runner already isolates it per source and prints it in the digest footer.
- **Output validation for all 12 adapters:** a tiny shared check (in `state.collect_results`) that each returned job has non-empty string `id`, `title`, `url`. Violations become that source's error note. This gives XML/HTML sources the same "fails loudly" property without models.

### 3. LLM step — `filter.py` with the `groq` SDK
- Replace the raw `HTTP.post` with `groq.Groq(api_key=..., max_retries=3)` (keeps `LLM_API_KEY` and `LLM_MODEL`). `LLM_BASE_URL` is passed as `base_url` when set, so Groq-compatible gateways still work; we no longer claim to support arbitrary OpenAI-compatible providers (README updated).
- Catch, in order, and produce a distinct `llm filter broke:` note for each:
  - `groq.RateLimitError` → `rate limited (429) after retries; retry-after=<n>s`
  - `groq.BadRequestError` → include `e.body["error"]["code"]` and message; if code is `json_validate_failed`, retry the chunk **once** before failing
  - `groq.APIConnectionError` → `could not reach Groq: <cause>`
  - `groq.APIStatusError` → `Groq <status>: <message>`
- Fallback behaviour is unchanged: on any LLM failure all regex survivors go to `OTHER TECH ROLES` and the note is appended.
- The LLM response (`{"best": [...], "other": [...]}`) is parsed through a small pydantic model, replacing the hand-rolled isinstance checks while keeping the same index/bool/duplicate guards.

### 4. Dependencies and docs
- `pyproject.toml` / `uv.lock`: add `groq`, `httpx-retries`, `pydantic`. `uv run --locked` in CI keeps working once the lockfile is updated.
- README: update "Zero-cost stack/minimal runtime footprint" wording, `LLM_BASE_URL` description, and a short "Errors you may see" section.

## Testing
- `httpx.MockTransport` tests for retry: 429→200 succeeds, 429 forever surfaces the readable note, `Retry-After` honoured and capped (sleep monkeypatched).
- Per-adapter test: a payload missing a required field raises `ValidationError` naming the path (one per JSON adapter). Existing fixtures that are deliberately partial are extended to include the fields now declared as required.
- `filter.py`: fake Groq client raising each exception class asserts the matching note; `json_validate_failed` retried once then succeeds / fails.
- Output validation: adapter returning empty `id`/`url` produces an error note.
- No test hits the network.

## Risks and open items
- **Test churn:** about 15 existing test files use hand-written partial payloads; some will need fields added. Mitigated by declaring only fields the adapter reads.
- **Over-retrying Qualcomm:** retries after a 429 may not help if the limit is per-IP and long-lived; the clear final note is the fallback.
- **`httpx-retries` API** is unverified beyond a web search; confirm option names and maintenance status before depending on it. If it does not fit, fall back to a ~25-line retry loop in `client.py` with the same behaviour and tests.
- **Groq lock-in** is accepted by Paul; the `LLM_BASE_URL` override is best-effort.
- **Delivery order (for the plan):** retry layer → LLM step → typed adapters in batches (new/simple first: eightfold, telekom, greenhouse, lever; then oracle, smartrecruiters, workday, beesite) → output validation → README.
