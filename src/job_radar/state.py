from job_radar.errors import describe_error

_REQUIRED_FIELDS = ("id", "title", "url")


def _first_invalid(jobs: list[dict]) -> tuple[str, dict] | None:
    """A job missing id/title/url (after str() normalisation) means the adapter parsed the wrong thing."""
    for j in jobs:
        for field in _REQUIRED_FIELDS:
            if not str(j.get(field) if j.get(field) is not None else "").strip():
                return field, j
    return None


def collect_results(results: dict) -> tuple[list[dict], list[str]]:
    """Collect deduplicated jobs and error notes from fetch results."""
    jobs, notes = [], []
    for source, result in results.items():
        if isinstance(result, Exception):
            notes.append(f"{source} check broke: {describe_error(result)}")
            continue
        if bad := _first_invalid(result):
            field, job = bad
            notes.append(f"{source} check broke: job missing {field}: {job!r}")
            continue
        deduped = {str(j["id"]): {**j, "id": str(j["id"])} for j in result}
        print(f"{source}: {len(deduped)} jobs")
        jobs.extend(deduped.values())
    return jobs, notes
