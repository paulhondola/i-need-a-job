from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Location(ApiModel):
    remote: bool | None = None
    city: str | None = None
    fullLocation: str | None = None


class _Company(ApiModel):
    identifier: str


class _Posting(ApiModel):
    id: str
    name: str
    location: _Location
    company: _Company


class _Page(ApiModel):
    totalFound: int
    content: list[_Posting]


def fetch(
    slug: str, company: str, city_filter: CityFilter = DEFAULT_CITY_FILTER
) -> list[dict]:
    # The API's own city filter doesn't fold diacritics ("Timisoara" misses "Timișoara"), so filter by country only.
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    jobs, offset = [], 0
    while True:
        page = _Page.model_validate(
            HTTP.get(url, params={"country": "ro", "limit": 100, "offset": offset})
            .raise_for_status()
            .json()
        )
        for p in page.content:
            # Remote roles and --city all count too: the query is already limited to Romania.
            if (
                p.location.remote
                or city_filter.is_all
                or city_filter.matches(p.location.city or "")
            ):
                jobs.append(
                    {
                        "id": p.id,
                        "title": p.name,
                        "company": company,
                        "location": p.location.fullLocation
                        or p.location.city
                        or "Romania",
                        "url": f"https://jobs.smartrecruiters.com/{p.company.identifier}/{p.id}",
                    }
                )
        offset += len(page.content)
        if not page.content or offset >= page.totalFound:
            return jobs
