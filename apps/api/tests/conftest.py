"""Isolated provider fixtures: no network calls or local Gemini quota in tests."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app import gemini, main, providers
from app.providers import GeoLocation, WeatherResult
from app.schemas import Activity, DailyPlan, SourceReference
from app.settings import settings
from app.trip_advice import prepare_itinerary


@pytest.fixture
def isolated_planning_providers(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-only-key")

    async def geocode(query):
        name = query.split(",")[0]
        is_india = name.casefold() in {"mumbai", "goa", "delhi"}
        is_origin = name.casefold() in {"boston", "mumbai", "delhi"}
        return GeoLocation(
            name=name, country="India" if is_india else "United States",
            country_code="IN" if is_india else "US",
            latitude=19.08 if is_origin else 15.5,
            longitude=72.88 if is_origin else 73.83,
            source=SourceReference(label="Test location fixture", provenance="verified_live"),
        )

    async def research(query, location=None):
        return SimpleNamespace(
            attractions=[], source=SourceReference(label="Test research fixture", provenance="verified_live"),
        )

    async def stays(location):
        return []

    async def forecast(query, start, end, location=None):
        return WeatherResult(
            location=location or await geocode(query), days=[], status="unavailable",
            provenance="unavailable",
            source=SourceReference(label="Test weather fixture", provenance="unavailable"),
        )

    async def convert(amount, base, quote):
        return SimpleNamespace(rate=1.0, rate_date=None,
                               source=SourceReference(label="Test FX fixture", provenance="verified_live"))

    async def generate(request, scaffold, instruction=None, requested_day=None, **kwargs):
        indices = [requested_day] if requested_day else range(1, len(scaffold) + 1)
        days = [DailyPlan(
            day=number, date=request.start_date + timedelta(days=number - 1),
            title="Visit an indoor gallery" if requested_day else f"Day {number}",
            activities=[Activity(title="Flexible walk")],
        ) for number in indices]
        return prepare_itinerary(days, request, requested_day)

    monkeypatch.setattr(providers, "geocode_city", geocode)
    monkeypatch.setattr(providers, "research_destination", research)
    monkeypatch.setattr(providers, "discover_stays", stays)
    monkeypatch.setattr(providers, "forecast", forecast)
    monkeypatch.setattr(providers, "convert_currency", convert)
    monkeypatch.setattr(gemini, "generate_itinerary", generate)
    monkeypatch.setattr(main, "geocode_city", geocode)
    monkeypatch.setattr(main, "research_destination", research)
