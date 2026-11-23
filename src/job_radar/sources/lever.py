from pydantic import TypeAdapter

from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Categories(ApiModel):
    allLocations: list[str] | None = None
    location: str | None = None


class _Posting(ApiModel):
    id: str
    text: str
    hostedUrl: str
    categories: _Categories


_POSTINGS = TypeAdapter(list[_Posting])


def fetch(
    slug: str,
    company: str,
    api_host: str = "api.lever.co",
    city_filter: CityFilter = DEFAULT_CITY_FILTER,
) -> list[dict]:
    """Lever postings API. EU-hosted boards (jobs.eu.lever.co) use api_host="api.eu.lever.co"."""
    postings = _POSTINGS.validate_python(
        HTTP.get(f"https://{api_host}/v0/postings/{slug}", params={"mode": "json"})
        .raise_for_status()
        .json()
    )
    jobs = []
    for p in postings:
        locations = p.categories.allLocations or [p.categories.location or ""]
        if any(city_filter.matches(loc) for loc in locations):
            jobs.append(
                {
                    "id": p.id,
                    "title": p.text,
                    "company": company,
                    "location": "; ".join(locations),
                    "url": p.hostedUrl,
                }
            )
    return jobs
