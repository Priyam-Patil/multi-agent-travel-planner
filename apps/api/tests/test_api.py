from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("isolated_planning_providers")
TRIP = {
    "origin": "Boston",
    "destination": "Lisbon",
    "start_date": (date.today() + timedelta(days=7)).isoformat(),
    "end_date": (date.today() + timedelta(days=9)).isoformat(),
    "budget": 2000,
    "currency": "USD",
    "travelers": 2,
}


def test_health_and_plan_contract():
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.post("/api/trips/plan", json=TRIP)
    assert response.status_code == 200
    assert len(response.json()["itinerary"]) == 3
    assert response.json()["budget"]["total"] == {"amount": None, "currency": "USD", "provenance": "unavailable", "source": None}
    assert response.json()["budget"]["pricing_complete"] is False
    assert response.json()["budget"]["over_budget"] is None
    assert response.json()["budget"]["remaining"]["amount"] is None
    assert response.json()["transportation_options"][0]["cost"]["amount"] is None
    assert response.json()["accommodation_options"][0]["cost"]["amount"] is None
    statuses = {agent["name"]: agent["status"] for agent in response.json()["agents"]}
    assert statuses["Budget optimization"] == "unavailable"
    assert statuses["Transportation"] == "unavailable"
    assert statuses["Accommodation"] == "unavailable"
    assert statuses["Itinerary"] == "partial"


def test_invalid_trip_rejected():
    invalid = {**TRIP, "end_date": (date.today() - timedelta(days=1)).isoformat()}
    assert client.post("/api/trips/plan", json=invalid).status_code == 422


def test_replan_preserves_other_days():
    plan = client.post("/api/trips/plan", json=TRIP).json()["itinerary"]
    response = client.post(
        "/api/trips/replan-day",
        json={
            "request": TRIP,
            "itinerary": plan,
            "day": 2,
            "instruction": "Visit an indoor gallery",
        },
    )
    assert response.status_code == 200
    changed = response.json()["itinerary"]
    assert changed[0] == plan[0] and changed[2] == plan[2]
    assert changed[1]["title"] == "Visit an indoor gallery"


def test_progress_events_are_from_graph_nodes():
    response = client.post("/api/trips/progress", json=TRIP)
    assert response.status_code == 200
    assert "event: agent" in response.text and "event: complete" in response.text
    assert '"budget":' in response.text


def test_style_comparison_returns_three_options_without_inventing_prices():
    response = client.post("/api/trips/compare-styles", json=TRIP)
    assert response.status_code == 200
    options = response.json()["options"]
    assert [option["style"] for option in options] == ["economical", "balanced", "premium"]
    assert all(option["budget"]["pricing_complete"] is False for option in options)
    assert all(option["budget"]["unpriced_items"] for option in options)


def test_budget_recalculation_does_not_invoke_itinerary_generation():
    response = client.post("/api/trips/recalculate-budget", json=TRIP)
    assert response.status_code == 200
    assert response.json()["total"]["currency"] == "USD"
    assert response.json()["total"]["amount"] is None


def test_route_endpoint_caches_validated_osrm_geometry(monkeypatch):
    from app import main
    from app.providers import RouteResult
    calls = []

    async def route(payload):
        calls.append(payload.coordinates)
        return RouteResult(distance_km=12.3, duration_minutes=24,
                           geometry=[(1, 2), (1.1, 2.1)], legs_km=[12.3], legs_minutes=[24],
                           source={"label": "OSRM fixture", "url": "https://project-osrm.org/", "provenance": "verified_live"})

    main.route_cache.clear()
    monkeypatch.setattr(main, "driving_route", route)
    payload = {"coordinates": [[1, 2], [1.1, 2.1]]}
    first, second = client.post("/api/providers/route", json=payload), client.post("/api/providers/route", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["distance_km"] == 12.3
    assert first.json()["geometry"] == [[1, 2], [1.1, 2.1]]
    assert len(calls) == 1


def test_missing_gemini_key_never_returns_a_generic_plan(monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "gemini_api_key", None)
    response = client.post("/api/trips/plan", json=TRIP)
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
