"""Regression checks for the reported Mumbai to Goa planning failure."""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from app import providers
from app.agents.workflow import accommodation, budget, currency_agent, supervisor, transportation
from app.planning_costs import trip_context
from app.providers import GeoLocation, geocode_city, research_destination
from app.schemas import SourceReference, TripRequest


def location(name: str, lat: float, lon: float) -> GeoLocation:
    return GeoLocation(
        name=name,
        country="India",
        country_code="IN",
        latitude=lat,
        longitude=lon,
        source=SourceReference(label="Test geocoder", provenance="verified_live"),
    )


@pytest.mark.asyncio
async def test_goa_india_uses_qualified_region_and_rejects_wrong_country(monkeypatch):
    async def qualified(name: str, qualifier: str):
        assert (name, qualifier) == ("Goa", "India")
        return location("Goa", 15.5, 73.83)

    monkeypatch.setattr(providers, "_wiki_qualified_location", qualified)
    resolved = await geocode_city("Goa, India")
    assert resolved.country_code == "IN"
    assert (resolved.latitude, resolved.longitude) == (15.5, 73.83)
    selected_result = await geocode_city("Goa, Goa, India")
    assert selected_result.country_code == "IN"

    async def unavailable(name: str, qualifier: str):
        return None

    async def wrong_results(url: str, params=None):
        return {"results": [{
            "name": "Goa", "country": "Russia", "country_code": "RU",
            "admin1": "Dagestan", "latitude": 43.0, "longitude": 47.0,
        }]}

    monkeypatch.setattr(providers, "_wiki_qualified_location", unavailable)
    monkeypatch.setattr(providers, "_get_json", wrong_results)
    with pytest.raises(HTTPException) as error:
        await geocode_city("Goa, India")
    assert error.value.status_code == 422


@pytest.mark.asyncio
async def test_goa_attractions_use_validated_coordinates(monkeypatch):
    async def nearby_pages(url: str, params=None):
        if "query.wikidata.org" in url:
            return {"results": {"bindings": []}}
        assert params["ggscoord"] == "15.5|73.83"
        return {"query": {"pages": [
            {"title": "Nearby beach", "pageid": 1,
             "fullurl": "https://en.wikipedia.org/wiki/Nearby_beach",
             "coordinates": [{"lat": 15.51, "lon": 73.84}]},
            {"title": "Mount Abu", "pageid": 2,
             "fullurl": "https://en.wikipedia.org/wiki/Mount_Abu",
             "coordinates": [{"lat": 24.59, "lon": 72.71}]},
        ]}}

    monkeypatch.setattr(providers, "_get_json", nearby_pages)
    result = await research_destination("Goa, India", location("Goa", 15.5, 73.83))
    assert [place.name for place in result.attractions] == ["Nearby beach"]


@pytest.mark.asyncio
async def test_mumbai_goa_budget_is_practical_and_arithmetically_consistent():
    request = TripRequest(
        origin="Mumbai, India", destination="Goa, India",
        start_date=date.today() + timedelta(days=7), end_date=date.today() + timedelta(days=8),
        travelers=1, budget=15000, currency="INR", style="balanced",
        interests=["food", "nature", "outdoors"],
    )
    state = {"request": request, **supervisor({"request": request}),
             "origin_location": location("Mumbai", 19.08, 72.88),
             "destination_location": location("Goa", 15.5, 73.83)}
    state.update(await currency_agent(state))
    state.update(transportation(state))
    state.update(accommodation(state))
    state.update(budget(state))
    estimate = state["budget"]
    assert estimate.accommodation.amount is None
    assert estimate.accommodation.provenance == "unavailable"
    assert estimate.total.amount is None
    assert estimate.unpriced_items
    assert not estimate.pricing_complete
    assert estimate.over_budget is None
    assert all(getattr(estimate, name).amount is None for name in (
        "transportation", "accommodation", "food", "activities", "local_transport", "contingency"
    ))


@pytest.mark.asyncio
async def test_default_stay_downgrades_when_budget_is_tight():
    request = TripRequest(origin="Mumbai, India", destination="Goa, India",
                          start_date=date.today() + timedelta(days=7),
                          end_date=date.today() + timedelta(days=8),
                          travelers=3, budget=18000, currency="INR", style="premium")
    state = {"request": request, **supervisor({"request": request}),
             "origin_location": location("Mumbai", 19.08, 72.88),
             "destination_location": location("Goa", 15.5, 73.83)}
    state.update(await currency_agent(state))
    state.update(transportation(state))
    state.update(accommodation(state))
    state.update(budget(state))
    assert "unavailable" in state["accommodation_options"][0].title
    assert state["accommodation_options"][0].cost.provenance == "unavailable"
    assert state["budget"].shortfall is None


