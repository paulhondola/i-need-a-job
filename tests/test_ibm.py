import json

import httpx

from job_radar.client import HTTP
from job_radar.sources import FETCHERS


def test_ibm_paginates_and_filters_using_structured_cities(monkeypatch):
    def hit(id, title, location, cities=None, workplace="Hybrid"):
        source = {
            "field_text_01": id,
            "title": title,
            "url": f"https://careers.ibm.com/careers/JobDetail?jobId={id}",
            "field_keyword_17": workplace,
            "field_keyword_19": location,
        }
        if cities is not None:
            source["field_keyword_21"] = cities
        return {"_source": source}

    pages = {
        0: [
            hit(
                1, "Multi-city developer", "Multiple Cities", ["TIMISOARA", "Bucharest"]
            ),
            hit(2, "Bucharest developer", "Bucharest, RO"),
        ],
        2: [hit(3, "Remote developer", "Romania", workplace="Remote")],
    }
    seen_offsets = []

    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == "https://www-api.ibm.com/search/api/v2"
        body = json.loads(request.content)
        assert body["scopes"] == ["careers2"]
        assert body["query"]["bool"]["filter"] == [
            {"terms": {"field_keyword_05": ["Romania"]}}
        ]
        offset = body["from"]
        seen_offsets.append(offset)
        return httpx.Response(
            200, json={"hits": {"total": {"value": 3}, "hits": pages[offset]}}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(HTTP, "post", client.post)
        jobs = FETCHERS["IBM"]()

    assert seen_offsets == [0, 2]
    assert jobs == [
        {
            "id": "1",
            "title": "Multi-city developer",
            "company": "IBM",
            "location": "TIMISOARA, Bucharest",
            "url": "https://careers.ibm.com/careers/JobDetail?jobId=1",
        },
        {
            "id": "3",
            "title": "Remote developer",
            "company": "IBM",
            "location": "Remote, Romania",
            "url": "https://careers.ibm.com/careers/JobDetail?jobId=3",
        },
    ]
