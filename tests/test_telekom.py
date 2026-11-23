import httpx

from job_radar.cities import parse_city_filter
from job_radar.sources import telekom


def _posting(req_id: str, city: str) -> dict:
    return {"requisition_id": req_id, "title": f"Role {req_id}", "city": city}


def test_telekom_queries_romania_and_filters_by_city_and_all(monkeypatch):
    seen_locations = []
    pages = {
        "1": {
            "data": [_posting("1", "Timișoara"), _posting("2", "Bucharest")],
            "pagination_info": {"number_of_pages": 2},
        },
        "2": {
            "data": [_posting("3", "Romania"), _posting("4", "Jucu")],
            "pagination_info": {"number_of_pages": 2},
        },
    }

    def handler(req: httpx.Request) -> httpx.Response:
        seen_locations.append(req.url.params["location"])
        return httpx.Response(200, json=pages[req.url.params["page"]])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(telekom, "HTTP", client)

    tm = telekom.fetch()
    assert set(seen_locations) == {"Romania"}
    assert [j["id"] for j in tm] == ["1", "3"]

    buc = telekom.fetch(city_filter=parse_city_filter(["bucuresti"]))
    assert [j["id"] for j in buc] == ["2", "3"]

    all_ro = telekom.fetch(city_filter=parse_city_filter(["all"]))
    assert [j["id"] for j in all_ro] == ["1", "2", "3", "4"]


def _serve(monkeypatch, payload):
    monkeypatch.setattr(
        telekom,
        "HTTP",
        httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        ),
    )


def test_telekom_payload_missing_field_raises_validation_error_with_path(monkeypatch):
    import pydantic
    import pytest

    bad = _posting("1", "Timișoara")
    del bad["title"]
    _serve(monkeypatch, {"data": [bad], "pagination_info": {"number_of_pages": 1}})
    with pytest.raises(pydantic.ValidationError) as exc:
        telekom.fetch()
    assert "data.0.title" in str(exc.value)


def test_telekom_tolerates_extra_and_null_city(monkeypatch):
    _serve(
        monkeypatch,
        {
            "data": [
                {**_posting("1", "Timișoara"), "extra": 1},
                {"requisition_id": "2", "title": "No city", "city": None},
            ],
            "pagination_info": {"number_of_pages": 1, "total": 2},
        },
    )
    assert [j["id"] for j in telekom.fetch()] == ["1"]
