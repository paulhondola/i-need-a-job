from pydantic import Field

from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Posting(ApiModel):
    id: int | str = Field(alias="field_text_01")
    title: str
    url: str
    workplace: str | None = Field(default=None, alias="field_keyword_17")
    location: str | None = Field(default=None, alias="field_keyword_19")
    cities: list[str] = Field(default_factory=list, alias="field_keyword_21")


class _Hit(ApiModel):
    source: _Posting = Field(alias="_source")


class _Total(ApiModel):
    value: int


class _Hits(ApiModel):
    total: _Total
    hits: list[_Hit]


class _Response(ApiModel):
    hits: _Hits


def fetch(city_filter: CityFilter = DEFAULT_CITY_FILTER) -> list[dict]:
    """Query IBM Careers' Romanian postings and apply the selected cities."""
    jobs, offset = [], 0
    while True:
        hits = _Response.model_validate(
            HTTP.post(
                "https://www-api.ibm.com/search/api/v2",
                json={
                    "appId": "careers",
                    "scopes": ["careers2"],
                    "query": {
                        "bool": {
                            "filter": [{"terms": {"field_keyword_05": ["Romania"]}}]
                        }
                    },
                    "size": 100,
                    "from": offset,
                    "sort": [{"_score": "desc"}],
                    "lang": "zz",
                    "localeSelector": {},
                    "sm": {"query": "", "lang": "zz"},
                    "_source": [
                        "field_text_01",
                        "title",
                        "url",
                        "field_keyword_17",
                        "field_keyword_19",
                        "field_keyword_21",
                    ],
                },
            )
            .raise_for_status()
            .json()
        ).hits
        for hit in hits.hits:
            posting = hit.source
            location = ", ".join(posting.cities) or posting.location or ""
            if (posting.workplace or "").casefold() in {"remote", "remote only"}:
                location = "Remote, Romania"
            if city_filter.is_all or city_filter.matches(location):
                jobs.append(
                    {
                        "id": str(posting.id),
                        "title": posting.title,
                        "company": "IBM",
                        "location": location or "Romania",
                        "url": posting.url,
                    }
                )
        offset += len(hits.hits)
        if not hits.hits or offset >= hits.total.value:
            return jobs
