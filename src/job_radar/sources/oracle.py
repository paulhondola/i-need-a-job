from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Location(ApiModel):
    Name: str | None = None


class _Requisition(ApiModel):
    Id: str | int
    Title: str
    PrimaryLocation: str | None = None
    secondaryLocations: list[_Location] | None = None


class _Page(ApiModel):
    TotalJobsCount: int
    requisitionList: list[_Requisition]


class _Response(ApiModel):
    items: list[_Page]


def fetch(
    api_host: str,
    site: str,
    job_url_prefix: str,
    company: str,
    city_filter: CityFilter = DEFAULT_CITY_FILTER,
) -> list[dict]:
    """Oracle Recruiting Cloud. api_host is the *.oraclecloud.com host the careers site redirects to."""
    url = f"https://{api_host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    jobs, offset = [], 0
    while True:
        params = {
            "onlyData": "true",
            "expand": "requisitionList.secondaryLocations",
            "finder": f"findReqs;siteNumber={site},limit=200,offset={offset},sortBy=POSTING_DATES_DESC",
        }
        page = _Response.model_validate(
            HTTP.get(url, params=params).raise_for_status().json()
        ).items[0]
        rows = page.requisitionList
        for r in rows:
            locations = [
                loc
                for loc in [
                    r.PrimaryLocation,
                    *(s.Name for s in (r.secondaryLocations or [])),
                ]
                if loc
            ]
            if any(city_filter.matches(loc) for loc in locations):
                jobs.append(
                    {
                        "id": str(r.Id),
                        "title": r.Title,
                        "company": company,
                        "location": "; ".join(locations),
                        "url": f"{job_url_prefix}{r.Id}",
                    }
                )
        offset += len(rows)
        if not rows or offset >= page.TotalJobsCount:
            return jobs
