"""TinyTuya transport and setup credential sources."""

from contextlib import contextmanager
import json
import logging

import tinytuya

_LOGGER = logging.getLogger(__name__)


class DeviceError(Exception):
    """The charger did not accept or answer a local query."""


@contextmanager
def connection(device_id, host, local_key, version, **kwargs):
    device = tinytuya.Device(device_id, host, local_key, version=float(version), **kwargs)
    device.set_socketTimeout(3)
    device.set_socketRetryLimit(1)
    try:
        yield device
    finally:
        device.close()


def read(device_id, host, local_key, version):
    with connection(device_id, host, local_key, version) as device:
        response = device.status()
    if not isinstance(response, dict) or not isinstance(response.get("dps"), dict):
        raise DeviceError("Tuya status query failed")
    if not response["dps"]:
        raise DeviceError("Tuya status query returned no data")
    return response["dps"]


def write(device_id, host, local_key, version, dp, value):
    with connection(device_id, host, local_key, version) as device:
        response = device.set_value(dp, value)
    if not isinstance(response, dict) or "Error" in response:
        raise DeviceError("Tuya write was not acknowledged")


def import_devices(payload):
    """Read TinyTuya wizard exports or an ID-keyed device object."""
    rows = json.loads(payload)
    if isinstance(rows, dict):
        rows = [
            {"id": device_id, **row}
            for device_id, row in rows.items()
            if isinstance(row, dict)
        ]
    if not isinstance(rows, list):
        raise ValueError("Expected a device list")
    devices = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = row.get("key") or row.get("local_key")
        if row.get("id") and isinstance(key, str) and len(key.encode()) == 16:
            devices[row["id"]] = {
                "local_key": key,
                "name": row.get("name") or "Sinotek Charger",
                "host": row.get("ip") or "",
                "version": str(row.get("version", "")),
            }
    if not devices:
        raise ValueError("No usable device keys")
    return devices


def cloud_devices(region, access_id, secret, user_id):
    """Fetch the linked account's device keys using its Tuya user ID."""
    from urllib.parse import quote

    if not all(value.strip() for value in (access_id, secret, user_id)):
        raise ValueError("Cloud API credentials and User ID are required")
    try:
        cloud = tinytuya.Cloud(
            apiRegion=region, apiKey=access_id.strip(), apiSecret=secret.strip()
        )
    except Exception as error:
        _LOGGER.warning("Tuya Cloud token setup failed (%s): %s", region, type(error).__name__)
        raise
    try:
        response = cloud.cloudrequest(
            f"/v1.0/users/{quote(user_id.strip(), safe='')}/devices"
        )
    except Exception as error:
        _LOGGER.warning("Tuya Cloud device request failed (%s): %s", region, type(error).__name__)
        raise
    if not isinstance(response, dict) or not response.get("success"):
        # Only log numeric error codes. Raw responses may contain credentials.
        code = response.get("code", response.get("Err")) if isinstance(response, dict) else None
        payload = response.get("Payload") if isinstance(response, dict) else None
        if str(code) == "911" and isinstance(payload, str):
            reason = next(
                (label for label, phrases in (
                    ("invalid client ID", ("clientid is invalid", "client id is invalid", "invalid client")),
                    ("invalid signature", ("sign invalid", "signature invalid", "invalid signature")),
                    ("invalid request time", ("request time is invalid", "timestamp", "request time")),
                    ("IP restriction", ("ip whitelist", "ip not", "ip address", "ip forbidden")),
                    ("permission denied", ("permission", "unauthorized", "not authorized")),
                    ("no response", ("no response",)),
                ) if any(phrase in payload.lower() for phrase in phrases)),
                "unclassified token error",
            )
            _LOGGER.warning("Tuya Cloud token rejected (%s): %s", region, reason)
        _LOGGER.warning(
            "Tuya Cloud device request rejected (%s): code=%s, response_type=%s",
            region, code if type(code) is int or (isinstance(code, str) and code.isascii() and code.isdecimal()) else "unavailable",
            type(response).__name__,
        )
        raise ValueError("Tuya Cloud did not return the linked account's devices")
    rows = response.get("result")
    if not isinstance(rows, list):
        _LOGGER.warning("Tuya Cloud invalid device list (%s): %s", region, type(rows).__name__)
        raise ValueError("Tuya Cloud returned an invalid device list")
    # A linked account can be saved before it has any devices. Keep malformed
    # responses and nonempty lists without usable keys as validation failures.
    if not rows:
        return {}
    try:
        devices = import_devices(json.dumps(rows))
    except ValueError:
        _LOGGER.warning("Tuya Cloud returned %d devices without usable keys (%s)", len(rows), region)
        raise
    # Cloud IP is the public egress address, not a LAN endpoint.
    for device in devices.values():
        device["host"] = ""
    return devices
