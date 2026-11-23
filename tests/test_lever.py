import httpx
import pydantic
import pytest

from job_radar.cities import parse_city_filter
from job_radar.sources import lever


def _use(monkeypatch, payload, seen=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(
        lever, "HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )


def _posting(id, text, categories):
    return {
        "id": id,
        "text": text,
        "hostedUrl": f"https://jobs.eu.lever.co/acme/{id}",
        "categories": categories,
    }


def test_lever_uses_eu_host_and_all_locations_with_location_fallback(monkeypatch):
    seen = []
    _use(
        monkeypatch,
        [
            _posting("a", "Multi", {"allLocations": ["Cluj", "Timișoara, Romania"]}),
            _posting("b", "Single", {"location": "Timisoara"}),
            _posting("c", "Elsewhere", {"location": "Bucharest"}),
            _posting("d", "No location", {}),
        ],
        seen,
    )
    jobs = lever.fetch(slug="acme", company="Acme", api_host="api.eu.lever.co")
    assert seen[0].url.host == "api.eu.lever.co"
    assert jobs == [
        {
            "id": "a",
            "title": "Multi",
            "company": "Acme",
            "location": "Cluj; Timișoara, Romania",
            "url": "https://jobs.eu.lever.co/acme/a",
        },
        {
            "id": "b",
            "title": "Single",
            "company": "Acme",
            "location": "Timisoara",
            "url": "https://jobs.eu.lever.co/acme/b",
        },
    ]


def test_lever_filters_by_custom_city_filter(monkeypatch):
    _use(
        monkeypatch,
        [
            _posting("a", "Cluj role", {"location": "Cluj-Napoca"}),
            _posting("b", "TM role", {"location": "Timisoara"}),
        ],
    )
    jobs = lever.fetch(
        slug="acme", company="Acme", city_filter=parse_city_filter(["cluj"])
    )
    assert [j["id"] for j in jobs] == ["a"]


def test_lever_payload_missing_field_raises_validation_error_with_path(monkeypatch):
    bad = _posting("a", "x", {"location": "Timisoara"})
    del bad["text"]
    _use(monkeypatch, [bad])
    with pytest.raises(pydantic.ValidationError) as exc:
        lever.fetch(slug="acme", company="Acme")
    assert "0.text" in str(exc.value)


def test_lever_tolerates_extra_and_null_optional_fields(monkeypatch):
    _use(
        monkeypatch,
        [
            {
                **_posting("a", "TM", {"allLocations": None, "location": "Timisoara"}),
                "extra": {"anything": 1},
            }
        ],
    )
    assert [j["id"] for j in lever.fetch(slug="acme", company="Acme")] == ["a"]
