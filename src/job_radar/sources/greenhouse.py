from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Location(ApiModel):
    name: str | None = None


class _Job(ApiModel):
    id: int | str
    title: str
    absolute_url: str
    location: _Location | None = None


class _Response(ApiModel):
    jobs: list[_Job]


def fetch(
    board: str, company: str, city_filter: CityFilter = DEFAULT_CITY_FILTER
) -> list[dict]:
    data = _Response.model_validate(
        HTTP.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs")
        .raise_for_status()
        .json()
    )
    jobs = []
    for j in data.jobs:
        loc = (j.location.name if j.location else None) or ""
        if any(city_filter.matches(part) for part in loc.split(";")):
            jobs.append(
                {
                    "id": str(j.id),
                    "title": j.title,
                    "company": company,
                    "location": loc,
                    "url": j.absolute_url,
                }
            )
    return jobs
