"""Discover the current JD Smart Android app version from Tencent MyApp."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import CONF_LAST_APP_VERSION, DEFAULT_APP_VERSION, LOGGER

APP_DETAIL_URL = "https://sj.qq.com/appdetail/com.jd.iots"
APP_PACKAGE = "com.jd.iots"
_VERSION_PATTERN = re.compile(r"\d+(?:\.\d+)+\Z")


class _NextDataParser(HTMLParser):
    """Read the JSON payload embedded in the app detail page."""

    def __init__(self) -> None:
        super().__init__()
        self._inside = False
        self.data = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "__NEXT_DATA__":
            self._inside = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside = False

    def handle_data(self, data: str) -> None:
        if self._inside:
            self.data += data


def parse_app_version(html: str) -> str:
    """Extract the version of the requested package, ignoring related apps."""
    parser = _NextDataParser()
    parser.feed(html)
    payload = json.loads(parser.data)
    components = payload["props"]["pageProps"]["dynamicCardResponse"]["data"]["components"]
    for component in components:
        for app in component.get("data", {}).get("itemData", []):
            if app.get("pkg_name") != APP_PACKAGE:
                continue
            version = app.get("version_name")
            if isinstance(version, str) and _VERSION_PATTERN.fullmatch(version):
                return version
    raise ValueError("JD Smart version missing from MyApp page")


async def async_fetch_app_version(session: ClientSession) -> str | None:
    """Return the published version, or None when the page is unavailable."""
    try:
        async with session.get(APP_DETAIL_URL, timeout=ClientTimeout(total=10)) as response:
            response.raise_for_status()
            return parse_app_version(await response.text())
    except (ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
        LOGGER.warning("Could not fetch JD Smart app version from MyApp: %s", err)
        return None


async def async_resolve_app_version(session: ClientSession, data: dict) -> str:
    """Prefer the latest version, then the last successful one, then fallback."""
    if version := await async_fetch_app_version(session):
        data[CONF_LAST_APP_VERSION] = version
        return version
    return cached_app_version(data)


def cached_app_version(data: dict) -> str:
    """Return a valid previously fetched version or the fixed fallback."""
    cached = data.get(CONF_LAST_APP_VERSION)
    if isinstance(cached, str) and _VERSION_PATTERN.fullmatch(cached):
        return cached
    return DEFAULT_APP_VERSION
