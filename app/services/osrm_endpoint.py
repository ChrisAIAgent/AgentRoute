"""Province-scoped OSRM endpoint resolution.

Transport never crosses province borders, so each province is served by its
own OSRM instance. A project's city selects its province's configured URL.
A city key takes precedence over the province key for cross-border metro
areas (e.g. Ottawa–Gatineau needs one index spanning both provinces);
unmapped cities and city-less projects fall back to the single OSRM_URL.
"""
from app import cities
from app.config import OSRM_URL, OSRM_URLS


def endpoint_for_city(city_code):
    city = cities.city_or_none(city_code) if city_code else None
    if city:
        url = OSRM_URLS.get(city['code']) or OSRM_URLS.get(city['province'])
        if url:
            return url
    return OSRM_URL
