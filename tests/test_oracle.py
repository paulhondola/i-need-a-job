import re

import httpx
import pytest

from job_radar.cities import parse_city_filter
from job_radar.sources import oracle


def test_oracle_pagination_secondary_locations_and_null_primary_location(monkeypatch):
    pages = {
        0: {
            "items": [
                {
                    "TotalJobsCount": 4,
                    "requisitionList": [
                        {
                            "Id": "10",
                            "Title": "Null Primary Location Role",
                            "PrimaryLocation": None,
                            "secondaryLocations": [{"Name": None}],
                        },
                        {
                            "Id": "11",
                            "Title": "Secondary Timisoara Engineer",
                            "PrimaryLocation": "Bucharest, Romania",
                            "secondaryLocations": [
                                {"Name": None},
                                {"Name": "Timișoara, Romania"},
                            ],
                        },
                    ],
                }
            ]
        },
        2: {
            "items": [
                {
                    "TotalJobsCount": 4,
                    "requisitionList": [
                        {
                            "Id": "12",
                            "Title": "Primary Timisoara Engineer",
                            "PrimaryLocation": "Timisoara, Romania",
                            "secondaryLocations": [],
                        },
                        {
                            "Id": "13",
                            "Title": "Cluj Engineer",
                            "PrimaryLocation": "Cluj-Napoca, Romania",
                            "secondaryLocations": [],
                        },
                    ],
                }
            ]
        },
    }
    seen_offsets: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        finder = req.url.params["finder"]
        match = re.search(r"offset=(\d+)", finder)
        assert match is not None
        offset = int(match.group(1))
        seen_offsets.append(offset)
        return httpx.Response(200, json=pages[offset])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(oracle, "HTTP", client)

    jobs = oracle.fetch(
        api_host="example.fa.ocs.oraclecloud.com",
        site="CX_1",
        job_url_prefix="https://careers.example.com/job/",
        company="ExampleCo",
    )

    assert seen_offsets == [0, 2]
    assert jobs == [
        {
            "id": "11",
            "title": "Secondary Timisoara Engineer",
            "company": "ExampleCo",
            "location": "Bucharest, Romania; Timișoara, Romania",
            "url": "https://careers.example.com/job/11",
        },
        {
            "id": "12",
            "title": "Primary Timisoara Engineer",
            "company": "ExampleCo",
            "location": "Timisoara, Romania",
            "url": "https://careers.example.com/job/12",
        },
    ]


def test_oracle_filters_by_custom_city_filter(monkeypatch):
    page = {
        "items": [
            {
                "TotalJobsCount": 4,
                "requisitionList": [
                    {
                        "Id": "10",
                        "Title": "Null Primary Location Role",
                        "PrimaryLocation": None,
                        "secondaryLocations": [{"Name": None}],
                    },
                    {
                        "Id": "11",
                        "Title": "Secondary Timisoara Engineer",
                        "PrimaryLocation": "Bucharest, Romania",
                        "secondaryLocations": [{"Name": "Timișoara, Romania"}],
                    },
                    {
                        "Id": "12",
                        "Title": "Primary Timisoara Engineer",
                        "PrimaryLocation": "Timisoara, Romania",
                        "secondaryLocations": [],
                    },
                    {
                        "Id": "13",
                        "Title": "Cluj Engineer",
                        "PrimaryLocation": "Cluj-Napoca, Romania",
                        "secondaryLocations": [],
                    },
                ],
            }
        ]
    }
    client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=page))
    )
    monkeypatch.setattr(oracle, "HTTP", client)

    cluj = oracle.fetch(
        api_host="example.fa.ocs.oraclecloud.com",
        site="CX_1",
        job_url_prefix="https://careers.example.com/job/",
        company="ExampleCo",
        city_filter=parse_city_filter(["cluj"]),
    )
    assert [j["id"] for j in cluj] == ["13"]

    all_ro = oracle.fetch(
        api_host="example.fa.ocs.oraclecloud.com",
        site="CX_1",
        job_url_prefix="https://careers.example.com/job/",
        company="ExampleCo",
        city_filter=parse_city_filter(["all"]),
    )
    assert [j["id"] for j in all_ro] == ["11", "12", "13"]


def _serve(monkeypatch, payload):
    monkeypatch.setattr(
        oracle,
        "HTTP",
        httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        ),
    )


def _fetch(**kwargs):
    return oracle.fetch(
        api_host="example.fa.ocs.oraclecloud.com",
        site="CX_1",
        job_url_prefix="https://careers.example.com/job/",
        company="ExampleCo",
        **kwargs,
    )


def test_oracle_missing_title_raises_validation_error_with_path(monkeypatch):
    import pydantic

    _serve(
        monkeypatch,
        {
            "items": [
                {
                    "TotalJobsCount": 1,
                    "requisitionList": [{"Id": "1", "PrimaryLocation": "Timisoara"}],
                }
            ]
        },
    )
    with pytest.raises(pydantic.ValidationError) as exc:
        _fetch()
    assert "items.0.requisitionList.0.Title" in str(exc.value)


def test_oracle_tolerates_int_id_extra_fields_and_null_secondary(monkeypatch):
    _serve(
        monkeypatch,
        {
            "items": [
                {
                    "TotalJobsCount": 1,
                    "Extra": 1,
                    "requisitionList": [
                        {
                            "Id": 77,
                            "Title": "T",
                            "PrimaryLocation": "Timisoara, Romania",
                            "secondaryLocations": None,
                            "PostedDate": "x",
                        }
                    ],
                }
            ]
        },
    )
    assert [j["id"] for j in _fetch()] == ["77"]
