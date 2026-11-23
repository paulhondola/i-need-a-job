import httpx
import pydantic
import pytest

from job_radar.cities import parse_city_filter
from job_radar.sources import eightfold


def _position(id, name, locations, standardized=None):
    return {
        "id": id,
        "name": name,
        "locations": locations,
        "standardizedLocations": standardized or [],
    }


def _fetch(monkeypatch, pages, **kwargs):
    seen_starts: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "careers.example.com"
        assert req.url.params["domain"] == "example.com"
        assert req.url.params["location"] == "Romania"
        start = int(req.url.params["start"])
        seen_starts.append(start)
        return httpx.Response(200, json=pages[start])

    monkeypatch.setattr(
        eightfold, "HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )
    jobs = eightfold.fetch(
        host="careers.example.com",
        domain="example.com",
        company="ExampleCo",
        **kwargs,
    )
    return jobs, seen_starts


def test_eightfold_paginates_and_filters_by_city(monkeypatch):
    pages = {
        0: {
            "data": {
                "count": 3,
                "positions": [
                    _position(1, "Timisoara Intern", ["Timisoara, Romania"]),
                    _position(2, "Cluj Engineer", ["Cluj-Napoca, Romania"]),
                ],
            }
        },
        2: {
            "data": {
                "count": 3,
                "positions": [
                    _position(
                        3,
                        "Standardized Timisoara Engineer",
                        ["Romania"],
                        ["Timișoara, TM, RO"],
                    )
                ],
            }
        },
    }
    jobs, seen_starts = _fetch(monkeypatch, pages)

    assert seen_starts == [0, 2]
    assert jobs == [
        {
            "id": "1",
            "title": "Timisoara Intern",
            "company": "ExampleCo",
            "location": "Timisoara, Romania",
            "url": "https://careers.example.com/careers/job/1",
        },
        {
            "id": "3",
            "title": "Standardized Timisoara Engineer",
            "company": "ExampleCo",
            "location": "Romania; Timișoara, TM, RO",
            "url": "https://careers.example.com/careers/job/3",
        },
    ]


def test_eightfold_filters_by_custom_city_filter(monkeypatch):
    pages = {
        0: {
            "data": {
                "count": 2,
                "positions": [
                    _position(1, "Timisoara Intern", ["Timisoara, Romania"]),
                    _position(2, "Cluj Engineer", ["Cluj-Napoca, Romania"]),
                ],
            }
        }
    }
    jobs, _ = _fetch(monkeypatch, pages, city_filter=parse_city_filter(["cluj"]))
    assert [j["id"] for j in jobs] == ["2"]


def test_eightfold_stops_on_empty_page(monkeypatch):
    pages = {0: {"data": {"count": 5, "positions": []}}}
    jobs, seen_starts = _fetch(monkeypatch, pages)
    assert jobs == []
    assert seen_starts == [0]


def test_eightfold_raises_on_changed_payload(monkeypatch):
    with pytest.raises(pydantic.ValidationError):
        _fetch(monkeypatch, {0: {"unexpected": {}}})


def test_eightfold_missing_name_raises_validation_error_with_path(monkeypatch):
    pages = {0: {"data": {"count": 1, "positions": [{"id": 1, "locations": []}]}}}
    with pytest.raises(pydantic.ValidationError) as exc:
        _fetch(monkeypatch, pages)
    assert "data.positions.0.name" in str(exc.value)


def test_eightfold_tolerates_missing_location_lists_and_extra_fields(monkeypatch):
    pages = {
        0: {
            "data": {
                "count": 2,
                "positions": [
                    {"id": 1, "name": "No locations", "department": "Intern"},
                    {**_position(2, "TM", ["Timisoara, Romania"]), "extra": {"a": 1}},
                ],
                "filterDef": {"huge": "blob"},
            }
        }
    }
    jobs, _ = _fetch(monkeypatch, pages)
    assert [j["id"] for j in jobs] == ["2"]
