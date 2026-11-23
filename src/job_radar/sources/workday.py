from pydantic import Field

from job_radar.cities import DEFAULT_CITY_FILTER, CityFilter
from job_radar.client import HTTP
from job_radar.sources._base import ApiModel


class _Facet(ApiModel):
    facetParameter: str | None = None
    id: str | None = None
    descriptor: str | None = None
    values: list["_Facet"] = Field(default_factory=list)


class _FacetsResponse(ApiModel):
    facets: list[_Facet]


class _Posting(ApiModel):
    externalPath: str | None = None
    title: str | None = None
    locationsText: str | None = None


class _JobsResponse(ApiModel):
    total: int = 0
    jobPostings: list[_Posting]


def fetch(
    host: str,
    tenant: str,
    site: str,
    company: str,
    city_filter: CityFilter = DEFAULT_CITY_FILTER,
) -> list[dict]:
    """host e.g. "intel.wd1.myworkdayjobs.com", tenant "intel", site "External"."""
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    body = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}
    facets = _FacetsResponse.model_validate(
        HTTP.post(url, json=body).raise_for_status().json()
    ).facets
    # Raises StopIteration if Workday changes the facet shape (better than silently returning []).
    group = next(f for f in facets if f.facetParameter == "locationMainGroup")
    locations = next(g for g in group.values if g.facetParameter == "locations").values
    for v in locations:
        if v.id is None or v.descriptor is None:
            raise ValueError("Workday location facet missing id or descriptor")
    matched = [
        v
        for v in locations
        if v.id and v.descriptor and city_filter.matches(v.descriptor)
    ]
    ids = [v.id for v in matched]
    if not ids:
        return []
    body["appliedFacets"] = {"locations": ids}
    jobs, total = [], 0
    while True:
        page = _JobsResponse.model_validate(
            HTTP.post(url, json=body).raise_for_status().json()
        )
        if body["offset"] == 0:
            if "total" not in page.model_fields_set:
                raise ValueError("Workday first page missing total")
            total = page.total
        for p in page.jobPostings:
            if p.externalPath is None or p.title is None:
                continue
            jobs.append(
                {
                    "id": p.externalPath.rsplit("_", 1)[-1],
                    "title": p.title,
                    "company": company,
                    "location": p.locationsText
                    or "; ".join(v.descriptor or "" for v in matched),
                    "url": f"https://{host}/{site}{p.externalPath}",
                }
            )
        body["offset"] += 20
        if not page.jobPostings or body["offset"] >= total:
            return jobs
