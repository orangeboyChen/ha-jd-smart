"""Tests for automatic JD Smart app version discovery."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from aiohttp import ClientError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jd_smart import _async_refresh_app_version
from custom_components.jd_smart.app_version import (
    APP_DETAIL_URL,
    async_fetch_app_version,
    async_resolve_app_version,
    cached_app_version,
    parse_app_version,
)
from custom_components.jd_smart.const import (
    CONF_COOKIE,
    CONF_LAST_APP_VERSION,
    CONF_TGT,
    DOMAIN,
)


def _page(apps: list[dict]) -> str:
    payload = {
        "props": {
            "pageProps": {
                "dynamicCardResponse": {
                    "data": {"components": [{"data": {"itemData": apps}}]}
                }
            }
        }
    }
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'


def test_parse_app_version_uses_matching_package() -> None:
    """Related app versions must not be mistaken for JD Smart's version."""
    html = _page(
        [
            {"pkg_name": "other.app", "version_name": "99.0"},
            {"pkg_name": "com.jd.iots", "version_name": "2.6.0"},
        ]
    )
    assert parse_app_version(html) == "2.6.0"


async def test_fetch_app_version_handles_network_failure() -> None:
    """The HTTP layer reports failure without interrupting setup."""
    session = MagicMock()
    session.get.return_value.__aenter__.side_effect = ClientError("offline")
    assert await async_fetch_app_version(session) is None
    assert session.get.call_args.args == (APP_DETAIL_URL,)


@pytest.mark.parametrize("version", [None, "", "javascript:alert(1)"])
def test_parse_app_version_rejects_missing_or_invalid_version(version) -> None:
    """Broken page data should trigger the fallback path."""
    with pytest.raises(ValueError):
        parse_app_version(_page([{"pkg_name": "com.jd.iots", "version_name": version}]))


async def test_resolve_version_caches_success_and_uses_previous_or_fallback() -> None:
    """Only a successful fetch replaces the persisted version."""
    data = {}
    with patch(
        "custom_components.jd_smart.app_version.async_fetch_app_version",
        new=AsyncMock(side_effect=["2.6.0", None, None]),
    ):
        assert await async_resolve_app_version(Mock(), data) == "2.6.0"
        assert data[CONF_LAST_APP_VERSION] == "2.6.0"
        assert await async_resolve_app_version(Mock(), data) == "2.6.0"
        assert await async_resolve_app_version(Mock(), {}) == "2.5.1"


def test_invalid_cache_and_legacy_manual_version_use_fallback() -> None:
    """Only a valid successfully fetched version is used for API requests."""
    assert cached_app_version({CONF_LAST_APP_VERSION: "invalid"}) == "2.5.1"
    assert cached_app_version({"app_version": "2.4.0"}) == "2.5.1"


async def test_daily_refresh_updates_client_and_persisted_cache(hass) -> None:
    """An active client adopts a newly published version without a restart."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_LAST_APP_VERSION: "2.5.1"})
    entry.add_to_hass(hass)
    client = Mock()
    client.profile.app_version = "2.5.1"
    with patch(
        "custom_components.jd_smart.app_version.async_fetch_app_version",
        new=AsyncMock(side_effect=["2.6.0", None]),
    ):
        await _async_refresh_app_version(hass, entry, client, Mock())
        assert client.profile.app_version == "2.6.0"
        assert entry.data[CONF_LAST_APP_VERSION] == "2.6.0"
        await _async_refresh_app_version(hass, entry, client, Mock())
        assert client.profile.app_version == "2.6.0"


async def test_daily_refresh_preserves_credentials_changed_during_fetch(hass) -> None:
    """The version fetch must not overwrite a concurrent token refresh."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_COOKIE: "old", CONF_TGT: "old", CONF_LAST_APP_VERSION: "2.5.1"},
    )
    entry.add_to_hass(hass)
    client = Mock()

    async def fetch(_session):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_COOKIE: "new", CONF_TGT: "new"}
        )
        return "2.6.0"

    with patch(
        "custom_components.jd_smart.app_version.async_fetch_app_version",
        side_effect=fetch,
    ):
        await _async_refresh_app_version(hass, entry, client, Mock())

    assert entry.data[CONF_COOKIE] == "new"
    assert entry.data[CONF_TGT] == "new"
    assert entry.data[CONF_LAST_APP_VERSION] == "2.6.0"
