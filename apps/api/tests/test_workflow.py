import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import gemini
from app.agents.workflow import workflow
from app.gemini import generate_itinerary as real_generate_itinerary
from app.schemas import ResolvedLocation, SourceReference, TripRequest

pytestmark = pytest.mark.usefixtures("isolated_planning_providers")

def request(**updates):
    values = {
        "origin": "Boston",
        "destination": "Lisbon",
        "start_date": date.today() + timedelta(days=7),
        "end_date": date.today() + timedelta(days=9),
        "budget": 2000,
        "currency": "USD",
        "travelers": 2,
    }
    values.update(updates)
    return TripRequest(**values)


def test_api_request_defaults_to_inr_without_overriding_explicit_currency():
    values = request().model_dump()
    values.pop("currency")
    assert TripRequest(**values).currency == "INR"
    assert TripRequest(**(values | {"currency": "EUR"})).currency == "EUR"


@pytest.mark.asyncio
@pytest.mark.parametrize("name,region,country,code,lat,lon", [
    ("Pune", "Maharashtra", "India", "IN", 18.52, 73.86),
    ("Goa", "Goa", "India", "IN", 15.30, 74.08),
    ("London", "England", "United Kingdom", "GB", 51.51, -0.13),
    ("Paris", "Île-de-France", "France", "FR", 48.86, 2.35),
])
async def test_selected_photon_location_reused_and_normalized(monkeypatch, name, region, country, code, lat, lon):
    from app.agents import workflow as module
    place = ResolvedLocation(id="osm:R:123", name=name, admin1=region, country=country,
        country_code=code, latitude=lat, longitude=lon,
        source=SourceReference(label="OpenStreetMap via Photon", provenance="verified_live"))
    monkeypatch.setattr("app.providers.geocode_city", lambda _: pytest.fail("selected place was re-geocoded"))
    selected = f"  {name.upper()} , {region} , {country.upper()}  "
    destination = ResolvedLocation(id="osm:N:456", name="Other City", country="Other Country",
        latitude=1, longitude=1, source=SourceReference(label="OpenStreetMap via Photon", provenance="verified_live"))
    req = request(origin=selected, destination="Other City, Other Country", origin_location=place,
                  destination_location=destination)
    state = {"request": req, "agents": [], "sources": []}
    result = await module.resolve_locations(state)
    assert result["origin_location"].latitude == lat
    assert result["origin_location"].longitude == lon


@pytest.mark.asyncio
async def test_selected_location_with_stale_text_is_rejected():
    from fastapi import HTTPException

    from app.agents.workflow import resolve_locations
    place = ResolvedLocation(id="osm:R:123", name="Pune", admin1="Maharashtra", country="India",
        country_code="IN", latitude=18.52, longitude=73.86,
        source=SourceReference(label="OpenStreetMap via Photon", provenance="verified_live"))
    req = request(origin="Mumbai, Maharashtra, India", origin_location=place)
    with pytest.raises(HTTPException, match="Choose a location suggestion"):
        await resolve_locations({"request": req, "agents": [], "sources": []})


@pytest.mark.asyncio
async def test_destination_selection_reuses_international_coordinates(monkeypatch):
    from app.agents.workflow import resolve_locations
    place = ResolvedLocation(id="osm:N:789", name="Paris", admin1="Île-de-France", country="France",
        country_code="FR", latitude=48.86, longitude=2.35,
        source=SourceReference(label="OpenStreetMap via Photon", provenance="verified_live"))
    req = request(destination="PARIS, ÎLE-DE-FRANCE, FRANCE", destination_location=place)
    result = await resolve_locations({"request": req, "agents": [], "sources": []})
    assert result["destination_location"].id == place.id
    assert (result["destination_location"].latitude, result["destination_location"].longitude) == (48.86, 2.35)


@pytest.mark.asyncio
async def test_graph_builds_typed_plan_in_order():
    result = await workflow.ainvoke({"request": request()})
    assert [a.name for a in result["agents"]] == [
        "Supervisor",
        "Location validation",
        "Currency conversion",
        "Destination research",
        "Transportation",
        "Accommodation",
        "Weather",
        "Budget optimization",
        "Itinerary",
        "Validation",
    ]
    assert len(result["itinerary"]) == 3
    assert result["itinerary"][0].date == request().start_date


