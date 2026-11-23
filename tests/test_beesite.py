import json

import httpx

from job_radar.cities import parse_city_filter
from job_radar.sources import beesite


def _item(id: int, title: str, city: str | None) -> dict:
    locs = [{"CityName": city}] if city is not None else []
    return {
        "MatchedObjectDescriptor": {
            "ID": id,
            "PositionTitle": title,
            "PositionURI": f"https://jobs.porsche.com/{id}",
            "PositionLocation": locs,
            "ParentOrganizationName": "Porsche Engineering Romania",
        }
    }


def test_beesite_queries_romania_only_strips_city_and_filters(monkeypatch):
    seen_criteria = []
    payload = {
        "SearchResult": {
            "SearchResultItems": [
                _item(1, "Python Dev", "Timisoara"),
                _item(2, "Cloud Dev", "Bucharest "),
                _item(3, "Embedded Dev", "Cluj"),
                _item(4, "Plant IT", "Jucu"),
                _item(5, "Missing Loc", None),
            ]
        }
    }

    def handler(req: httpx.Request) -> httpx.Response:
        query = json.loads(req.url.params["data"])
        seen_criteria.append(query["SearchCriteria"])
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(beesite, "HTTP", client)

    tm = beesite.fetch_porsche()
    assert [j["id"] for j in tm] == ["1"]
    assert all(c["CriterionName"] != "PositionLocation.City" for c in seen_criteria[0])
    assert {
        "CriterionName": "PositionLocation.Country",
        "CriterionValue": ["176"],
    } in seen_criteria[0]

    buc_cluj = beesite.fetch_porsche(city_filter=parse_city_filter(["bucharest,cluj"]))
    assert [(j["id"], j["location"]) for j in buc_cluj] == [
        ("2", "Bucharest"),
        ("3", "Cluj"),
    ]

    all_ro = beesite.fetch_porsche(city_filter=parse_city_filter(["all"]))
    assert [j["id"] for j in all_ro] == ["1", "2", "3", "4", "5"]


def test_beesite_matches_multi_location_posting_and_ignores_null_entries(monkeypatch):
    payload = {
        "SearchResult": {
            "SearchResultItems": [
                {
                    "MatchedObjectDescriptor": {
                        "ID": 10,
                        "PositionTitle": "Multi-Office Engineer",
                        "PositionURI": "https://jobs.porsche.com/10",
                        "PositionLocation": [
                            {"CityName": "Bucharest "},
                            {"CityName": "Timisoara "},
                        ],
                        "ParentOrganizationName": "Porsche Engineering Romania",
                    }
                },
                {
                    "MatchedObjectDescriptor": {
                        "ID": 11,
                        "PositionTitle": "Null Location Entry",
                        "PositionURI": "https://jobs.porsche.com/11",
                        "PositionLocation": [None],
                        "ParentOrganizationName": "Porsche Engineering Romania",
                    }
                },
            ]
        }
    }
    client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    )
    monkeypatch.setattr(beesite, "HTTP", client)

    tm = beesite.fetch_porsche()
    assert [(j["id"], j["location"]) for j in tm] == [("10", "Bucharest; Timisoara")]

    all_ro = beesite.fetch_porsche(city_filter=parse_city_filter(["all"]))
    assert [(j["id"], j["location"]) for j in all_ro] == [
        ("10", "Bucharest; Timisoara"),
        ("11", ""),
    ]


def _serve_items(monkeypatch, items):
    payload = {"SearchResult": {"SearchResultItems": items}}
    monkeypatch.setattr(
        beesite,
        "HTTP",
        httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        ),
    )


def _descriptor_item(**descriptor):
    return {
        "MatchedObjectDescriptor": {
            "ID": "1",
            "PositionTitle": "Dev",
            "PositionURI": "https://jobs.porsche.com/x",
            "ParentOrganizationName": "Porsche Engineering",
            "PositionLocation": [{"CityName": "Timisoara"}],
            **descriptor,
        }
    }


def test_beesite_missing_title_raises_validation_error_with_path(monkeypatch):
    import pydantic
    import pytest

    item = _descriptor_item()
    del item["MatchedObjectDescriptor"]["PositionTitle"]
    _serve_items(monkeypatch, [item])
    with pytest.raises(pydantic.ValidationError) as exc:
        beesite.fetch_porsche()
    assert (
        "SearchResult.SearchResultItems.0.MatchedObjectDescriptor.PositionTitle"
        in str(exc.value)
    )


def test_beesite_tolerates_null_and_non_dict_locations_and_int_id(monkeypatch):
    _serve_items(
        monkeypatch,
        [
            _descriptor_item(
                ID=5, PositionLocation=[None, "junk", {"CityName": "Timisoara"}]
            ),
            _descriptor_item(ID="6", PositionLocation=None, Extra={"a": 1}),
        ],
    )
    assert [j["id"] for j in beesite.fetch_porsche()] == ["5"]
