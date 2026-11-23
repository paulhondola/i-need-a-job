import httpx

from job_radar.cities import parse_city_filter
from job_radar.sources import smartrecruiters


def posting(id, city=None, remote=False):
    loc = {"country": "ro", "remote": remote}
    if city:
        loc.update(city=city, fullLocation=f"{city}, , Romania")
    return {
        "id": id,
        "name": f"Job {id}",
        "company": {"identifier": "Nagarro1"},
        "location": loc,
    }


def test_keeps_timisoara_and_remote_romania_drops_other_cities(monkeypatch):
    page = {
        "totalFound": 3,
        "content": [
            posting("1", "Timișoara"),
            posting("2", remote=True),
            posting("3", "Bucharest"),
        ],
    }
    client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=page))
    )
    monkeypatch.setattr(smartrecruiters, "HTTP", client)
    jobs = smartrecruiters.fetch(slug="Nagarro1", company="Nagarro")
    assert [j["id"] for j in jobs] == ["1", "2"]
    assert jobs[1]["location"] == "Romania"


def test_smartrecruiters_custom_city_and_all_keeps_unlisted_romania_town(monkeypatch):
    page = {
        "totalFound": 4,
        "content": [
            posting("1", "Timișoara"),
            posting("2", remote=True),
            posting("3", "Bucharest"),
            posting("4", "Ghiroda"),
        ],
    }
    client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=page))
    )
    monkeypatch.setattr(smartrecruiters, "HTTP", client)

    buc = smartrecruiters.fetch(
        slug="Nagarro1",
        company="Nagarro",
        city_filter=parse_city_filter(["bucharest"]),
    )
    assert [j["id"] for j in buc] == ["2", "3"]

    all_ro = smartrecruiters.fetch(
        slug="Nagarro1",
        company="Nagarro",
        city_filter=parse_city_filter(["all"]),
    )
    assert [j["id"] for j in all_ro] == ["1", "2", "3", "4"]


def _serve(monkeypatch, page):
    monkeypatch.setattr(
        smartrecruiters,
        "HTTP",
        httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=page))
        ),
    )


def test_smartrecruiters_missing_name_raises_validation_error_with_path(monkeypatch):
    import pydantic
    import pytest

    _serve(
        monkeypatch,
        {
            "totalFound": 1,
            "content": [
                {
                    "id": "1",
                    "location": {"city": "Timisoara"},
                    "company": {"identifier": "X"},
                }
            ],
        },
    )
    with pytest.raises(pydantic.ValidationError) as exc:
        smartrecruiters.fetch(slug="x", company="X")
    assert "content.0.name" in str(exc.value)


def test_smartrecruiters_tolerates_null_location_parts_and_extra_fields(monkeypatch):
    _serve(
        monkeypatch,
        {
            "totalFound": 2,
            "offset": 0,
            "content": [
                {
                    "id": "1",
                    "name": "Remote role",
                    "location": {"remote": True, "city": None, "fullLocation": None},
                    "company": {"identifier": "X", "name": "X Corp"},
                    "department": {"label": "eng"},
                },
                {
                    "id": "2",
                    "name": "Cluj role",
                    "location": {"city": "Cluj-Napoca"},
                    "company": {"identifier": "X"},
                },
            ],
        },
    )
    jobs = smartrecruiters.fetch(slug="x", company="X")
    assert [(j["id"], j["location"]) for j in jobs] == [("1", "Romania")]