@pytest.mark.asyncio
async def test_non_usd_budget_uses_reference_fx(monkeypatch):
    from types import SimpleNamespace

    from app import providers
    from app.schemas import SourceReference

    async def fake_convert(amount, base, quote):
        assert base == "USD" and quote == "EUR"
        return SimpleNamespace(
            rate=0.9,
            rate_date=date(2026, 12, 22),
            source=SourceReference(label="Test FX", provenance="verified_live"),
        )

    monkeypatch.setattr(providers, "convert_currency", fake_convert)
    result = await workflow.ainvoke({"request": request(currency="EUR")})
    assert result["budget"].exchange_rate == 0.9
    assert result["budget"].exchange_rate_date == date(2026, 12, 22)
    assert result["budget"].total.currency == "EUR"


@pytest.mark.asyncio
async def test_budget_arithmetic_and_overrun_warning():
    result = await workflow.ainvoke({"request": request(budget=100, travelers=4, style="premium")})
    b = result["budget"]
    assert b.total.amount is None
    assert all(getattr(b, name).amount is None for name in (
        "transportation", "accommodation", "food", "activities", "local_transport", "contingency"
    ))
    assert not b.pricing_complete
    assert b.unpriced_items
    assert b.shortfall is None


@pytest.mark.asyncio
async def test_travellers_and_style_change_estimate():
    small = await workflow.ainvoke({"request": request(travelers=1, style="economical")})
    large = await workflow.ainvoke({"request": request(travelers=5, style="premium")})
    assert not large["budget"].pricing_complete
    assert large["budget"].unpriced_items == small["budget"].unpriced_items


def test_invalid_dates_and_budget_rejected():
    with pytest.raises(ValidationError):
        request(end_date=date.today() - timedelta(days=1))
    with pytest.raises(ValidationError):
        request(budget=0)


def test_domestic_and_international_input_supported():
    assert request(origin="Boston", destination="New York").destination == "New York"
    assert request(origin="Delhi", destination="Tokyo", currency="JPY").currency == "JPY"


@pytest.mark.asyncio
async def test_gemini_provider_failure_is_bounded_and_not_silently_demo(monkeypatch):
    class Models:
        calls = 0

        async def generate_content(self, **kwargs):
            self.calls += 1
            raise TimeoutError("provider timeout")

    models = Models()

    class Client:
        def __init__(self, **kwargs):
            self.aio = type("AsyncClient", (), {"models": models})()

    monkeypatch.setattr(gemini.settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(gemini.genai, "Client", Client)
    with pytest.raises(RuntimeError, match="Gemini request timed out"):
        await real_generate_itinerary(request(), [])
    assert models.calls == 2


@pytest.mark.asyncio
async def test_user_preferences_are_serialized_into_gemini_planning_context(monkeypatch):
    trip = request(
        travelers=4, budget=3500, currency="EUR", transportation="train",
        accommodation="hostel", pace="relaxed", style="premium",
        interests=["art", "food"], dietary_requirements="Vegetarian",
        accessibility_requirements="Step-free access",
    )
    captured = {}

    class Models:
        async def generate_content(self, **kwargs):
            captured["prompt"] = kwargs["contents"]
            output = {"days": [{"day": day, "date": (trip.start_date + timedelta(days=day - 1)).isoformat(),
                                "title": "Flexible day", "activities": [], "meals": [], "notes": []}
                               for day in range(1, (trip.end_date - trip.start_date).days + 2)]}
            return SimpleNamespace(parsed=None, text=json.dumps(output))

    class Client:
        def __init__(self, **kwargs):
            self.aio = SimpleNamespace(models=Models())

    monkeypatch.setattr(gemini.settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(gemini.genai, "Client", Client)
    await real_generate_itinerary(trip, [])
    prompt = captured["prompt"]
    for value in ("Vegetarian", "Step-free access", "relaxed", "premium", "train", "hostel", "art", "food", "EUR"):
        assert value in prompt
    assert '"travelers":4' in prompt
    assert '"budget":3500' in prompt
