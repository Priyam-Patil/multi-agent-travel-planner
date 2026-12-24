from datetime import date, timedelta
from typing import ClassVar

import pytest

from app import providers
from app.providers import (
    GeoLocation,
    RouteRequest,
    convert_currency,
    discover_stays,
    driving_distance_matrix,
    driving_route,
    forecast,
    geocode_city,
    research_destination,
)
from app.schemas import SourceReference


@pytest.mark.asyncio
async def test_stay_discovery_filters_unrelated_and_unnamed_entries(monkeypatch):
    async def fake_get_json(url, params=None):
        assert "overpass-api.de" in url
        return {"elements": [
            {"type": "node", "id": 1, "lat": 15.51, "lon": 73.84,
             "tags": {"name": "Sourced Guest House", "tourism": "guest_house"}},
            {"type": "node", "id": 2, "lat": 24.59, "lon": 72.71,
             "tags": {"name": "Far Away Hotel", "tourism": "hotel"}},
            {"type": "node", "id": 3, "lat": 15.52, "lon": 73.85,
             "tags": {"tourism": "hotel"}},
        ]}

    monkeypatch.setattr(providers, "_get_json", fake_get_json)
    place = GeoLocation(name="Goa", latitude=15.5, longitude=73.83,
                        source=SourceReference(label="Test", provenance="verified_live"))
    stays = await discover_stays(place)
    assert len(stays) == 1
    assert stays[0].name == "Sourced Guest House"
    assert stays[0].source.provenance == "verified_live"


@pytest.mark.asyncio
async def test_stay_discovery_falls_back_to_secondary_overpass_mirror(monkeypatch):
    from fastapi import HTTPException

    called_urls = []

    async def fake_get_json(url, params=None):
        called_urls.append(url)
        if "overpass-api.de" in url:
            raise HTTPException(status_code=502, detail="Overpass busy")
        return {"elements": [
            {"type": "way", "id": 99, "center": {"lat": 15.51, "lon": 73.84},
             "tags": {"name": "Mirror Hotel", "tourism": "hotel"}},
        ]}

    monkeypatch.setattr(providers, "_get_json", fake_get_json)
    place = GeoLocation(name="Goa", latitude=15.5, longitude=73.83,
                        source=SourceReference(label="Test", provenance="verified_live"))
    stays = await discover_stays(place)
    assert len(called_urls) == 2
    assert len(stays) == 1
    assert stays[0].name == "Mirror Hotel"


@pytest.mark.asyncio
async def test_location_suggestions_use_photon_and_keep_ambiguous_regional_results(monkeypatch):
    async def fake_get_json(url, params=None):
        assert url == "https://photon.komoot.io/api/"
        assert params["q"] == "gOa"
        return {"features": [
            {"properties": {"name": "Goa", "state": "Goa", "country": "India",
                            "countrycode": "IN", "osm_type": "R", "osm_id": 123},
             "geometry": {"coordinates": [74.0, 15.4]}},
            {"properties": {"name": "Goa", "state": "Bicol Region", "country": "Philippines",
                            "countrycode": "PH", "osm_type": "N", "osm_id": 456},
             "geometry": {"coordinates": [123.0, 13.0]}},
            {"properties": {"name": "Goá", "state": "Galicia", "country": "Spain",
                            "countrycode": "ES", "osm_type": "N", "osm_id": 789},
             "geometry": {"coordinates": [-8.0, 42.0]}},
        ]}

    monkeypatch.setattr(providers, "_get_json", fake_get_json)
    results = await providers.suggest_locations(" gOa ")
    assert [(place.name, place.admin1, place.country) for place in results[:2]] == [
        ("Goa", "Goa", "India"), ("Goa", "Bicol Region", "Philippines")]
    assert results[2].name == "Goá"
    assert all(place.source.label == "OpenStreetMap via Photon" for place in results)


@pytest.mark.asyncio
async def test_location_suggestions_fall_back_to_open_meteo_without_fake_data(monkeypatch):
    from fastapi import HTTPException
    async def fake_get_json(url, params=None):
        if "photon.komoot.io" in url:
            raise HTTPException(status_code=502, detail="Unavailable")
        assert "geocoding-api.open-meteo.com" in url
        return {"results": [
            {"id": 123, "name": "Pune", "admin1": "Maharashtra", "country": "India",
             "country_code": "IN", "latitude": 18.52, "longitude": 73.86},
            {"id": 456, "name": "London", "admin1": "England", "country": "United Kingdom",
             "country_code": "GB", "latitude": 51.51, "longitude": -0.13},
        ]}
    monkeypatch.setattr(providers, "_get_json", fake_get_json)
    places = await providers.suggest_locations("PUNE")
    assert len(places) == 1
    assert (places[0].id, places[0].name, places[0].admin1, places[0].country) == (
        "geonames:123", "Pune", "Maharashtra", "India")
    assert (places[0].latitude, places[0].longitude) == (18.52, 73.86)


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


@pytest.mark.asyncio
async def test_osrm_distance_matrix_converts_metres_and_seconds(monkeypatch):
    async def fake_get_json(url, params=None):
        assert "/table/v1/driving/" in url
        assert params == {"annotations": "distance,duration"}
        return {"code": "Ok", "distances": [[0, 12500], [12600, 0]],
                "durations": [[0, 900], [960, 0]]}
    monkeypatch.setattr(providers, "_get_json", fake_get_json)
    matrix = await driving_distance_matrix(RouteRequest(coordinates=[(1, 2), (3, 4)]))
    assert matrix.distances == [[0, 12.5], [12.6, 0]]
    assert matrix.durations == [[0, 15], [16, 0]]
    assert matrix.source.provenance == "verified_live"
