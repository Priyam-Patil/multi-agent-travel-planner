from datetime import date

import pytest
from pydantic import ValidationError

from app import gemini
from app.agents.workflow import workflow
from app.schemas import TripRequest


def request(**updates):
    values = {
        "origin": "Boston",
        "destination": "Lisbon",
        "start_date": date(2027, 8, 1),
        "end_date": date(2027, 8, 3),
        "budget": 2000,
        "currency": "USD",
        "travelers": 2,
    }
    values.update(updates)
    return TripRequest(**values)


@pytest.mark.asyncio
async def test_graph_builds_typed_plan_in_order():
    result = await workflow.ainvoke({"request": request()})
    assert [a.name for a in result["agents"]] == [
        "Supervisor",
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
    assert result["itinerary"][0].date == date(2027, 8, 1)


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
    assert b.total.amount == pytest.approx(
        sum(
            [
                b.transportation.amount,
                b.accommodation.amount,
                b.food.amount,
                b.activities.amount,
                b.local_transport.amount,
                b.contingency.amount,
            ]
        )
    )
    assert b.over_budget and any(w.code == "OVER_BUDGET" for w in result["warnings"])


@pytest.mark.asyncio
async def test_travellers_and_style_change_estimate():
    small = await workflow.ainvoke({"request": request(travelers=1, style="economical")})
    large = await workflow.ainvoke({"request": request(travelers=5, style="premium")})
    assert large["budget"].total.amount > small["budget"].total.amount


def test_invalid_dates_and_budget_rejected():
    with pytest.raises(ValidationError):
        request(end_date=date(2027, 7, 30))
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
        await gemini.generate_itinerary(request(), [])
    assert models.calls == 2
