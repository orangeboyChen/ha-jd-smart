"""Fixtures for JD Smart tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in tests."""
    yield


@pytest.fixture(autouse=True)
def mock_app_store_version():
    """Do not access Tencent MyApp from unrelated integration tests."""
    with patch(
        "custom_components.jd_smart.app_version.async_fetch_app_version",
        new=AsyncMock(return_value=None),
    ):
        yield
