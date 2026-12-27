"""Diagnostics support for the EnOcean config entry and its devices.

Both exports are written for remote support: they describe lifecycle,
configuration shape and radio health without ever including a sender ID, a
Product ID, a device name or the serial path. The per-device export adds the
rows configured for that sender, the inbox facts and the last raw telegram with
its sender bytes blanked.
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .availability import availability_settings, silence_category
from .const import DOMAIN
from .device_rows import (
    device_subentries,
    device_subentry_id,
    legacy_rows,
    rows_for_sender,
)
from .dongle import EnOceanDongle
from .enocean_library.utils import combine_hex
from .identity import gateway_device_identifier
from .inbox import get_device_inbox
from .ubiwizz_repeater import ubiwizz_repeater_diagnostics

TO_REDACT = {
    CONF_DEVICE,
    "id",
    "sender_id",
    "product_id",
    "product_reference",
    "manufacturer_id",
    "radio_metadata",
    "ui_devices",
    "name",
}

_SENDER_IDENTIFIER = re.compile(r"\A[0-9A-Fa-f]{8}\Z")

# Row fields that describe configuration shape without identifying anything.
_ROW_SHAPE_FIELDS = (
    "platform",
    "device_class",
    "channel",
    "switch_type",
    "cover_type",
    "actuator_profile",
)
_METADATA_SHAPE_FIELDS = (
    "eep",
    "eep_source",
    "evidence",
    "support",
    "manufacturer_conflict",
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry[EnOceanDongle]
) -> dict[str, Any]:
    """Return config and serial-worker health without exposing the full path."""
    inbox = get_device_inbox(hass)
    return {
        "config_entry": async_redact_data(dict(entry.data), TO_REDACT),
        "dongle": entry.runtime_data.diagnostics(),
        "inbox": {
            "observed_senders_count": inbox.observed_senders_count if inbox else 0
        },
        "availability": availability_settings(
            getattr(entry, "options", {})
        ).as_options(),
        "ubiwizz_repeater": ubiwizz_repeater_diagnostics(),
        # Counts only: how many radio devices are subentries, how many valid
        # rows still wait outside one (normally zero after the minor-3 migration).
        "subentries": {
            "minor_version": getattr(entry, "minor_version", None),
            "device_subentries": len(device_subentries(entry)),
            "legacy_rows": len(legacy_rows(entry)),
        },
    }


def _row_shape(row: dict[str, Any]) -> dict[str, Any]:
    """Describe one UI row by its configuration shape only."""
    shape: dict[str, Any] = {field: row.get(field) for field in _ROW_SHAPE_FIELDS}
    metadata = row.get("radio_metadata") or {}
    # Named "profile", not "radio_metadata": the latter is a redacted key
    # because it carries identifiers in the options; only its shape is kept.
    shape["profile"] = {
        field: metadata.get(field)
        for field in _METADATA_SHAPE_FIELDS
        if field in metadata
    }
    shape["silence_category"] = silence_category(row)
    return shape


def _entity_shape(entity: er.RegistryEntry, sender_decimal: str) -> dict[str, Any]:
    """Describe a registry entity without its identity."""
    unique_id = entity.unique_id or ""
    suffix = (
        unique_id[len(sender_decimal) :]
        if unique_id.startswith(sender_decimal)
        else None
    )
    return {
        "domain": entity.domain,
        "unique_id_suffix": suffix,
        "translation_key": entity.translation_key,
        "original_device_class": entity.original_device_class,
        "disabled_by": entity.disabled_by.value if entity.disabled_by else None,
        "entity_category": (
            entity.entity_category.value if entity.entity_category else None
        ),
    }


def _signal_shape(signal: Any) -> dict[str, Any] | None:
    """Describe the last decoded SIGNAL (RORG 0xD0) telegram, or None.

    Display-only: a Product ID or revision observed here is never written
    back into a row's declared profile.
    """
    if signal is None:
        return None
    return {
        "mid": f"0x{signal.mid:02X}",
        "energy_status_percent": (
            signal.energy_status.percent if signal.energy_status else None
        ),
        "revision": (
            {
                "sw_version": signal.revision.sw_version,
                "hw_version": signal.revision.hw_version,
            }
            if signal.revision
            else None
        ),
        "heartbeat": signal.heartbeat,
        "rx_channel_quality": (
            {
                "dbm_worst": signal.rx_channel_quality.dbm_worst,
                "dbm_best": signal.rx_channel_quality.dbm_best,
                "subtelegram_count": signal.rx_channel_quality.subtelegram_count,
                "max_repeater_level": signal.rx_channel_quality.max_repeater_level,
            }
            if signal.rx_channel_quality
            else None
        ),
        "product_id": (
            {
                "manufacturer_id": signal.product_id.manufacturer_id,
                "product_reference": signal.product_id.product_reference,
            }
            if signal.product_id
            else None
        ),
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry[EnOceanDongle], device: dr.DeviceEntry
) -> dict[str, Any]:
    """Return anonymized facts about one device: the dongle or one radio sender."""
    # "kind", not "device": CONF_DEVICE is a redacted key (the serial path).
    ours = {identifier for domain, identifier in device.identifiers if domain == DOMAIN}
    if gateway_device_identifier(entry.entry_id) in ours:
        return {"kind": "gateway", "dongle": entry.runtime_data.diagnostics()}

    senders = [
        identifier for identifier in ours if _SENDER_IDENTIFIER.match(identifier)
    ]
    if not senders:
        # An opaque/non-radio registry identifier is not a safe export either:
        # it may be a Product ID or customer-chosen text, not just a weird tag.
        return {"kind": "unknown", "identifiers": [REDACTED for _ in sorted(ours)]}
    sender_bytes = [int(senders[0][index : index + 2], 16) for index in range(0, 8, 2)]
    sender_int = combine_hex(sender_bytes)

    rows = [_row_shape(row) for row in rows_for_sender(entry, sender_int)]
    inbox = get_device_inbox(hass)
    observation = inbox.get(sender_int) if inbox is not None else None
    radio: dict[str, Any] | None = None
    if observation is not None:
        radio = {
            "last_seen": observation.last_seen.isoformat(),
            "packet_count": observation.packet_count,
            "last_rssi_dbm": observation.last_rssi_dbm,
            "last_repeater_count": observation.last_repeater_count,
            "rorgs": sorted(f"0x{rorg:02X}" for rorg in observation.rorgs),
            # Sender bytes are already blanked by the inbox.
            "last_telegram": (
                " ".join(f"{byte:02X}" for byte in observation.last_payload)
                if observation.last_payload is not None
                else None
            ),
            "last_signal": _signal_shape(observation.last_signal),
        }
    sender_decimal = str(sender_int)
    entities = [
        _entity_shape(entity, sender_decimal)
        for entity in er.async_entries_for_device(
            er.async_get(hass), device.id, include_disabled_entities=True
        )
        if entity.platform == DOMAIN
    ]
    return async_redact_data(
        {
            "kind": "radio_sender",
            # Whether this device is attached to its own config subentry (the
            # id itself is an opaque ULID and is not exported).
            "in_subentry": device_subentry_id(device, entry.entry_id) is not None,
            "rows": rows,
            "radio": radio,
            "entities": entities,
            "availability": availability_settings(entry.options).as_options(),
        },
        TO_REDACT,
    )