@pytest.mark.parametrize("quotes,expected_subtotal,expected_shortfall,complete", [
    ({"transportation": 6500}, 6500, None, False),
    ({"transportation": 18000}, 18000, 3000, False),
    ({"transportation": 0, "accommodation": 0, "food": 0,
      "activities": 0, "local_transport": 0}, 0, None, True),
])
def test_partial_complete_zero_quotes_and_contingency(quotes, expected_subtotal, expected_shortfall, complete):
    request = TripRequest(
        origin="Mumbai, India", destination="Goa, India",
        start_date=date.today() + timedelta(days=7), end_date=date.today() + timedelta(days=8),
        travelers=1, budget=15000, currency="INR", expense_quotes=quotes,
    )
    state = {"request": request, "agents": [],
             "origin_location": location("Mumbai", 19.08, 72.88),
             "destination_location": location("Goa", 15.5, 73.83)}
    result = budget(state)["budget"]
    assert result.known_subtotal.amount == expected_subtotal
    assert (result.shortfall.amount if result.shortfall else None) == expected_shortfall
    assert result.pricing_complete is complete
    if complete:
        assert result.contingency.amount == round(expected_subtotal * 0.10)
        assert result.total.amount == round(expected_subtotal * 1.10)
        assert result.over_budget is False
    else:
        assert result.total.amount is None
        assert result.over_budget is None
        assert result.remaining.amount == (8500 if expected_subtotal == 6500 else 0)


def test_recalculation_replaces_quotes_without_compounding_contingency():
    start = date.today() + timedelta(days=7)
    request = TripRequest(origin="Mumbai", destination="Goa", start_date=start,
        end_date=start + timedelta(days=1), travelers=2, budget=15000, currency="INR",
        expense_quotes={"transportation": 6500, "accommodation": 0, "food": 0,
                        "activities": 0, "local_transport": 0})
    state = {"request": request, "agents": []}
    first = budget(state)["budget"]
    second = budget(state)["budget"]
    assert first.total.amount == second.total.amount == 7150
    assert first.known_subtotal.amount == second.known_subtotal.amount == 6500
    cleared = budget({**state, "request": request.model_copy(update={"expense_quotes": {}})})["budget"]
    assert cleared.known_subtotal.amount == 0
    assert cleared.pricing_complete is False
    assert cleared.contingency.amount is None


def test_inapplicable_expense_does_not_block_completeness_and_is_distinct_from_zero_quote():
    start = date.today() + timedelta(days=7)
    request = TripRequest(origin="Mumbai", destination="Goa", start_date=start,
        end_date=start + timedelta(days=1), travelers=1, budget=1000, currency="INR",
        expense_quotes={"transportation": 0, "food": 200, "activities": 0, "local_transport": 0},
        inapplicable_expenses=["accommodation"])
    result = budget({"request": request, "agents": []})["budget"]
    assert result.pricing_complete is True
    assert result.accommodation.amount == 0
    assert result.accommodation.provenance == "inapplicable"
    assert result.transportation.amount == 0
    assert result.transportation.provenance == "estimated"
    assert result.total.amount == 220


def test_trip_context_responds_to_dates_distance_people_mode_preferences_and_activities():
    base_date = date.today() + timedelta(days=15)
    base = TripRequest(origin="Mumbai", destination="Goa", start_date=base_date,
                       end_date=base_date, travelers=1, budget=1000, currency="INR")
    mumbai, goa = location("Mumbai", 19.08, 72.88), location("Goa", 15.5, 73.83)
    one_day = trip_context(base, mumbai, goa)
    longer = TripRequest(origin="Mumbai", destination="Goa", start_date=base_date,
                         end_date=base_date + timedelta(days=3), travelers=4,
                         budget=1000, currency="INR", transportation="train", accommodation="hostel")
    four_days = trip_context(longer, mumbai, goa)
    assert one_day.days == 1 and one_day.nights == 0
    assert four_days.days == 4 and four_days.nights == 3
    assert four_days.travelers == 4 and four_days.rooms == 2
    assert four_days.transportation_mode == "train"
    assert four_days.accommodation_preference == "hostel"
    assert four_days.distance_km and one_day.distance_km == four_days.distance_km
    assert four_days != one_day


def test_trip_request_rejects_past_and_invalid_date_ranges_but_allows_same_day():
    tomorrow = date.today() + timedelta(days=1)
    same_day = TripRequest(origin="City A", destination="City B", start_date=tomorrow,
                           end_date=tomorrow, budget=100, currency="USD")
    assert same_day.end_date == same_day.start_date
    with pytest.raises(Exception, match="past"):
        TripRequest(origin="City A", destination="City B", start_date=date.today() - timedelta(days=1),
                    end_date=tomorrow, budget=100, currency="USD")
    with pytest.raises(Exception, match="on or after"):
        TripRequest(origin="City A", destination="City B", start_date=tomorrow + timedelta(days=2),
                    end_date=tomorrow, budget=100, currency="USD")
    with pytest.raises(Exception, match="different places"):
        TripRequest(origin="  Mumbai ", destination="mUmBaI", start_date=tomorrow,
                    end_date=tomorrow, budget=100, currency="INR")


@pytest.mark.asyncio
async def test_typed_places_reject_distant_and_duplicate_entities(monkeypatch):
    def row(entity, point, name):
        return {"item": {"value": f"https://www.wikidata.org/entity/{entity}"},
                "coord": {"value": point}, "itemLabel": {"value": name},
                "typeLabel": {"value": "beach"}}

    async def places(url, params=None):
        assert 'wdt:P297 "IN"' in params["query"]
        return {"results": {"bindings": [
            row("Q123", "Point(73.84 15.51)", "Nearby beach"),
            row("Q123", "Point(73.84 15.51)", "Nearby beach"),
            row("Q456", "Point(72.71 24.59)", "Mount Abu"),
        ]}}

    monkeypatch.setattr(providers, "_get_json", places)
    result = await research_destination("Goa, India", location("Goa", 15.5, 73.83))
    assert [place.name for place in result.attractions] == ["Nearby beach"]
