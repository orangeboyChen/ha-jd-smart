"""Tests for JD Smart API client connectivity failures."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any
from unittest.mock import Mock

import pytest
from aiohttp import ClientConnectorError
from aiohttp.client_reqrep import ConnectionKey
from multidict import CIMultiDict

from custom_components.jd_smart.api import (
    CONTROL_PATH,
    REQUEST_TIMEOUT,
    JdSmartCannotConnectError,
    JdSmartClient,
    JdSmartCredentials,
    JdSmartDecryptError,
    JdSmartDeviceProfile,
    JdSmartError,
    JdSmartLoginExpiredError,
    JdSmartTokenRefreshError,
)


class _RequestContext:
    """Async context manager standing in for `session.post()`."""

    def __init__(
        self, response: _Response | None = None, error: Exception | None = None
    ) -> None:
        """Store the response or the error to raise."""
        self._response = response
        self._error = error

    async def __aenter__(self) -> Any:
        """Raise or return the canned response."""
        if self._error is not None:
            raise self._error
        return self._response

    async def __aexit__(self, *_args: object) -> bool:
        """Exit without suppressing exceptions."""
        return False


class _Response:
    """Minimal `aiohttp.ClientResponse` stand-in."""

    def __init__(self, status: HTTPStatus, text: str) -> None:
        """Store the canned status and body."""
        self.status = status
        self._text = text
        self.request_info = Mock()
        self.history: tuple[Any, ...] = ()
        self.headers = CIMultiDict()

    async def text(self) -> str:
        """Return the canned body."""
        return self._text


class _Session:
    """Record requests and replay a canned response or error."""

    def __init__(
        self, response: _Response | None = None, error: Exception | None = None
    ) -> None:
        """Store the response or the error to replay."""
        self._context = _RequestContext(response, error)
        self.calls: list[dict[str, Any]] = []

    def post(self, _url: str, **kwargs: Any) -> _RequestContext:
        """Record one request and return the canned context manager."""
        self.calls.append(kwargs)
        return self._context


def _connector_error(message: str) -> ClientConnectorError:
    """Return the error aiohttp raises when a host cannot be resolved."""
    return ClientConnectorError(
        ConnectionKey("api.smart.jd.com", 443, True, True, None, None, None),
        OSError(None, message),
    )


def _client(session: _Session) -> JdSmartClient:
    """Return a client wired to the given session."""
    return JdSmartClient(
        session,  # type: ignore[arg-type]
        JdSmartCredentials(cookie="cookie", tgt="tgt"),
        JdSmartDeviceProfile(device_id="device-id"),
    )


async def test_snapshot_reports_dns_failure_reason() -> None:
    """A DNS failure is surfaced with the underlying resolver message."""
    session = _Session(error=_connector_error("dns cannot resolve"))

    with pytest.raises(JdSmartCannotConnectError, match="dns cannot resolve"):
        await _client(session).async_get_snapshot("feed-id")


async def test_snapshot_reports_http_status() -> None:
    """An HTTP failure is surfaced with its status code."""
    session = _Session(response=_Response(HTTPStatus.BAD_GATEWAY, "bad gateway"))

    with pytest.raises(JdSmartCannotConnectError, match="502"):
        await _client(session).async_get_snapshot("feed-id")


async def test_snapshot_classifies_expired_login() -> None:
    """The cloud's -4 error triggers the authentication recovery path."""
    session = _Session(
        response=_Response(
            HTTPStatus.OK,
            '{"status":-4,"error":{"errorCode":-4,'
            '"errorInfo":"登录已过期，请重新登录"}}',
        )
    )

    with pytest.raises(JdSmartLoginExpiredError, match="登录已过期"):
        await _client(session).async_get_snapshot("feed-id")


async def test_snapshot_request_has_an_explicit_timeout() -> None:
    """Requests never inherit the five minute aiohttp default timeout."""
    session = _Session(error=_connector_error("dns cannot resolve"))

    with pytest.raises(JdSmartCannotConnectError):
        await _client(session).async_get_snapshot("feed-id")

    assert session.calls[0]["timeout"] is REQUEST_TIMEOUT


async def test_wangyin_handshake_reports_failure_reason() -> None:
    """A failed Wangyin handshake is surfaced with the underlying reason."""
    session = _Session(error=_connector_error("dns cannot resolve"))

    with pytest.raises(
        JdSmartCannotConnectError, match="Wangyin handshake.*dns cannot resolve"
    ):
        await _client(session).async_get_devices()

    assert session.calls[0]["timeout"] is REQUEST_TIMEOUT


