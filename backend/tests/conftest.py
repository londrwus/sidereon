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


def pytest_configure(config):
    config.addinivalue_line("markers", "plugins: keep plan.GAIN_SOURCES (the default gain plug-ins) in this test")
