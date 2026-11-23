from pydantic import Field

from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Position(ApiModel):
    id: int | str
    name: str
    locations: list[str] = Field(default_factory=list)
    standardizedLocations: list[str] = Field(default_factory=list)


class _Data(ApiModel):
    count: int
    positions: list[_Position]


class _Response(ApiModel):
    data: _Data


def fetch(
    host: str,
    domain: str,
    company: str,
    city_filter: CityFilter = DEFAULT_CITY_FILTER,
) -> list[dict]:
    """Eightfold careers site (e.g. careers.qualcomm.com). Searches all of Romania, filters by city here."""
    url = f"https://{host}/api/pcsx/search"
    jobs, start = [], 0
    while True:
        params = {
            "domain": domain,
            "query": "",
            "location": "Romania",
            "start": start,
            "sort_by": "timestamp",
        }
        data = _Response.model_validate(
            HTTP.get(url, params=params).raise_for_status().json()
        ).data
        positions = data.positions
        for p in positions:
            locations = [*p.locations, *p.standardizedLocations]
            if any(city_filter.matches(loc) for loc in locations):
                jobs.append(
                    {
                        "id": str(p.id),
                        "title": p.name,
                        "company": company,
                        "location": "; ".join(locations),
                        "url": f"https://{host}/careers/job/{p.id}",
                    }
                )
        start += len(positions)
        if not positions or start >= data.count:
            return jobs
