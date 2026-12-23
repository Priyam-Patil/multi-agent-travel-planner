import pytest

from app.settings import settings


@pytest.fixture(autouse=True)
def force_demo_for_tests(monkeypatch):
    """Never make provider requests using a developer's local credentials in tests."""
    monkeypatch.setattr(settings, "demo_mode", True)