async def test_token_refresh_reports_failure_reason() -> None:
    """A failed token refresh is surfaced with the underlying reason."""
    session = _Session(error=_connector_error("dns cannot resolve"))

    with pytest.raises(JdSmartTokenRefreshError, match="dns cannot resolve"):
        await _client(session).async_refresh_token()

    assert session.calls[0]["timeout"] is REQUEST_TIMEOUT


class _SequencedSession:
    """Record POSTs and return responses in order."""

    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> _RequestContext:
        self.calls.append((url, kwargs))
        return _RequestContext(_Response(HTTPStatus.OK, self.responses.pop(0)))


def _encrypted_client(session: _SequencedSession) -> JdSmartClient:
    """Build a client with a local Wangyin session for request tests."""
    client = JdSmartClient(
        session,  # type: ignore[arg-type]
        JdSmartCredentials(cookie="cookie", tgt="tgt"),
        JdSmartDeviceProfile(device_id="device-id"),
    )

    async def fake_handshake():
        from custom_components.jd_smart.api import _WangyinSession

        return _WangyinSession(bytes(0x50), bytes(32))

    client._async_start_wangyin_handshake = fake_handshake  # type: ignore[method-assign]
    return client


@pytest.mark.parametrize(
    "decrypt_reply",
    ['{"code":604,"msg":"decrypt failed"}', '{"status":100}'],
)
async def test_wangyin_falls_back_to_original_request(decrypt_reply: str) -> None:
    """Match the app's plain retry after the encrypted gateway rejects a packet."""
    session = _SequencedSession([decrypt_reply, '{"status":0,"result":"{}"}'])
    client = _encrypted_client(session)
    raw_body = '{"json":{}}'

    payload = await client._request_wangyin_json("/c/service/x", raw_body)
    assert payload["status"] == 0

    assert len(session.calls) == 2
    encrypted_url, encrypted_request = session.calls[0]
    plain_url, plain_request = session.calls[1]
    assert encrypted_url.startswith("https://api.smart.jd.com/c/service/x?ep=")
    assert encrypted_request["headers"]["ef"] == "1"
    assert plain_url.startswith("https://api.smart.jd.com/c/service/x?plat=")
    assert "ep=" not in plain_url
    assert plain_request["data"] == raw_body
    assert "ef" not in plain_request["headers"]
    assert plain_request["headers"]["tgt"] == "tgt"
    assert client._wangyin_session is None


async def test_plain_fallback_stops_after_second_decrypt_failure() -> None:
    """A failed plain retry reports the error without sending further requests."""
    session = _SequencedSession(['{"code":604}', '{"code":604}'])
    client = _encrypted_client(session)

    with pytest.raises(JdSmartDecryptError):
        await client._request_wangyin_json("/c/service/x", '{"json":{}}')

    assert len(session.calls) == 2


async def test_control_uses_plain_request_without_handshake() -> None:
    """App H5 controls use the plain JSON HTTP client from the outset."""
    session = _SequencedSession(
        ['{"status":0,"result":"{\\"control_ret\\":\\"done\\"}"}']
    )
    client = JdSmartClient(
        session,  # type: ignore[arg-type]
        JdSmartCredentials(cookie="cookie", tgt="tgt"),
        JdSmartDeviceProfile(device_id="device-id"),
    )

    async def unexpected_handshake():
        raise AssertionError("Control must not start a Wangyin handshake")

    client._async_start_wangyin_handshake = unexpected_handshake  # type: ignore[method-assign]

    assert (
        await client.async_control_streams("275171688015943473", {"power": 1})
        is None
    )

    assert len(session.calls) == 1
    url, request = session.calls[0]
    assert url.startswith(f"https://api.smart.jd.com{CONTROL_PATH}?plat=")
    assert "ep=" not in url
    assert request["data"] == client._control_body(
        "275171688015943473", {"power": 1}
    )
    assert "ef" not in request["headers"]
    assert request["headers"]["tgt"] == "tgt"
    assert client._wangyin_session is None


async def test_wangyin_does_not_retry_non_decrypt_errors() -> None:
    """Real API errors fail immediately without a plain control request."""
    session = _SequencedSession(
        ['{"status":-3,"error":{"errorCode":"-3","errorInfo":"busy"}}']
    )
    client = _encrypted_client(session)

    with pytest.raises(JdSmartError, match="busy"):
        await client._request_wangyin_json("/c/service/x", '{"json":{}}')

    assert len(session.calls) == 1
