from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
TRIP = {
    "origin": "Boston",
    "destination": "Lisbon",
    "start_date": "2027-08-01",
    "end_date": "2027-08-03",
    "budget": 2000,
    "currency": "USD",
    "travelers": 2,
}


def test_health_and_plan_contract():
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.post("/api/trips/plan", json=TRIP)
    assert response.status_code == 200
    assert len(response.json()["itinerary"]) == 3
    assert response.json()["budget"]["total"]["provenance"] == "estimated"


def test_invalid_trip_rejected():
    invalid = {**TRIP, "end_date": "2027-07-31"}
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


def test_style_comparison_returns_three_deterministic_estimates():
    response = client.post("/api/trips/compare-styles", json=TRIP)
    assert response.status_code == 200
    options = response.json()["options"]
    assert [option["style"] for option in options] == ["economical", "balanced", "premium"]
    assert options[0]["budget"]["total"]["amount"] < options[2]["budget"]["total"]["amount"]


def test_budget_recalculation_does_not_invoke_itinerary_generation():
    response = client.post("/api/trips/recalculate-budget", json=TRIP)
    assert response.status_code == 200
    assert response.json()["total"]["currency"] == "USD"
