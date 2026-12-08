"""Tests for JD Smart authentication configuration flows."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jd_smart.api import JdSmartSnapshot
from custom_components.jd_smart.config_flow import JdSmartAcConfigFlow
from custom_components.jd_smart.const import (
    CONF_COOKIE,
    CONF_FEED_ID,
    CONF_TGT,
    DOMAIN,
    auth_refresh_notification_ids,
)


async def test_manual_auth_update_clears_retry_notification(hass) -> None:
    """A successful manual auth update clears the background retry notice."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry-id",
        data={
            CONF_COOKIE: "old-cookie",
            CONF_TGT: "old-tgt",
            CONF_FEED_ID: "feed-id",
        },
    )
    entry.add_to_hass(hass)
    flow = JdSmartAcConfigFlow()
    flow.hass = hass

    with (
        patch.object(flow, "_async_current_entries", return_value=[entry]),
        patch.object(
            hass.config_entries,
            "async_reload",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "custom_components.jd_smart.config_flow.persistent_notification.async_dismiss"
        ) as dismiss_notification,
    ):
        await flow._async_update_auth_entries(
            {CONF_COOKIE: "new-cookie", CONF_TGT: "new-tgt"}
        )

    assert dismiss_notification.call_args_list == [
        ((hass, notification_id), {})
        for notification_id in auth_refresh_notification_ids("entry-id", ("feed-id",))
    ]


async def test_reauth_validates_fresh_session_without_refreshing_it(hass) -> None:
    """Fresh captured credentials can complete reauth without WJLogin refresh."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry-id",
        data={CONF_COOKIE: "old-cookie", CONF_TGT: "old-tgt", CONF_FEED_ID: "feed-id"},
    )
    entry.add_to_hass(hass)
    flow = JdSmartAcConfigFlow()
    flow.hass = hass

    with (
        patch.object(flow, "_get_reauth_entry", return_value=entry),
        patch(
            "custom_components.jd_smart.config_flow._client_from_data"
        ) as create_client,
        patch.object(
            flow, "async_update_reload_and_abort", return_value={"type": "abort"}
        ) as finish,
    ):
        create_client.return_value.async_get_snapshot = AsyncMock(
            return_value=JdSmartSnapshot("digest", "0", True, {"power": "1"})
        )
        result = await flow.async_step_reauth_confirm(
            {CONF_COOKIE: "new-cookie", CONF_TGT: "new-tgt"}
        )

    assert result == {"type": "abort"}
    create_client.return_value.async_get_snapshot.assert_awaited_once_with("feed-id")
    create_client.return_value.async_refresh_token.assert_not_called()
    assert finish.call_args.kwargs["data"][CONF_TGT] == "new-tgt"
