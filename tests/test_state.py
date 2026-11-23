from helpers import job

from job_radar.state import collect_results


def test_collects_all_jobs():
    jobs, notes = collect_results({"OPSWAT": [job("1"), job("2")]})
    assert [j["id"] for j in jobs] == ["1", "2"]
    assert notes == []


def test_int_ids_normalized_to_str():
    jobs, _ = collect_results({"OPSWAT": [job(4738830005)]})
    assert jobs[0]["id"] == "4738830005"


def test_duplicate_ids_in_one_fetch_deduplicated():
    jobs, _ = collect_results({"Nokia": [job("7"), job("7")]})
    assert len(jobs) == 1


def test_failure_recorded_in_notes():
    jobs, notes = collect_results(
        {"Haufe": RuntimeError("key expired"), "OPSWAT": [job("1")]}
    )
    assert [j["id"] for j in jobs] == ["1"]
    assert notes == ["Haufe check broke: key expired"]


def test_failure_with_empty_exception_message_uses_class_name():
    jobs, notes = collect_results({"Intel": StopIteration()})
    assert jobs == []
    assert notes == ["Intel check broke: StopIteration"]


def test_empty_result_omitted_and_not_broken():
    jobs, notes = collect_results({"Intel": []})
    assert (jobs, notes) == ([], [])


def test_http_status_failure_note_names_host_and_retries():
    import httpx
    import pytest

    req = httpx.Request("GET", "https://careers.qualcomm.com/api/x")
    with pytest.raises(httpx.HTTPStatusError) as exc:
        httpx.Response(429, request=req).raise_for_status()
    _, notes = collect_results({"Qualcomm": exc.value})
    assert notes == [
        "Qualcomm check broke: 429 Too Many Requests from careers.qualcomm.com after retries"
    ]


def test_empty_url_rejects_the_whole_source():
    jobs, notes = collect_results({"Nokia": [{**job("1"), "url": ""}]})
    assert jobs == []
    assert len(notes) == 1
    assert notes[0].startswith("Nokia check broke: job missing url:")


def test_whitespace_title_rejects_the_source():
    jobs, notes = collect_results({"Nokia": [job("1"), {**job("2"), "title": "  "}]})
    assert jobs == []
    assert "job missing title" in notes[0]


def test_missing_id_key_rejects_the_source():
    bad = job("1")
    del bad["id"]
    jobs, notes = collect_results({"Nokia": [bad]})
    assert jobs == []
    assert "job missing id" in notes[0]


def test_bad_source_does_not_affect_good_source():
    jobs, notes = collect_results(
        {"Bad": [{**job("1"), "url": ""}], "Good": [job("2", "Good")]}
    )
    assert [j["id"] for j in jobs] == ["2"]
    assert len(notes) == 1 and notes[0].startswith("Bad check broke")
