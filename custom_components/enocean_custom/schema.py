"""Shared configuration validators for EnOcean identifiers."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol

from .const import UI_DEVICE_PLATFORMS
from .device_intelligence import (
    MAX_MANUFACTURER_ID,
    PERSISTED_METADATA_FIELDS,
    Evidence,
    SupportVerdict,
)
from .eep_catalog import is_generic_supported
from .eltako import (
    COVER_EEP,
    COVER_TYPES,
    ELTAKO_TYPE,
    MAX_TILT_SECONDS,
    MAX_TRAVEL_SECONDS,
    MIN_TRAVEL_SECONDS,
    RELAY_EEP,
    is_eltako_row,
)
from .identity import GENERIC_SENSOR_DEVICE_CLASS
from .nodon import valid_nodon_asp_channel
from .ubiwizz import UBIWIZZ_ACTUATOR_PROFILES, valid_ubiwizz_actuator_channel


def exact_finite_int(value: object) -> int:
    """Coerce exact finite integers without bools or lossy truncation."""
    if isinstance(value, bool):
        raise vol.Invalid("expected integer, not boolean")
    try:
        integer = int(value)
        numeric = float(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise vol.Invalid("expected finite integer") from err
    if not math.isfinite(numeric):
        raise vol.Invalid("expected finite integer")
    if numeric != integer:
        raise vol.Invalid("integer value must not require truncation")
    return integer


def strict_int(value: object) -> int:
    """Require a real Python integer, excluding booleans and all floats."""
    if type(value) is not int:
        raise vol.Invalid("expected strict integer")
    return value


def finite_float(value: object) -> float:
    """Coerce finite persisted numeric values without accepting booleans."""
    if isinstance(value, bool):
        raise vol.Invalid("expected number, not boolean")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise vol.Invalid("expected finite number") from err
    if not math.isfinite(result):
        raise vol.Invalid("expected finite number")
    return result


BYTE = vol.All(strict_int, vol.Range(min=0, max=255))
ENOCEAN_ID = vol.All(cv.ensure_list, [BYTE], vol.Length(min=4, max=4))


def optional_enocean_id(value: object) -> list[int]:
    """Accept an omitted receive ID or validate one complete EnOcean ID."""
    values = cv.ensure_list(value)
    if not values:
        return []
    return ENOCEAN_ID(values)


# Config entry options: devices added and removed entirely from the UI.
CONF_UI_DEVICES = "ui_devices"
CONF_RADIO_METADATA = "radio_metadata"
# Device types the options flow may persist for climate entities. A5-20-04
# stays YAML-only: its UI surface is not modeled yet.
UI_CLIMATE_DEVICE_TYPES = ("SRC-D08",)


RADIO_METADATA_SCHEMA = vol.Schema(
    {
        vol.Optional("sender_id"): ENOCEAN_ID,
        vol.Optional("eep"): vol.Match(r"^[0-9A-F]{2}-[0-9A-F]{2}-[0-9A-F]{2}$"),
        vol.Optional("manufacturer_id"): vol.All(
            strict_int, vol.Range(min=0, max=MAX_MANUFACTURER_ID)
        ),
        vol.Optional("product_id"): vol.Match(r"^[0-9A-F]{12}$"),
        vol.Optional("product_reference"): vol.All(
            strict_int, vol.Range(min=0, max=0xFFFFFFFF)
        ),
        vol.Optional("evidence"): vol.In([member.value for member in Evidence]),
        vol.Optional("support"): vol.In([member.value for member in SupportVerdict]),
        vol.Optional("manufacturer_conflict"): bool,
        vol.Optional("eep_source"): vol.In(
            ("radio_declared", "product_declared", "observed", "manual")
        ),
    },
    extra=vol.PREVENT_EXTRA,
)


def _validate_radio_metadata(value: object) -> dict:
    """Validate the bounded, non-secret Device Intelligence representation.

    Config entry options are hand-editable in ``.storage``. Free-text
    manufacturer/model/model_id are therefore never accepted here: they are
    resolved from ``product_id`` against the official catalog at runtime, so a
    forged string cannot reach the Device Registry.
    """
    if not isinstance(value, dict):
        raise vol.Invalid("radio_metadata must be an object")
    if not set(value) <= PERSISTED_METADATA_FIELDS:
        raise vol.Invalid("radio_metadata contains unsupported fields")
    return RADIO_METADATA_SCHEMA(value)


def _validate_radio_metadata_identity(device: dict) -> dict:
    """Reject metadata whose sender disagrees with the device it is attached to."""
    metadata = device.get(CONF_RADIO_METADATA)
    if not metadata:
        return device
    sender_id = metadata.get("sender_id")
    if sender_id is not None and sender_id != device["id"]:
        raise vol.Invalid("radio_metadata sender_id must match the device id")
    return device


def _validate_eltako_fields(device: dict) -> None:
    """Validate an Eltako relay or cover row (``eltako.py``)."""
    if not device.get("sender_id"):
        raise vol.Invalid("sender_id is required for Eltako actuators")
    if device["sender_id"] == device["id"]:
        raise vol.Invalid("sender_id must differ from the actuator id")
    if device["channel"] != 0:
        raise vol.Invalid("Eltako actuators support channel 0 only")
    if device.get("actuator_profile") is not None:
        raise vol.Invalid("Eltako actuators take no actuator_profile")
    is_cover = device["platform"] == "cover"
    eep = (device.get(CONF_RADIO_METADATA) or {}).get("eep")
    expected = COVER_EEP if is_cover else RELAY_EEP
    if eep not in (None, expected):
        raise vol.Invalid(f"this Eltako actuator requires the {expected} EEP when set")
    if is_cover and not (device.get("time_opens") and device.get("time_closes")):
        raise vol.Invalid("time_opens and time_closes are required for Eltako covers")
    if is_cover and device.get("time_tilts", 0) >= min(
        device["time_opens"], device["time_closes"]
    ):
        raise vol.Invalid("time_tilts must be shorter than both run times")


def _validate_platform_fields(device: dict) -> dict:
    """Validate and populate platform-specific UI fields."""
    if is_eltako_row(device):
        _validate_eltako_fields(device)
        return device
    if device["platform"] == "switch":
        eep = (device.get(CONF_RADIO_METADATA) or {}).get("eep")
        if not valid_nodon_asp_channel(eep, device["channel"]):
            raise vol.Invalid(
                "D2-01-0A supports actuator channel 0 or 1 only (the NodOn "
                "ASP-2-1-00 reports its output as I/O channel 1)"
            )
        actuator_profile = device.get("actuator_profile")
        if actuator_profile is not None:
            if not valid_ubiwizz_actuator_channel(actuator_profile, device["channel"]):
                raise vol.Invalid(
                    f"{actuator_profile} supports actuator channels 0 and 1 only"
                )
            profile_eep = UBIWIZZ_ACTUATOR_PROFILES[actuator_profile].eep
            if eep is not None and eep != profile_eep:
                raise vol.Invalid(
                    f"{actuator_profile} requires the {profile_eep} EEP when set"
                )
    if device["platform"] == "cover":
        if device["channel"] != 0:
            raise vol.Invalid("D2-05-00 supports actuator channel 0 only")
        eep = (device.get(CONF_RADIO_METADATA) or {}).get("eep")
        if eep not in (None, "D2-05-00"):
            raise vol.Invalid("cover rows require the D2-05-00 EEP")
    if device["platform"] == "light" and not device.get("sender_id"):
        raise vol.Invalid("sender_id is required for light devices")
    if device["platform"] == "climate":
        if not device.get("id_switch"):
            raise vol.Invalid("id_switch is required for climate devices")
        if not device.get("device_type"):
            raise vol.Invalid("device_type is required for climate devices")
        if not device.get("sensor_entity_id"):
            raise vol.Invalid("sensor_entity_id is required for climate devices")
        if cv.positive_time_period(device["command_frequency"]) < timedelta(seconds=1):
            raise vol.Invalid("command_frequency must be at least one second")
    if device["platform"] == "sensor":
        if device["device_class"] is None:
            device["device_class"] = "powersensor"
        if device["device_class"] not in (
            "humidity",
            "powersensor",
            "temperature",
            "windowhandle",
            "contact",
            "shuttercontact",
            GENERIC_SENSOR_DEVICE_CLASS,
        ):
            raise vol.Invalid("unsupported sensor device_class")
        if device["device_class"] == GENERIC_SENSOR_DEVICE_CLASS:
            eep = (device.get(CONF_RADIO_METADATA) or {}).get("eep")
            if not is_generic_supported(eep):
                raise vol.Invalid(
                    "device_class eep requires a radio_metadata EEP with a generic decoder"
                )
        if (
            device["device_class"] == "temperature"
            and device["min_temp"] >= device["max_temp"]
        ):
            raise vol.Invalid("min_temp must be lower than max_temp")
        if (
            device["device_class"] == "temperature"
            and device["range_from"] == device["range_to"]
        ):
            raise vol.Invalid("range_from and range_to must differ")
    return device


_TRAVEL_SECONDS = vol.All(
    finite_float, vol.Range(min=MIN_TRAVEL_SECONDS, max=MAX_TRAVEL_SECONDS)
)

UI_DEVICE_SCHEMA = vol.Schema(
    vol.All(
        {
            vol.Required("id"): ENOCEAN_ID,
            vol.Required("platform"): vol.In(UI_DEVICE_PLATFORMS),
            vol.Required("name"): cv.string,
            vol.Optional(CONF_RADIO_METADATA, default=None): vol.Any(
                None, _validate_radio_metadata
            ),
            vol.Optional("device_class", default=None): vol.Any(None, cv.string),
            vol.Optional("channel", default=0): vol.All(
                exact_finite_int, vol.Range(min=0, max=31)
            ),
            vol.Optional("actuator_profile", default=None): vol.Any(
                None, vol.In(UBIWIZZ_ACTUATOR_PROFILES)
            ),
            vol.Optional("switch_type", default=None): vol.Any(
                None, vol.In(("default", "RPS", ELTAKO_TYPE))
            ),
            # No default: rows stored before these fields existed keep their
            # exact normalized form.
            vol.Optional("cover_type"): vol.In(COVER_TYPES),
            vol.Optional("time_opens"): _TRAVEL_SECONDS,
            vol.Optional("time_closes"): _TRAVEL_SECONDS,
            vol.Optional("time_tilts"): vol.All(
                finite_float, vol.Range(min=0, max=MAX_TILT_SECONDS)
            ),
            vol.Optional("sender_id", default=None): vol.Any(None, ENOCEAN_ID),
            vol.Optional("id_switch", default=None): vol.Any(None, ENOCEAN_ID),
            vol.Optional("device_type", default=None): vol.Any(
                None, vol.In(("SRC-D08",))
            ),
            vol.Optional("sensor_entity_id", default=None): vol.Any(None, cv.entity_id),
            vol.Optional("temperature_frost_protection", default=8.0): vol.All(
                finite_float, vol.Range(min=0, max=20)
            ),
            vol.Optional("sensor_target_temperature_range", default=5): vol.All(
                exact_finite_int, vol.Range(min=0, max=20)
            ),
            vol.Optional(
                "sensor_target_temperature_update_tolerance", default=0.5
            ): vol.All(finite_float, vol.Range(min=0, max=10)),
            vol.Optional("target_temperature_base_value", default=21.0): vol.All(
                finite_float, vol.Range(min=5, max=35)
            ),
            vol.Optional("target_temperature_reduction_night", default=4.0): vol.All(
                finite_float, vol.Range(min=0, max=20)
            ),
            vol.Optional("command_frequency", default="00:17:00"): cv.string,
            vol.Optional("pi_control_Kp", default=5.0): vol.All(
                finite_float, vol.Range(min=0.001, max=100)
            ),
            vol.Optional("pi_control_Tn", default=240.0): vol.All(
                finite_float, vol.Range(min=0.001, max=1440)
            ),
            vol.Optional("max_temp", default=40): vol.All(
                exact_finite_int, vol.Range(min=-100, max=100)
            ),
            vol.Optional("min_temp", default=0): vol.All(
                exact_finite_int, vol.Range(min=-100, max=100)
            ),
            vol.Optional("range_from", default=255): vol.All(
                exact_finite_int, vol.Range(min=0, max=255)
            ),
            vol.Optional("range_to", default=0): vol.All(
                exact_finite_int, vol.Range(min=0, max=255)
            ),
        },
        _validate_platform_fields,
        _validate_radio_metadata_identity,
    )
)

UI_DEVICES_SCHEMA = vol.All(cv.ensure_list, [UI_DEVICE_SCHEMA])


def used_sender_ids(rows: Any) -> list[list[int]]:
    """Return every sender ID an existing row actually transmits as.

    Only the fields a row *transmits from* count, never a row's own receive
    address: a switch's ``id`` only counts for ``switch_type: RPS``, since a
    ``default`` (D2) row transmits as the dongle's own Base ID instead
    (``get_gateway_base_id``), and a light's ``id`` is its optional D2-01-12
    feedback address, not what it sends teach-in/dim commands as.
    """
    ids: list[list[int]] = []
    for row in valid_ui_devices(rows):
        platform = row.get("platform")
        if (platform == "light" or is_eltako_row(row)) and row.get("sender_id"):
            ids.append(list(row["sender_id"]))
        elif platform == "climate" and row.get("id_switch"):
            ids.append(list(row["id_switch"]))
        elif platform == "switch" and row.get("switch_type") == "RPS":
            ids.append(list(row["id"]))
    return ids


def valid_ui_devices(value: Any) -> list[dict]:
    """Return only the well-formed UI devices from a raw options value.

    Config entry options can be hand-edited in .storage; platform setup must
    never crash on a malformed entry, it skips the bad rows instead.
    """
    if not isinstance(value, list):
        return []
    valid: list[dict] = []
    for device in value:
        try:
            valid.append(UI_DEVICE_SCHEMA(device))
        except vol.Invalid:
            continue
    return valid
