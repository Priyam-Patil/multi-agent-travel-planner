from datetime import date, timedelta
from typing import ClassVar

import pytest

from app import providers
from app.providers import (
    RouteRequest,
    convert_currency,
    driving_route,
    forecast,
    geocode_city,
    research_destination,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class FakeClient:
    responses: ClassVar[dict] = {}

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def get(self, url, params=None):
        for token, payload in self.responses.items():
            if token in url:
                return FakeResponse(payload)
        raise AssertionError(f"No fake response for {url}")


@pytest.mark.asyncio
async def test_destination_research_has_geolocated_attributed_places(monkeypatch):
    FakeClient.responses = {
        "geocoding-api": {
            "results": [{"name": "Berlin", "latitude": 52.52, "longitude": 13.4}]
        },
        "wikipedia.org": {
            "query": {
                "pages": [
                    {
                        "title": "Museum Island",
                        "fullurl": "https://en.wikipedia.org/wiki/Museum_Island",
                        "coordinates": [{"lat": 52.5169, "lon": 13.401}],
                        "extract": "Museum complex in Berlin.",
                    },
                    {"title": "No coordinates", "fullurl": "https://example.org"},
                ]
            }
        },
    }
    providers._cache.clear()
    monkeypatch.setattr(providers.httpx, "AsyncClient", FakeClient)
    result = await research_destination("Berlin")
    assert len(result.attractions) == 1
    assert result.attractions[0].name == "Museum Island"
    assert result.attractions[0].source.provenance == "verified_live"


@pytest.mark.asyncio
async def test_geocode_and_weather_contract(monkeypatch):
    today = date.today()
    FakeClient.responses = {
        "geocoding-api": {
            "results": [
                {
                    "name": "Lisbon",
                    "country": "Portugal",
                    "latitude": 38.7,
                    "longitude": -9.1,
                    "timezone": "Europe/Lisbon",
                }
            ]
        },
        "/v1/forecast": {
            "daily": {
                "time": [(today + timedelta(days=1)).isoformat()],
                "temperature_2m_min": [14],
                "temperature_2m_max": [22],
                "precipitation_probability_max": [10],
                "weather_code": [1],
            }
        },
    }
    providers._cache.clear()
    monkeypatch.setattr(providers.httpx, "AsyncClient", FakeClient)
    place = await geocode_city("Lisbon")
    result = await forecast("Lisbon", today + timedelta(days=1), today + timedelta(days=1))
    assert place.latitude == 38.7
    assert result.days[0].condition == "Partly cloudy"
    assert result.provenance == "verified_live"


@pytest.mark.asyncio
async def test_weather_outside_supported_window_is_explicit(monkeypatch):
    today = date.today()
    FakeClient.responses = {
        "geocoding-api": {"results": [{"name": "Lisbon", "latitude": 38.7, "longitude": -9.1}]}
    }
    providers._cache.clear()
    monkeypatch.setattr(providers.httpx, "AsyncClient", FakeClient)
    result = await forecast("Lisbon", today + timedelta(days=16), today + timedelta(days=18))
    assert result.days == []
    assert result.provenance == "unavailable"


@pytest.mark.asyncio
async def test_currency_and_route_results_are_provider_attributed(monkeypatch):
    FakeClient.responses = {
        "/v2/rates": [{"date": "2026-12-22", "base": "USD", "quote": "EUR", "rate": 0.92}],
        "/route/v1/driving/": {"code": "Ok", "routes": [{"distance": 12345, "duration": 1800}]},
    }
    providers._cache.clear()
    monkeypatch.setattr(providers.httpx, "AsyncClient", FakeClient)
    fx = await convert_currency(100, "USD", "EUR")
    route = await driving_route(RouteRequest(coordinates=[(38.7, -9.1), (38.8, -9.2)]))
    assert fx.converted_amount == 92
    assert fx.rate_date == date(2026, 12, 22)
    assert route.distance_km == 12.35
    assert route.duration_minutes == 30
    assert route.provenance == "verified_live"
