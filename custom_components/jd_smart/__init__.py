"""The JD Smart integration."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components import persistent_notification
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import JdSmartClient, JdSmartCredentials, JdSmartDeviceProfile
from .app_version import async_resolve_app_version
from .const import (
    CONF_LAST_APP_VERSION,
    CONF_CATEGORY_ID,
    CONF_CATEGORY_NAME,
    CONF_CHANNEL,
    CONF_COOKIE,
    CONF_DEVICE_ID,
    CONF_DEVICE_MODEL,
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    CONF_DEVICES,
    CONF_CONFIG_TYPE,
    CONF_FEED_ID,
    CONF_PIN,
    CONF_PLATFORM,
    CONF_PLATFORM_VERSION,
    CONF_SGM_CONTEXT,
    CONF_TGT,
    CONF_USER_AGENT,
    DEFAULT_CHANNEL,
    DEFAULT_DEVICE_ID,
    DEFAULT_DEVICE_MODEL,
    DEFAULT_PLATFORM,
    DEFAULT_PLATFORM_VERSION,
    DEFAULT_USER_AGENT,
    DEVICE_TYPE_AIR_CONDITIONER,
    DOMAIN,
    PULL_REQUEST_URL,
    REQUIRED_STREAMS_BY_DEVICE_TYPE,
    has_required_streams,
)
from .coordinator import (
    JdSmartAuthRetryManager,
    JdSmartConfigEntry,
    JdSmartCoordinator,
    JdSmartRuntimeData,
)

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: JdSmartConfigEntry) -> bool:
    """Set up JD Smart from a config entry."""
    version_data = {CONF_LAST_APP_VERSION: entry.data.get(CONF_LAST_APP_VERSION)}
    app_version = await async_resolve_app_version(
        async_get_clientsession(hass), version_data
    )
    if version_data.get(CONF_LAST_APP_VERSION) != entry.data.get(CONF_LAST_APP_VERSION):
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_LAST_APP_VERSION: version_data[CONF_LAST_APP_VERSION],
            },
        )
    client = JdSmartClient(
        async_get_clientsession(hass),
        JdSmartCredentials(
            cookie=entry.data[CONF_COOKIE],
            tgt=entry.data[CONF_TGT],
            pin=entry.data.get(CONF_PIN),
            sgm_context=entry.data.get(CONF_SGM_CONTEXT),
        ),
        JdSmartDeviceProfile(
            device_id=entry.data.get(CONF_DEVICE_ID, DEFAULT_DEVICE_ID),
            app_version=app_version,
            platform=entry.data.get(CONF_PLATFORM, DEFAULT_PLATFORM),
            device_model=entry.data.get(CONF_DEVICE_MODEL, DEFAULT_DEVICE_MODEL),
            platform_version=entry.data.get(
                CONF_PLATFORM_VERSION, DEFAULT_PLATFORM_VERSION
            ),
            channel=entry.data.get(CONF_CHANNEL, DEFAULT_CHANNEL),
            user_agent=entry.data.get(CONF_USER_AGENT, DEFAULT_USER_AGENT),
        ),
    )
    auth_retry_manager = JdSmartAuthRetryManager(hass, entry, client)
    coordinators: dict[str, JdSmartCoordinator] = {}
    try:
        for device in _entry_devices(entry.data):
            feed_id = device[CONF_FEED_ID]
            coordinator = JdSmartCoordinator(
                hass,
                entry,
                client,
                feed_id,
                device.get(CONF_DEVICE_NAME),
                device.get(CONF_DEVICE_TYPE, DEVICE_TYPE_AIR_CONDITIONER),
                auth_retry_manager,
            )
            coordinators[feed_id] = coordinator
            try:
                await coordinator.async_config_entry_first_refresh()
            except ConfigEntryNotReady:
                if not coordinator.auth_retry_pending:
                    raise
            else:
                if _is_unsupported_stream_layout(device, coordinator):
                    _notify_unsupported_stream_layout(hass, device, coordinator)
                elif (
                    device.get(CONF_DEVICE_TYPE, DEVICE_TYPE_AIR_CONDITIONER)
                    == DEVICE_TYPE_AIR_CONDITIONER
                ):
                    persistent_notification.async_dismiss(
                        hass,
                        _unsupported_stream_layout_notification_id(coordinator.feed_id),
                    )
    except Exception:
        auth_retry_manager.async_shutdown()
        raise

    entry.runtime_data = JdSmartRuntimeData(
        client=client,
        coordinators=coordinators,
        auth_retry_manager=auth_retry_manager,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def async_refresh_version(now: datetime) -> None:
        await _async_refresh_app_version(hass, entry, client, now)

    entry.runtime_data.version_refresh_cancel = async_track_time_interval(
        hass,
        async_refresh_version,
        timedelta(days=1),
        cancel_on_shutdown=True,
    )
    return True


async def _async_refresh_app_version(
    hass: HomeAssistant,
    entry: JdSmartConfigEntry,
    client: JdSmartClient,
    _now: datetime,
) -> None:
    """Keep the active client and persisted cache in sync with MyApp."""
    data = {CONF_LAST_APP_VERSION: entry.data.get(CONF_LAST_APP_VERSION)}
    client.profile.app_version = await async_resolve_app_version(
        async_get_clientsession(hass), data
    )
    if data.get(CONF_LAST_APP_VERSION) != entry.data.get(CONF_LAST_APP_VERSION):
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_LAST_APP_VERSION: data[CONF_LAST_APP_VERSION],
            },
        )


async def async_unload_entry(hass: HomeAssistant, entry: JdSmartConfigEntry) -> bool:
    """Unload a config entry."""
    if runtime_data := getattr(entry, "runtime_data", None):
        if runtime_data.version_refresh_cancel:
            runtime_data.version_refresh_cancel()
        runtime_data.auth_retry_manager.async_shutdown()
        for coordinator in runtime_data.coordinators.values():
            await coordinator.async_shutdown()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_reload_entry(hass: HomeAssistant, entry: JdSmartConfigEntry) -> bool:
    """Reload a config entry."""
    if not await async_unload_entry(hass, entry):
        return False
    return await async_setup_entry(hass, entry)


def _entry_devices(data: dict) -> list[dict[str, str]]:
    """Return configured devices, supporting old single-device entries."""
    if devices := data.get(CONF_DEVICES):
        return devices
    return [
        {
            CONF_FEED_ID: data[CONF_FEED_ID],
            CONF_DEVICE_NAME: data.get(CONF_DEVICE_NAME, ""),
            CONF_DEVICE_TYPE: DEVICE_TYPE_AIR_CONDITIONER,
        }
    ]


def _is_unsupported_stream_layout(
    device: dict[str, str], coordinator: JdSmartCoordinator
) -> bool:
    """Return whether a recognized device has no usable entity handler."""
    device_type = device.get(CONF_DEVICE_TYPE, DEVICE_TYPE_AIR_CONDITIONER)
    required = REQUIRED_STREAMS_BY_DEVICE_TYPE.get(device_type)
    if required is None or coordinator.data is None:
        return False
    return not has_required_streams(coordinator.data.streams, required)


def _notify_unsupported_stream_layout(
    hass: HomeAssistant,
    device: dict[str, str],
    coordinator: JdSmartCoordinator,
) -> None:
    """Tell the user how to request support for an unknown stream layout."""
    streams = ", ".join(sorted(coordinator.data.streams)) if coordinator.data else "none"
    persistent_notification.async_create(
        hass,
        "JD Smart added a device with an unsupported stream layout:\n"
        f"- {device.get(CONF_DEVICE_NAME, coordinator.feed_id)}: "
        f"{device.get(CONF_CATEGORY_NAME, 'Unknown category')} "
        f"(category_id={device.get(CONF_CATEGORY_ID, 'unknown')}, "
        f"config_type={device.get(CONF_CONFIG_TYPE, 'unknown')})\n"
        f"- Available streams: {streams}\n\n"
        "Please include this information in a "
        f"[pull request]({PULL_REQUEST_URL}).",
        title="JD Smart stream layout unsupported",
        notification_id=_unsupported_stream_layout_notification_id(coordinator.feed_id),
    )


def _unsupported_stream_layout_notification_id(feed_id: str) -> str:
    """Return the notification ID for an unsupported stream layout."""
    return f"{DOMAIN}_{feed_id}_unsupported_stream_layout"
