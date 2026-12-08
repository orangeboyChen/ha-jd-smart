# JD Smart for Home Assistant

Unofficial Home Assistant custom integration for air conditioners and smart plugs controlled through the JD Smart / JD Xiaojia app.

This repository packages the JD Smart device control API as a Home Assistant custom integration. It is not affiliated with JD.com, JD Smart, JD Xiaojia, or Home Assistant.

[简体中文 README](README_zh-Hans.md)

## Purpose

This repository is for users who own devices controlled through the JD Smart / JD Xiaojia app and can extract session values from a local app traffic capture. This does not mean JD-branded devices only; it means devices connected to JD Smart / JD Xiaojia, such as KFR 35GW style wall-mounted air conditioners or JD smart plugs.

## Features

- Climate entity for power, HVAC mode, target temperature, fan speed, vertical swing, and sleep preset.
- Switch entities for backlight, display, and powerful mode.
- Smart plug support: a power switch plus a live power sensor.
- Select entity for horizontal swing direction.
- Sensor entities for current temperature, humidity, live power (plugs), and diagnostic values.
- Config flow UI.
- Automatic `tgt` token refresh with backoff retries and recovery notifications.

## Installation

### HACS

Add this repository as a HACS custom repository:

```text
https://github.com/orangeboyChen/ha-jd-smart
```

Repository type:

```text
Integration
```

Install it from HACS, restart Home Assistant, then add the integration from:

```text
Settings -> Devices & services -> Add integration -> JD Smart
```

When JD Smart is already configured, adding the integration again first asks
whether to manually enter authentication data, refresh authentication, or add
more devices.

### Manual

Copy the integration into your Home Assistant configuration directory:

```text
config/custom_components/jd_smart/
```

Restart Home Assistant, then add the integration from:

```text
Settings -> Devices & services -> Add integration -> JD Smart
```

## Configuration

You need values from a working JD Smart / JD Xiaojia mobile app session. You can capture HTTPS traffic with a tool such as Stream, Proxyman, Charles, HTTP Toolkit, or mitmproxy.

Open the air conditioner page and capture a successful request to:

```text
https://api.smart.jd.com/c/service/integration/v1/getDeviceSnapshot_v1
```

Use values from the same request whenever possible. You do not need to enter
`feed_id` manually. After authentication, the integration fetches the available
devices and lets you select one or more air conditioners. Devices that are
already configured are hidden from the selection list. Unsupported device categories
show a notification with a pull request link.

`cookie`

The full `Cookie` request header from the captured app request.

`tgt`

The `tgt` request header from the captured app request.

`pin`

Optional JD account PIN, used for token refresh.

`sgm_context`

The `Sgm-Context` request header. It is optional in the UI, but copy it if your working capture contains it.

`device_id`

The `device_id` query parameter from the request URL. If left empty, the integration generates one, but using the captured value is recommended.

`platform`

The exact `plat` query parameter from your capture. Do not guess this value. The confirmed iOS capture used `iPhone`; other platforms should use the captured value.

`app_version`

Fetched automatically from the [JD Smart listing on Tencent MyApp](https://sj.qq.com/appdetail/com.jd.iots). The integration checks when configuring an account, at startup, and once a day while running. If the listing is unavailable, it uses the last successfully fetched version; without one, it uses `2.5.1`.

`device_model`

The `hard_platform` query parameter and `appplatform` request header.

`platform_version`

The `plat_version` query parameter and `appplatformversion` request header.

`channel`

The `channel` query parameter in the captured request URL, for example
`channel=76161171`. Use the value from your working capture.

`user_agent`

The request `User-Agent` header.

## Easiest setup: paste the curl command

Instead of copying every field by hand you can paste the whole request from
your app capture into the `curl` box at the top of the form. The integration
parses it and fills in `Cookie`, `tgt`, `Sgm-Context`, `User-Agent`, `platform`,
`device_model`, `platform_version`, `device_id` and `channel`.
The account PIN is taken from the `pt_pin` cookie, which the token refresh
requires.

Fields you type manually always win over values found in the pasted command,
so you can paste a capture and then correct a single value. If the text cannot
be parsed the form shows an error and keeps your input.

## Support for smart plugs

Smart plugs (server category `102010`) are added as two entities:

- a `switch` entity that toggles the mains output;
- a `sensor` entity showing **live power in watts**.

The plug reports its switch state in the `Power` stream (`0` = off, `1` = on)
and its instantaneous active power in the `CurrentPowerSum` stream. Despite
the `Sum` in the name, `CurrentPowerSum` is not a running energy total: it
fluctuates with the connected load (an idle plug reads `0`, a small load reads
a few watts) and is reported directly in watts. Only four streams are exposed
by these plugs (`Power`, `Mode`, `ScreenDisplay`, `CurrentPowerSum`), so no
voltage or current entities are created.

Smart plugs have no cumulative energy counter, so no `kWh` entity is created.

Control commands go through the same `controlDevice_v1` endpoint as the air
conditioner, and stream ids are matched case-insensitively because plugs use
title-case names while air conditioners use lower case.

## Entities

The climate entity supports power, HVAC mode, target temperature, current temperature, current humidity, fan speed, vertical swing, and sleep preset. The target temperature range is 18-32 C with 1 C steps.

`climate.turn_on` sends power together with the mode in the latest JD Smart device snapshot. If the device does not report a recognized mode, it uses auto mode. `climate.turn_off` sends only power off.

Switch entities include backlight, display, and powerful mode for air
conditioners, and a single power switch for smart plugs.

The select entity controls horizontal swing direction.

Sensor entities include current temperature, current humidity, TVOC, runtime counters, speaker raw value, MDP mode, protection state, and other diagnostic values.

## Development

Install the test environment and run the test suite with `uv`:

```bash
uv sync --group test
uv run --group test pytest
```

## Disclaimer

This is an unofficial integration and is not affiliated with JD.com, JD Smart, or
Home Assistant. Use of this integration may violate the JD Smart / JD Xiaojia
Terms of Service. Use it at your own risk. See [DISCLAIMER.md](DISCLAIMER.md)
for the full disclaimer.
