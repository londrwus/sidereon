from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_default_gain_plugins(request):
    """Plans in tests see only the gain sources a test injects; tests marked `plugins` keep the live GAIN_SOURCES.
    (Plain save/restore, not monkeypatch: an autouse monkeypatch would reorder other fixtures' teardown.)"""
    from app.services import plan

    saved = plan.GAIN_SOURCES
    if request.node.get_closest_marker("plugins") is None:
        plan.GAIN_SOURCES = ()
    yield
    plan.GAIN_SOURCES = saved


@pytest.fixture(autouse=True)
def _keyless_coingecko():
    """Tests never spend the CoinGecko key from .env: the process-wide client is keyless (no on-chain calls)."""
    from app.providers.prices.coingecko import CoinGeckoApi, set_coingecko

    set_coingecko(CoinGeckoApi(None))
    yield
    set_coingecko(None)


def pytest_configure(config):
    config.addinivalue_line("markers", "plugins: keep plan.GAIN_SOURCES (the default gain plug-ins) in this test")
