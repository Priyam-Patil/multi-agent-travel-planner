import pytest
from pydantic import ValidationError

from app.schemas import CostEstimate, SourceReference


def test_unknown_and_genuine_zero_are_distinct():
    unknown = CostEstimate(currency="INR", provenance="unavailable")
    free = CostEstimate(amount=0, currency="INR", provenance="verified_live",
                        source=SourceReference(label="Official free admission", provenance="verified_live"))
    assert unknown.amount is None
    assert free.amount == 0
    assert free.model_dump()["source"]["label"] == "Official free admission"


@pytest.mark.parametrize("payload", [
    {"amount": 0, "currency": "INR", "provenance": "unavailable"},
    {"amount": None, "currency": "INR", "provenance": "verified_live"},
    {"amount": 100, "currency": "INR", "provenance": "estimated"},
])
def test_invalid_price_provenance_rejected(payload):
    with pytest.raises(ValidationError):
        CostEstimate(**payload)
