"""Options flow: add and remove EnOcean devices without editing YAML."""

from __future__ import annotations

import asyncio
import copy
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import voluptuous as vol
from homeassistant.config_entries import OptionsFlow
from homeassistant.const import (
    CONF_ENTITY_ID,
    CONF_NAME,
    CONF_PLATFORM,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .availability import (
    CATEGORIES,
    CONF_AVAILABILITY,
    CONF_ENABLED,
    MAX_MINUTES,
    AvailabilitySettings,
    availability_settings,
    minutes_key,
)
from .const import (
    CONF_ALLOW_SIMULATION,
    DOMAIN,
    LEARN_TIMEOUT_DEFAULT,
    LOGGER,
    SERVICE_SEND_TEACH_IN,
    SIGNAL_RECEIVE_MESSAGE,
)
from .d2_01 import (
    CONF_D2_01_FEEDBACK_CHECK,
    CONF_D2_01_MEASUREMENT_POLL_MINUTES,
    CONF_D2_01_QUERY_ON_START,
    DEFAULT_STATES,
    MEASUREMENT_POLL_MAX_MINUTES,
    D201LocalSettings,
    D201Target,
    d2_01_measurement_targets,
    d2_01_targets,
    get_d2_01_runner,
    is_measurement_row,
    local_settings_targets,
    measurement_companion_rows,
    measurement_poll_minutes,
    measurement_row_collides,
)
from .device_catalog import (
    UBIWIZZ_LIGHT_D2_01_08,
    get_product_recipe,
    recipes_for_platform,
)
from .device_form import (
    CONF_MANUAL_EEP as _CONF_MANUAL_EEP,
)
from .device_form import (
    CONF_QR_CODE as _CONF_QR_CODE,
)
from .device_form import (
    declare_profile_on_row,
    declared_generic_eep,
    device_details_schema,
    device_form_schema,
    exact_int,
    finite_float,
    manual_eep_offered,
    parse_commissioning_code,
    parse_sender_id,
    validate_device_details,
)
from .device_intelligence import (
    UNKNOWN_PLACEHOLDER,
    CommissioningIdentity,
    Evidence,
    RadioIdentity,
    apply_manual_eep,
    extract_radio_identity,
    flow_placeholders,
    metadata_declares_eep,
    parse_commissioning_identity,
    parse_manual_eep,
    reconcile_commissioning_metadata,
    safe_metadata,
)
from .device_rows import configured_rows, stored_ui_rows
from .enocean_library.protocol.constants import PACKET, RORG
from .enocean_library.protocol.d2 import is_matching_d2_01_feedback
from .enocean_library.protocol.packet import (
    Packet as ESP3Packet,
)
from .enocean_library.protocol.packet import (
    UTETeachInPacket,
)
from .enocean_library.utils import combine_hex, to_hex_string
from .entity import build_radio_optional, get_gateway_base_id
from .identity import (
    additive_ui_device_entity_identities,
    d2_01_refresh_unique_id,
    rocker_event_unique_id,
    sender_diagnostic_identities,
    teach_in_button_identities,
    ui_device_entity_identities,
)
from .inbox import get_device_inbox, pending_adoption_code
from .learn import get_known_ids, get_learn_manager
from .light import CONF_SENDER_ID
from .nodon import (
    NODON_MANUFACTURER_ID,
    is_nodon_asp_eep,
    nodon_asp_accepted_ute_request_channels,
)
from .runtime import get_gateway
from .schema import (
    CONF_RADIO_METADATA,
    CONF_UI_DEVICES,
    UI_DEVICE_SCHEMA,
    used_sender_ids,
    valid_ui_devices,
)
from .sender_pool import allocate_sender_id
from .switch import CONF_ACTUATOR_PROFILE, CONF_CHANNEL
from .ubiwizz import UBID1507C, accepted_ute_request_channels
from .ubiwizz_repeater import (
    UBIWIZZ_REPEATER_CANDIDATE_EEPS,
    UBIWIZZ_REPEATER_LEVELS,
    UbiwizzRepeaterDiagnosticRequest,
    parse_ubiwizz_repeater_request,
)
from .yaml_import import yaml_inventory

_FLOW_OWNER = "options_flow"
# The Configure menu is grouped by what the user wants to do. Every guided
# flow stays reachable exactly one level down; "init" is the way back.
_MAIN_MENU: Final = ("add_device", "troubleshoot", "manage", "preferences")
_ADD_DEVICE_MENU: Final = (
    "learn",
    "qr_code",
    "ute_discover",
    "pair_actuator",
    "commission_existing",
    "init",
)
_TROUBLESHOOT_MENU: Final = (
    "declare_profile",
    "radio_probe",
    "ubiwizz_repeater",
    "init",
)
_PREFERENCES_MENU: Final = (
    "settings",
    "actuators",
    "plug_settings",
    "simulation",
    "init",
)
# The CMD 0x2 form of the NodOn plugs. The frame rewrites every setting and
# the plug cannot report most of them, so no field is ever pre-filled.
_PLUG_STATUS_LED: Final = "status_led"
_PLUG_DEFAULT_STATE: Final = "default_state"
_PLUG_LOCAL_CONTROL: Final = "local_control"
_PLUG_POWER_FAILURE: Final = "power_failure_detection"
_PLUG_TAUGHT_IN: Final = "taught_in_devices"
_PLUG_CONFIRM: Final = "confirm_overwrite"
_PLUG_CHOICES: Final[dict[str, tuple[str, ...]]] = {
    _PLUG_STATUS_LED: ("day", "night"),
    _PLUG_DEFAULT_STATE: tuple(DEFAULT_STATES),
    _PLUG_LOCAL_CONTROL: ("enabled", "disabled"),
    _PLUG_POWER_FAILURE: ("enabled", "disabled"),
    _PLUG_TAUGHT_IN: ("enabled", "disabled"),
}
# What a listening window that heard nothing new offers next: listen again,
# type the ID instead, or go back to the list of ways to add a device.
_LEARN_TIMEOUT_MENU: Final = ("learn", "qr_code", "add_device")
_CONF_CATALOG_PRODUCT = "catalog_product"
_CATALOG_CUSTOM = "__custom__"
_CONF_ACTUATOR_TYPE = "actuator_type"
_CONF_FAILURE_ACTION = "failure_action"
_CONF_CONFIRM_RELAY_D2 = "confirm_relay_d2"
_ACTUATOR_RELAY = "relay_d2"
_ACTUATOR_DIMMER = "dimmer_4bs"
_D2_RELAY_EEP = "D2-01-12"
_UBIWIZZ_PAIRING_PROFILE = UBIWIZZ_LIGHT_D2_01_08
_CONF_UBIWIZZ_REPEATER_EEP = "ubiwizz_repeater_eep"
_CONF_UBIWIZZ_REPEATER_LEVEL = "ubiwizz_repeater_level"
_CONF_UTE_READY = "ute_ready"
_FAILURE_RETRY = "retry"
_FAILURE_KEEP = "keep"
_FAILURE_DELETE = "delete"

# Profiles the request-driven UTE association answers, and nothing else. The
# Ubiwizz UBID1507C (``D2-01-12``; ``D2-01-08`` in the historical capture)
# announces its two outputs as DB5 ``0x02``; both NodOn ASP-2-1-x0 plugs
# announce their single output as DB5 ``0x01`` (``nodon.py``). Every one of
# them declares manufacturer ``0x046``. DB5 is a channel count in all these
# captures: it is checked, never used to pick the stored output.
UTE_ASSOCIATION_EEPS: Final = ("D2-01-08", "D2-01-12", "D2-01-0A", "D2-01-0B")

# Names of the acceptance checks, as written to the debug log when a request
# is not answered. The three DB6 bits are reported as "flags".
_UTE_CHECK_SENDER: Final = "sender"
_UTE_CHECK_REQUEST_TYPE: Final = "flags (request type)"
_UTE_CHECK_UNIDIRECTIONAL: Final = "flags (unidirectional)"
_UTE_CHECK_NO_RESPONSE: Final = "flags (no response expected)"
_UTE_CHECK_EEP: Final = "EEP"
_UTE_CHECK_MANUFACTURER: Final = "manufacturer"
_UTE_CHECK_DB5: Final = "DB5"
_UTE_CHECK_FRESHNESS: Final = "freshness"


def _ute_accepted_db5(eep: str | None, channel: int) -> frozenset[int]:
    """Return the DB5 values a request declaring ``eep`` may carry for ``channel``.

    Only the two NodOn ASP TYPEs have their own table; every other request
    keeps the Ubiwizz compatibility list it had before 2.19.
    """
    if is_nodon_asp_eep(eep):
        return nodon_asp_accepted_ute_request_channels(channel)
    return accepted_ute_request_channels(UBID1507C, channel)


def _ute_request_eep(packet: Any) -> str | None:
    """Return the EEP a UTE CMD0 declares as ``RR-FF-TT``, or None."""
    rorg, func, type_ = packet.rorg_of_eep, packet.rorg_func, packet.rorg_type
    if not all(
        isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0xFF
        for value in (rorg, func, type_)
    ):
        return None
    return f"{int(rorg):02X}-{func:02X}-{type_:02X}"


def _ute_request_rejection(
    packet: UTETeachInPacket, *, target_id: list[int], channel: int
) -> str | None:
    """Return the name of the first check that leaves a request unanswered.

    ``None`` means the request addresses the armed session: exact sender,
    teach-in or not-specific request (never delete), bidirectional with a
    response expected, a D2-01 profile, manufacturer ``0x046`` and a DB5 value
    documented for the declared profile and the selected output. A request
    failing one of these is ignored and the listener stays armed, exactly as
    before 2.19; the TYPE itself (:data:`UTE_ASSOCIATION_EEPS`) and freshness
    are checked by the caller, which ends the session on them.
    """
    if list(packet.sender) != target_id:
        return _UTE_CHECK_SENDER
    if packet.request_type not in (
        UTETeachInPacket.TEACH_IN,
        UTETeachInPacket.NOT_SPECIFIC,
    ):
        return _UTE_CHECK_REQUEST_TYPE
    if not packet.bidirectional:
        return _UTE_CHECK_UNIDIRECTIONAL
    if not packet.response_expected:
        return _UTE_CHECK_NO_RESPONSE
    if packet.rorg_of_eep != RORG.VLD or packet.rorg_func != 0x01:
        return _UTE_CHECK_EEP
    if packet.rorg_manufacturer != NODON_MANUFACTURER_ID:
        return _UTE_CHECK_MANUFACTURER
    if packet.channel not in _ute_accepted_db5(_ute_request_eep(packet), channel):
        return _UTE_CHECK_DB5
    return None


def _describe_ute_request(packet: UTETeachInPacket, channel: int) -> str:
    """Describe the request fields the filter looks at; never its sender."""
    eep = _ute_request_eep(packet)
    manufacturer = packet.rorg_manufacturer
    db5 = packet.channel
    received = getattr(packet, "received", None)
    age = (
        f"{int((datetime.now(UTC) - received).total_seconds() * 1000)} ms"
        if isinstance(received, datetime)
        else "unknown"
    )
    accepted = ", ".join(
        f"0x{value:02X}" for value in sorted(_ute_accepted_db5(eep, channel))
    )
    return (
        f"EEP {eep or 'none'}, manufacturer "
        f"{f'0x{manufacturer:03X}' if isinstance(manufacturer, int) else manufacturer}, "
        f"DB5 {f'0x{db5:02X}' if isinstance(db5, int) else db5}, "
        f"request type {packet.request_type}, bidirectional {packet.bidirectional}, "
        f"response expected {packet.response_expected}, age {age}; "
        f"output {channel} accepts DB5 {accepted}"
    )


def _log_ute_request(
    message: str, packet: UTETeachInPacket, channel: int, *args: object
) -> None:
    """Write one debug line about a request of the armed session.

    The description is only built when debug logging is on: every UTE request
    heard while a session is armed passes through here.
    """
    if LOGGER.isEnabledFor(logging.DEBUG):
        LOGGER.debug(message + " (%s)", *args, _describe_ute_request(packet, channel))


PAIRING_TIMEOUT = 120.0
PAIRING_RELAY_INTERVAL = 4.0
PAIRING_DIMMER_INTERVAL = 5.0
PAIRING_DIMMER_ATTEMPTS = 3
# Explicit listening window for the operator to perform the local PRESS sequence.
# The separate protocol deadline below still bounds the response transport.
UTE_DISCOVERY_LISTEN_TIMEOUT = 180
# Upper bound, in seconds, on the wait for the dongle to confirm the physical
# write and the ESP3 result of the one directed UTE response. It starts once
# the matching module request has been answered, not when the listener is
# armed: the listening window itself is bounded by UTE_DISCOVERY_LISTEN_TIMEOUT.
UTE_DISCOVERY_TIMEOUT = 30.0
# The observed module stays in association mode for about 30 seconds and does
# not answer D2 queries during that time. Query immediately, then every 10 s:
# the fourth attempt is the first one certain to be at/after that boundary.
# Each attempt retains the D2-01 specification's own 300 ms response window.
UTE_DISCOVERY_VERIFY_ATTEMPTS = 4
UTE_DISCOVERY_VERIFY_INTERVAL = 10.0


def _ubiwizz_output_selector() -> selector.SelectSelector:
    """Return the translated one-based output picker; stored values stay 0/1."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[str(channel) for channel in UBID1507C.output_channels],
            translation_key="ute_output",
        )
    )


def _ubiwizz_output_channel(value: object) -> int | None:
    """Accept selector strings and legacy direct integer submissions."""
    if isinstance(value, str) and value in tuple(
        str(channel) for channel in UBID1507C.output_channels
    ):
        return int(value)
    channel = _exact_int(value)
    return channel if channel in UBID1507C.output_channels else None


def _unique_id_for(device: dict[str, Any]) -> str:
    """Return the unique_id of the entity on the row's own platform.

    It is computed by the same shared formulas the platforms use, so it is the
    real registry identity. Companion entities created on other platforms
    (energy counter, A5-14-01 supply voltage) are listed by
    ``ui_device_entity_identities``; collision checks and deletion use that
    complete list, while this primary identity keys rows within the flow.
    """
    return ui_device_entity_identities(device)[0][1]


# The parsers and number coercions are shared with the device subentry flow
# (``device_form.py``); the historical private names stay importable here.
_parse_sender_id = parse_sender_id
_exact_int = exact_int
_finite_float = finite_float
_parse_commissioning_code = parse_commissioning_code


def _qr_code_schema(default: str | None = None) -> vol.Schema:
    """Return the websocket-serializable commissioning-code form schema."""
    return vol.Schema(
        {
            vol.Required(
                _CONF_QR_CODE, **({"default": default} if default else {})
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            )
        }
    )


def _pair_actuator_type_schema() -> vol.Schema:
    """Return the websocket-serializable actuator name/type schema."""
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Required(_CONF_ACTUATOR_TYPE): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[_ACTUATOR_RELAY, _ACTUATOR_DIMMER],
                    translation_key="actuator_type",
                )
            ),
        }
    )


def _ute_discovery_schema() -> vol.Schema:
    """Return the simple Ubiwizz name/EURID/output form."""
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Required(_CONF_QR_CODE): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Required(CONF_CHANNEL, default="0"): _ubiwizz_output_selector(),
        }
    )


def _ute_discovery_confirm_schema() -> vol.Schema:
    """Require acknowledgement that the listener is armed before physical PRESS."""
    return vol.Schema(
        {
            vol.Required(_CONF_UTE_READY): selector.BooleanSelector(),
        }
    )


def _radio_probe_confirm_schema() -> vol.Schema:
    """Require acknowledgement before a passive, targeted radio capture."""
    return vol.Schema(
        {
            vol.Required(_CONF_UTE_READY): selector.BooleanSelector(),
        }
    )


def _pairing_failure_schema() -> vol.Schema:
    """Return the websocket-serializable timeout action schema."""
    return vol.Schema(
        {
            vol.Required(_CONF_FAILURE_ACTION): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        _FAILURE_RETRY,
                        _FAILURE_KEEP,
                        _FAILURE_DELETE,
                    ],
                    translation_key="pairing_failure_action",
                )
            )
        }
    )


def _ubiwizz_repeater_schema() -> vol.Schema:
    """Return a diagnostic-only request form with no radio command option."""
    return vol.Schema(
        {
            vol.Required(_CONF_UBIWIZZ_REPEATER_EEP): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": eep, "label": eep}
                        for eep in UBIWIZZ_REPEATER_CANDIDATE_EEPS
                    ]
                )
            ),
            vol.Required(_CONF_UBIWIZZ_REPEATER_LEVEL): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": str(level), "label": str(level)}
                        for level in UBIWIZZ_REPEATER_LEVELS
                    ]
                )
            ),
        }
    )


def _declare_profile_schema(choices: dict[str, str]) -> vol.Schema:
    """Return the websocket-serializable chooser of a device without a profile."""
    return vol.Schema(
        {
            vol.Required("device"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": value, "label": label}
                        for value, label in choices.items()
                    ]
                )
            )
        }
    )


def _declare_profile_eep_schema(
    default: str = "", recipes: tuple[Any, ...] = ()
) -> vol.Schema:
    """Return the profile form: a product picker plus the manual EEP fallback.

    Picking a product is exactly as strong an assertion as typing its EEP by
    hand -- both end up recorded with ``eep_source: manual`` -- it only saves
    looking the EEP up. Selecting the custom option (the default) keeps
    today's behavior unchanged.
    """
    schema: dict[Any, Any] = {}
    if recipes:
        schema[vol.Required(_CONF_CATALOG_PRODUCT, default=_CATALOG_CUSTOM)] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": _CATALOG_CUSTOM, "label": "Custom (type the EEP)"},
                        *(
                            {"value": recipe.recipe_id, "label": recipe.display_name}
                            for recipe in recipes
                        ),
                    ]
                )
            )
        )
    schema[vol.Required(_CONF_MANUAL_EEP, default=default)] = selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
    )
    return vol.Schema(schema)


def _availability_schema(settings: AvailabilitySettings | None = None) -> vol.Schema:
    """Return the silence-detection settings form, pre-filled with the current values."""
    current = settings if settings is not None else availability_settings({})
    schema: dict[Any, Any] = {
        vol.Required(CONF_ENABLED, default=current.enabled): selector.BooleanSelector()
    }
    for category in CATEGORIES:
        schema[
            vol.Required(minutes_key(category), default=current.minutes[category])
        ] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                max=MAX_MINUTES,
                step=1,
                unit_of_measurement="min",
                mode=selector.NumberSelectorMode.BOX,
            )
        )
    return vol.Schema(schema)


def _commission_existing_schema(choices: dict[str, str]) -> vol.Schema:
    """Return the websocket-serializable existing-device chooser."""
    return vol.Schema(
        {
            vol.Required("device"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": value, "label": label}
                        for value, label in choices.items()
                    ]
                )
            )
        }
    )


def _commission_existing_confirmation_schema() -> vol.Schema:
    """Require a deliberate D2 relay/profile assertion from the operator."""
    return vol.Schema({vol.Required(_CONF_CONFIRM_RELAY_D2, default=False): bool})


def _has_exact_radio_d2_proof(device: dict[str, Any]) -> bool:
    """Return whether the selected row already has exact bound D2 evidence."""
    metadata = device.get(CONF_RADIO_METADATA)
    device_id = device.get("id")
    return (
        isinstance(metadata, dict)
        and isinstance(device_id, list)
        and isinstance(metadata.get("sender_id"), list)
        and metadata.get("sender_id") == device_id
        and metadata.get("eep") == _D2_RELAY_EEP
        and metadata.get("eep_source") == "radio_declared"
        and metadata.get("evidence") == Evidence.EXACT.value
    )


def _metadata_can_be_assisted_d2(metadata: object) -> bool:
    """Reject persisted radio/product claims incompatible with manual D2.

    A missing migration metadata object is intentionally *not* a proof, but it
    is safe to identify physically and then ask for an explicit manual relay
    assertion. A contradictory observed/radio/product profile is never
    repaired by that assertion.
    """
    if metadata is None:
        return True
    if not isinstance(metadata, dict) or metadata.get("manufacturer_conflict"):
        return False
    eep = metadata.get("eep")
    source = metadata.get("eep_source")
    if eep is not None and eep != _D2_RELAY_EEP:
        return False
    if source in ("radio_declared", "observed"):
        return (
            source == "radio_declared"
            and eep == _D2_RELAY_EEP
            and metadata.get("evidence") == Evidence.EXACT.value
        )
    # A persisted EEP without provenance cannot be treated as evidence.
    return source in (None, "manual", "product_declared")


def _is_eligible_existing_d2_relay(device: dict[str, Any]) -> bool:
    """Return whether a UI default switch may enter assisted D2 verification.

    Selection alone proves nothing. The flow binds the physical QR/ID to this
    exact row and, absent exact radio evidence, requires an explicit manual
    D2-01-12 relay assertion before sending any D2 packet.
    """
    channel = device.get("channel")
    metadata = device.get(CONF_RADIO_METADATA)
    return (
        device.get("platform") == "switch"
        and device.get("switch_type") == "default"
        and isinstance(channel, int)
        and not isinstance(channel, bool)
        and channel in (0, 1)
        and _metadata_can_be_assisted_d2(metadata)
        and (
            not isinstance(metadata, dict)
            or metadata.get("eep_source") not in ("radio_declared", "observed")
            or _has_exact_radio_d2_proof(device)
        )
    )


def _commissioning_identity_conflicts_with_existing(
    device: dict[str, Any], commissioning: CommissioningIdentity
) -> bool:
    """Return whether QR/typed identity contradicts existing safe evidence."""
    metadata = device.get(CONF_RADIO_METADATA)
    if metadata is None:
        return False
    if not isinstance(metadata, dict) or metadata.get("manufacturer_conflict"):
        return True
    if metadata.get("sender_id") not in (None, list(commissioning.sender_id)):
        return True
    if not _metadata_can_be_assisted_d2(metadata):
        return True

    # The label must not overwrite prior Product ID/manufacturer evidence. A
    # typed four-byte ID has no Product ID claim to compare, but still binds the
    # actual radio sender exactly above.
    if commissioning.product_id is None:
        return False
    previous_product = metadata.get("product_id")
    if previous_product is not None and previous_product != commissioning.product_id:
        return True
    previous_manufacturer = metadata.get("manufacturer_id")
    if (
        previous_manufacturer is not None
        and previous_manufacturer != commissioning.manufacturer_id
    ):
        return True
    label_profile = safe_metadata(commissioning=commissioning).get("eep")
    return label_profile is not None and label_profile != _D2_RELAY_EEP


def _is_exact_ute_row(device: dict[str, Any]) -> bool:
    """Return whether a default switch carries a UTE radio proof made here.

    Ubiwizz UBID1507C modules and NodOn ASP-2-1-x0 plugs both announce
    manufacturer ``0x046``; the EEP must be one the association answers.
    """
    metadata = device.get(CONF_RADIO_METADATA)
    return (
        device.get("platform") == "switch"
        and device.get("switch_type") == "default"
        and isinstance(metadata, dict)
        and metadata.get("sender_id") == device.get("id")
        and metadata.get("evidence") == Evidence.EXACT.value
        and metadata.get("eep_source") == "radio_declared"
        and metadata.get("eep") in UTE_ASSOCIATION_EEPS
        and metadata.get("manufacturer_id") == NODON_MANUFACTURER_ID
        and not metadata.get("product_id")
        and not metadata.get("product_reference")
    )


class EnOceanOptionsFlow(OptionsFlow):
    """Add or remove EnOcean devices entirely from the UI."""

    def __init__(self) -> None:
        """Initialize flow-local state for the current session."""
        self._captured_id: list[int] | None = None
        self._radio_metadata: dict[str, Any] | None = None
        self._window_started_at: float | None = None
        self._learn_task: asyncio.Task[None] | None = None
        self._window_opened_at: datetime | None = None
        self._window_packets_at_start: int | None = None
        self._learn_summary: dict[str, str] | None = None
        self._pending_platform: str | None = None
        self._pending_name: str | None = None
        self._pending_manual_eep: str = ""
        self._manage_index: int | None = None
        self._pairing_actuator_type: str | None = None
        self._pairing_device: dict[str, Any] | None = None
        self._pairing_existing = False
        self._pairing_existing_raw: dict[str, Any] | None = None
        self._pairing_commissioning_identity: CommissioningIdentity | None = None
        self._pairing_manual_relay_confirmed = False
        self._pairing_task: asyncio.Task[None] | None = None
        self._pairing_outcome: str | None = None
        self._pairing_status_event: asyncio.Event | None = None
        self._pairing_command_accepted = False
        self._pairing_response_token: object | None = None
        self._pairing_unsubscribe = None
        self._ute_discovery_name: str | None = None
        self._ute_discovery_existing_name: str | None = None
        self._ute_discovery_converting = False
        self._ute_discovery_retrying = False
        self._ute_discovery_verify_task: asyncio.Task[None] | None = None
        self._ute_discovery_eep: str | None = None
        self._ute_discovery_channel: int | None = None
        self._ute_discovery_target_id: list[int] | None = None
        self._ute_discovery_ready = False
        self._ute_discovery_generation = 0
        self._ute_discovery_task: asyncio.Task[None] | None = None
        self._ute_discovery_complete: asyncio.Event | None = None
        self._ute_discovery_outcome: str | None = None
        self._ute_discovery_device: dict[str, Any] | None = None
        self._ute_discovery_response_token: object | None = None
        self._ute_discovery_queued = False
        self._ute_discovery_written = False
        self._ute_discovery_response_accepted: bool | None = None
        self._radio_probe_target_id: list[int] | None = None
        self._radio_probe_task: asyncio.Task[None] | None = None
        self._radio_probe_result: str | None = None
        self._ubiwizz_repeater_request: UbiwizzRepeaterDiagnosticRequest | None = None
        self._plug_target: D201Target | None = None
        self._yaml_import_result: dict[str, int] | None = None

    def _pending_yaml_rows(self) -> list[dict[str, Any]]:
        """Return tracked YAML rows whose entity identity is not in options."""
        rows, _non_importable, _invalid = yaml_inventory(self.hass)
        existing = {
            (row["platform"], _unique_id_for(row))
            for row in valid_ui_devices(stored_ui_rows(self.config_entry.options))
        }
        return [
            row
            for row in rows
            if (row["platform"], _unique_id_for(row)) not in existing
        ]

    def _radio_placeholders(self) -> dict[str, str]:
        """Return the captured ID plus the translated radio-card placeholders."""
        placeholders = {
            "captured_id": to_hex_string(self._captured_id),
            **flow_placeholders(self._radio_metadata),
        }
        inbox = get_device_inbox(self.hass)
        observation = (
            inbox.get(combine_hex(self._captured_id))
            if inbox is not None and self._captured_id
            else None
        )
        placeholders.update(
            {
                "radio_last_seen": observation.last_seen.isoformat()
                if observation
                else UNKNOWN_PLACEHOLDER,
                "radio_rssi": str(observation.last_rssi_dbm)
                if observation and observation.last_rssi_dbm is not None
                else UNKNOWN_PLACEHOLDER,
                "radio_repeater": str(observation.last_repeater_count)
                if observation and observation.last_repeater_count is not None
                else UNKNOWN_PLACEHOLDER,
            }
        )
        return placeholders

    @callback
    def async_remove(self) -> None:
        """Stop this flow's learn window and pairing loop when discarded.

        Ownership-scoped: a window started by the learn *service* is left
        running, so discarding the UI flow can never silently eat the next
        physical press meant for a service consumer.
        """
        get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
        self._cancel_ute_discovery_session()
        self._stop_pairing_loop()

    async def async_step_init(self, user_input=None):
        """Show the short main menu: add, repair, remove, settings."""
        menu_options = list(_MAIN_MENU)
        if self._pending_yaml_rows():
            menu_options.append("import_yaml")
        return self.async_show_menu(
            step_id="init",
            menu_options=menu_options,
        )

    async def async_step_add_device(self, user_input=None):
        """List the ways to add a device, the radio-silent ones first."""
        return self.async_show_menu(
            step_id="add_device",
            menu_options=list(_ADD_DEVICE_MENU),
        )

    async def async_step_troubleshoot(self, user_input=None):
        """List what helps when a configured device misbehaves."""
        return self.async_show_menu(
            step_id="troubleshoot",
            menu_options=list(_TROUBLESHOOT_MENU),
        )

    async def async_step_preferences(self, user_input=None):
        """List the integration-wide settings."""
        return self.async_show_menu(
            step_id="preferences",
            menu_options=list(_PREFERENCES_MENU),
        )

    async def async_step_actuators(self, user_input=None):
        """Edit the D2-01 actuator settings; every one of them is opt-in.

        * Start-up state query, off by default: every D2-01 actuator channel
          (``switch`` rows with ``switch_type: default``) is asked once for its
          status after each start-up or reload, one query at a time; saving
          reloads the entry and therefore runs the first pass.
        * Command feedback check, off by default.
        * Measurement read period in minutes, 0 (disabled) by default: the
          measurements of the metering actuators are read every that many
          minutes, and once about three seconds after each ON/OFF command
          sent to one of them (``d2_01.py``).

        Nothing else transmits on its own. The rows are never touched.
        """
        options = self.config_entry.options
        rows = valid_ui_devices(stored_ui_rows(options))
        if user_input is not None:
            # The form always submits the period; a caller that leaves it out
            # keeps the stored one.
            minutes = _exact_int(
                user_input.get(
                    CONF_D2_01_MEASUREMENT_POLL_MINUTES,
                    measurement_poll_minutes(options),
                )
            )
            if minutes is not None and 0 <= minutes <= MEASUREMENT_POLL_MAX_MINUTES:
                updated_options = dict(options)
                updated_options[CONF_D2_01_QUERY_ON_START] = (
                    user_input.get(CONF_D2_01_QUERY_ON_START) is True
                )
                updated_options[CONF_D2_01_FEEDBACK_CHECK] = (
                    user_input.get(CONF_D2_01_FEEDBACK_CHECK) is True
                )
                updated_options[CONF_D2_01_MEASUREMENT_POLL_MINUTES] = minutes
                return self.async_create_entry(title="", data=updated_options)
        return self.async_show_form(
            step_id="actuators",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_D2_01_QUERY_ON_START,
                        default=options.get(CONF_D2_01_QUERY_ON_START) is True,
                    ): selector.BooleanSelector(),
                    vol.Required(
                        CONF_D2_01_FEEDBACK_CHECK,
                        default=options.get(CONF_D2_01_FEEDBACK_CHECK) is True,
                    ): selector.BooleanSelector(),
                    vol.Required(
                        CONF_D2_01_MEASUREMENT_POLL_MINUTES,
                        default=measurement_poll_minutes(options),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=MEASUREMENT_POLL_MAX_MINUTES,
                            step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
            errors=(
                {}
                if user_input is None
                else {CONF_D2_01_MEASUREMENT_POLL_MINUTES: "invalid_exact_integer"}
            ),
            description_placeholders={
                "count": str(len(d2_01_targets(rows))),
                "metering_count": str(len(d2_01_measurement_targets(rows))),
            },
        )

    def _plug_targets(self) -> dict[str, D201Target]:
        """Return the plugs that support CMD 0x2, keyed by sender and channel."""
        rows = valid_ui_devices(stored_ui_rows(self.config_entry.options))
        return {
            f"{target.sender:08X}-{target.channel}": target
            for target in local_settings_targets(rows)
        }

    async def async_step_plug_settings(self, user_input=None):
        """Pick the NodOn plug whose local settings will be rewritten."""
        targets = self._plug_targets()
        if not targets:
            return self.async_abort(reason="no_plug_settings_devices")
        if user_input is not None:
            self._plug_target = targets.get(user_input.get("device"))
            if self._plug_target is None:
                return self.async_abort(reason="device_form_missing")
            return await self.async_step_plug_settings_form()
        return self.async_show_form(
            step_id="plug_settings",
            data_schema=vol.Schema(
                {
                    vol.Required("device"): vol.In(
                        {
                            key: f"{target.name} ({to_hex_string(target.dev_id)})"
                            for key, target in targets.items()
                        }
                    )
                }
            ),
        )

    async def async_step_plug_settings_form(self, user_input=None):
        """Send every local setting in one CMD 0x2, chosen field by field.

        Nothing is pre-filled: the current values are unknown, and a field
        shown with a value would read as the plug's own. The step ends on an
        abort, so no option is written and the entry is not reloaded.
        """
        target = self._plug_target
        if target is None or target not in self._plug_targets().values():
            return self.async_abort(reason="device_form_missing")
        submitted = user_input or {}
        errors: dict[str, str] = {}
        if user_input is not None:
            for key, choices in _PLUG_CHOICES.items():
                if submitted.get(key) not in choices:
                    errors[key] = "plug_setting_required"
            if submitted.get(_PLUG_CONFIRM) is not True:
                errors[_PLUG_CONFIRM] = "plug_overwrite_unconfirmed"
            if not errors:
                return await self._async_send_plug_settings(target, submitted)
        schema: dict[Any, Any] = {}
        for key, choices in _PLUG_CHOICES.items():
            # Only what the operator just chose comes back after an error.
            chosen = submitted.get(key)
            marker = (
                vol.Required(key, default=chosen)
                if chosen in choices
                else vol.Required(key)
            )
            schema[marker] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(choices), translation_key=f"plug_{key}"
                )
            )
        schema[vol.Required(_PLUG_CONFIRM, default=False)] = selector.BooleanSelector()
        return self.async_show_form(
            step_id="plug_settings_form",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={"name": target.name},
        )

    async def _async_send_plug_settings(
        self, target: D201Target, values: dict[str, Any]
    ):
        """Transmit the confirmed settings once and say what was proven."""
        gateway = get_gateway(self.hass)
        if gateway is None or not getattr(gateway, "available", False):
            outcome = "rejected"
        else:
            outcome = await get_d2_01_runner(
                self.hass, self.config_entry.entry_id, gateway
            ).async_set_local(
                target,
                D201LocalSettings(
                    taught_in_devices=values[_PLUG_TAUGHT_IN] == "enabled",
                    local_control=values[_PLUG_LOCAL_CONTROL] == "enabled",
                    night_indication=values[_PLUG_STATUS_LED] == "night",
                    power_failure_detection=values[_PLUG_POWER_FAILURE] == "enabled",
                    default_state=values[_PLUG_DEFAULT_STATE],
                ),
            )
        self._plug_target = None
        return self.async_abort(
            reason=f"plug_settings_{outcome}",
            description_placeholders={"name": target.name},
        )

    async def async_step_simulation(self, user_input=None):
        """Enable admin-only receive-chain simulations, off by default."""
        if user_input is None:
            return self.async_show_form(
                step_id="simulation",
                data_schema=vol.Schema(
                    {
                        vol.Required(
                            CONF_ALLOW_SIMULATION,
                            default=self.config_entry.options.get(CONF_ALLOW_SIMULATION)
                            is True,
                        ): selector.BooleanSelector()
                    }
                ),
            )
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_ALLOW_SIMULATION] = (
            user_input.get(CONF_ALLOW_SIMULATION) is True
        )
        return self.async_create_entry(title="", data=updated_options)

    def _undeclared_rows(self) -> dict[int, dict[str, Any]]:
        """Return the valid rows whose profile is unknown or only asserted."""
        rows: dict[int, dict[str, Any]] = {}
        raw_devices = stored_ui_rows(self.config_entry.options)
        if not isinstance(raw_devices, list):
            return rows
        for index, raw in enumerate(raw_devices):
            valid = valid_ui_devices([raw])
            if valid and not metadata_declares_eep(valid[0].get(CONF_RADIO_METADATA)):
                rows[index] = valid[0]
        return rows

    async def async_step_declare_profile(self, user_input=None):
        """Pick an existing device whose profile is still unknown or manual.

        Declaring a profile is an operator assertion recorded as such; it adds
        decoders and companion entities but never changes the identity of the
        entity the row already created.
        """
        rows = self._undeclared_rows()
        if not rows:
            return self.async_abort(reason="no_undeclared_devices")
        choices = {
            str(index): (
                f"{device['name']} ({device['platform']}, "
                f"{to_hex_string(device['id'])})"
            )
            for index, device in rows.items()
        }
        if user_input is None:
            return self.async_show_form(
                step_id="declare_profile", data_schema=_declare_profile_schema(choices)
            )
        try:
            self._manage_index = int(user_input["device"])
        except (KeyError, TypeError, ValueError):
            return self.async_abort(reason="device_form_missing")
        if self._manage_index not in rows:
            return self.async_abort(reason="device_form_missing")
        return await self.async_step_declare_profile_eep()

    async def async_step_declare_profile_eep(self, user_input=None):
        """Record a manual EEP on the selected row, identity preserved."""
        index = self._manage_index
        rows = self._undeclared_rows()
        if index is None or index not in rows:
            return self.async_abort(reason="device_form_missing")
        device = rows[index]
        recipes = recipes_for_platform(device["platform"])
        placeholders = {
            "name": device["name"],
            "platform": device["platform"],
            "captured_id": to_hex_string(device["id"]),
        }

        def show(errors: dict[str, str] | None = None, default: str = ""):
            return self.async_show_form(
                step_id="declare_profile_eep",
                data_schema=_declare_profile_eep_schema(default, recipes),
                description_placeholders=placeholders,
                errors=errors or {},
            )

        if user_input is None:
            return show()
        chosen_recipe = user_input.get(_CONF_CATALOG_PRODUCT)
        if chosen_recipe and chosen_recipe != _CATALOG_CUSTOM:
            recipe = get_product_recipe(chosen_recipe)
            submitted = recipe.eep if recipe else None
        else:
            submitted = user_input.get(_CONF_MANUAL_EEP)
        eep = parse_manual_eep(submitted)
        if eep is None:
            return show(
                {_CONF_MANUAL_EEP: "invalid_eep"},
                submitted if isinstance(submitted, str) else "",
            )
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        # A profile that would re-create the row as a different entity class
        # is a new device, not a declaration on this one; new companion
        # identities must be free (shared with the subentry reconfigure flow).
        updated_raw, errors = declare_profile_on_row(
            raw_devices[index],
            device,
            eep,
            other_rows=[
                existing
                for position, raw in enumerate(raw_devices)
                if position != index
                for existing in valid_ui_devices([raw])
            ],
            registry_lookup=er.async_get(self.hass).async_get_entity_id,
        )
        if updated_raw is None:
            return show(errors, eep)
        raw_devices[index] = updated_raw
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = raw_devices
        return self.async_create_entry(title="", data=updated_options)

    async def async_step_settings(self, user_input=None):
        """Edit silence detection: enabled flag and one timeout per category.

        Nothing here touches the device rows or any radio; saving reloads the
        entry so every entity picks up its timeout.
        """
        current = availability_settings(self.config_entry.options)
        if user_input is None:
            return self.async_show_form(
                step_id="settings", data_schema=_availability_schema(current)
            )
        candidate = {CONF_ENABLED: user_input.get(CONF_ENABLED) is True}
        for category in CATEGORIES:
            minutes = _exact_int(user_input.get(minutes_key(category)))
            if minutes is None or not 0 <= minutes <= MAX_MINUTES:
                return self.async_show_form(
                    step_id="settings",
                    data_schema=_availability_schema(current),
                    errors={minutes_key(category): "invalid_exact_integer"},
                )
            candidate[minutes_key(category)] = minutes
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_AVAILABILITY] = candidate
        return self.async_create_entry(title="", data=updated_options)

    def _show_ute_discovery_form(self, errors: dict[str, str] | None = None):
        """Show the explicit Ubiwizz/output form without inferring a product."""
        return self.async_show_form(
            step_id="ute_discover",
            data_schema=_ute_discovery_schema(),
            errors=errors or {},
        )

    async def async_step_ute_discover(self, user_input=None):
        """Arm a bounded, targeted UTE listener before the physical PRESS action."""
        if user_input is None:
            return self._show_ute_discovery_form()

        channel = _ubiwizz_output_channel(user_input.get(CONF_CHANNEL))
        target_id = _parse_commissioning_code(user_input.get(_CONF_QR_CODE))
        if channel not in UBID1507C.output_channels:
            return self._show_ute_discovery_form(
                errors={CONF_CHANNEL: "invalid_channel"}
            )
        if target_id is None:
            return self._show_ute_discovery_form(
                errors={_CONF_QR_CODE: "invalid_ute_target"}
            )
        if self._ute_discovery_identity_is_occupied(target_id, channel):
            return self.async_abort(reason="ute_discovery_collision")

        self._ute_discovery_name = user_input[CONF_NAME]
        conversion = self._ute_discovery_convertible_row(target_id, channel)
        self._ute_discovery_existing_name = (
            conversion["name"] if conversion is not None else None
        )
        self._ute_discovery_converting = conversion is not None
        self._ute_discovery_retrying = conversion is not None and _is_exact_ute_row(
            conversion
        )
        self._ute_discovery_verify_task = None
        self._ute_discovery_eep = None
        self._ute_discovery_channel = channel
        self._ute_discovery_target_id = target_id
        self._ute_discovery_ready = False
        self._ute_discovery_outcome = None
        self._ute_discovery_device = None
        self._ute_discovery_response_token = object()
        self._ute_discovery_queued = False
        self._ute_discovery_written = False
        self._ute_discovery_response_accepted = None
        self._ute_discovery_complete = asyncio.Event()
        self._ute_discovery_task = None
        self._ute_discovery_generation += 1

        if conversion is not None:
            # Existing rows require a dedicated consent gate before arming.
            if self._ute_discovery_retrying:
                return await self.async_step_ute_discover_retry_confirm()
            return await self.async_step_ute_discover_convert_confirm()
        # Every path shows the association-toggle warning before arming.
        return await self.async_step_ute_discover_confirm()

    async def async_step_ute_discover_convert_confirm(self, user_input=None):
        """Explain and require consent before converting one unproven switch row."""
        if self._ute_discovery_existing_name is None:
            return self.async_abort(reason="ute_discovery_collision")
        if user_input is None or user_input.get(_CONF_UTE_READY) is not True:
            return self.async_show_form(
                step_id="ute_discover_convert_confirm",
                data_schema=_ute_discovery_confirm_schema(),
                description_placeholders={"name": self._ute_discovery_existing_name},
                errors=(
                    {} if user_input is None else {_CONF_UTE_READY: "ute_not_ready"}
                ),
            )
        return await self._async_arm_ute_discovery()

    async def async_step_ute_discover_retry_confirm(self, user_input=None):
        """Consent explicitly to the association toggle on an exact UTE row."""
        if (
            not self._ute_discovery_retrying
            or self._ute_discovery_existing_name is None
        ):
            return self.async_abort(reason="ute_discovery_collision")
        if user_input is None or user_input.get(_CONF_UTE_READY) is not True:
            return self.async_show_form(
                step_id="ute_discover_retry_confirm",
                data_schema=_ute_discovery_confirm_schema(),
                description_placeholders={"name": self._ute_discovery_existing_name},
                errors=(
                    {} if user_input is None else {_CONF_UTE_READY: "ute_not_ready"}
                ),
            )
        return await self._async_arm_ute_discovery()

    async def _async_arm_ute_discovery(self):
        """Arm the one-request listener only after the applicable consent."""
        manager = get_learn_manager(self.hass)
        if not manager.start_ute(
            timeout=UTE_DISCOVERY_LISTEN_TIMEOUT,
            owner=_FLOW_OWNER,
            packet_callback=self._ute_request_received,
        ):
            return self.async_abort(reason="learn_in_progress")
        self._ute_discovery_ready = True
        return await self.async_step_ute_discover_progress()

    async def async_step_ute_discover_confirm(self, user_input=None):
        """Confirm the listener is armed, then ask the operator to start PRESS."""
        if user_input is None:
            return self.async_show_form(
                step_id="ute_discover_confirm",
                data_schema=_ute_discovery_confirm_schema(),
            )
        if user_input.get(_CONF_UTE_READY) is not True:
            return self.async_show_form(
                step_id="ute_discover_confirm",
                data_schema=_ute_discovery_confirm_schema(),
                errors={_CONF_UTE_READY: "ute_not_ready"},
            )
        self._ute_discovery_ready = True
        return await self._async_arm_ute_discovery()

    async def async_step_ute_discover_progress(self, user_input=None):
        """Wait for a matching inbound CMD0 and its bounded CMD1 response."""
        if (
            self._ute_discovery_name is None
            or self._ute_discovery_channel not in UBID1507C.output_channels
            or self._ute_discovery_target_id is None
            or not self._ute_discovery_ready
            or self._ute_discovery_complete is None
        ):
            return self.async_abort(reason="ute_discovery_not_ready")
        task = self._ute_discovery_task
        if task is None:
            generation = self._ute_discovery_generation
            task = self.hass.async_create_task(
                self._async_wait_for_ute_result(
                    generation, self._ute_discovery_complete
                ),
                "EnOcean targeted UTE association",
            )
            self._ute_discovery_task = task
        if not task.done():
            return self.async_show_progress(
                step_id="ute_discover_progress",
                progress_action="waiting_for_ute_request",
                progress_task=task,
                description_placeholders={"timeout": str(UTE_DISCOVERY_LISTEN_TIMEOUT)},
            )
        if self._ute_discovery_outcome == "transport_accepted":
            return self.async_show_progress_done(next_step_id="ute_discover_verify")
        return self.async_show_progress_done(next_step_id="ute_discover_result")

    async def async_step_ute_discover_verify(self, user_input=None):
        """Show the application-level proof as its own progress screen.

        The first progress task ends once the UTE response transport finished.
        Verification runs in a second task so the frontend really switches to
        the "do not press PRESS again" text before the first query is sent.
        """
        task = self._ute_discovery_verify_task
        if task is None:
            if (
                self._ute_discovery_outcome != "transport_accepted"
                or self._ute_discovery_device is None
            ):
                return self.async_abort(reason="ute_discovery_not_ready")
            generation = self._ute_discovery_generation
            task = self.hass.async_create_task(
                self._async_verify_ute_association(generation),
                "EnOcean UTE application proof",
            )
            self._ute_discovery_verify_task = task
        if not task.done():
            return self.async_show_progress(
                step_id="ute_discover_verify",
                progress_action="verifying_ute_association",
                progress_task=task,
                description_placeholders={
                    "timeout": str(
                        round(
                            UTE_DISCOVERY_VERIFY_INTERVAL
                            * (UTE_DISCOVERY_VERIFY_ATTEMPTS - 1)
                            + 5
                        )
                    )
                },
            )
        return self.async_show_progress_done(next_step_id="ute_discover_result")

    async def _async_wait_for_ute_result(
        self, generation: int, complete: asyncio.Event
    ) -> None:
        """Wait for the listener window, then for the queued response's transport.

        ``_ute_request_received`` closes the listener *before* it queues the
        directed response, so this task wakes up while the dongle has not yet
        reported the physical write or the ESP3 result: both arrive later, on
        the event loop, from the serial worker. A window that closed without
        any queued response (expiry, unmatched traffic) is the only
        ``no_request`` case; a queued response is awaited up to
        ``UTE_DISCOVERY_TIMEOUT``.
        """
        manager = get_learn_manager(self.hass)
        await manager.wait()
        if generation != self._ute_discovery_generation:
            return
        if self._ute_discovery_outcome is None and not self._ute_discovery_queued:
            self._complete_ute_discovery(generation, "no_request")
            return
        try:
            await asyncio.wait_for(complete.wait(), timeout=UTE_DISCOVERY_TIMEOUT)
        except TimeoutError:
            self._complete_ute_discovery(
                generation,
                "timeout" if self._ute_discovery_written else "write_unconfirmed",
            )
            return

    async def _async_verify_ute_association(self, generation: int) -> None:
        """Require D2 CMD4 application proof before exposing a writable row.

        Only read-only CMD3 status queries are sent. Four attempts at 0/10/20/30
        seconds cover the observed 30-second local-association interval without
        an unbounded loop or any relay command.
        """
        device = self._ute_discovery_device
        if device is None:
            self._complete_ute_discovery(generation, "unconfirmed")
            return
        target = D201Target(
            dev_id=tuple(device["id"]),
            channel=device["channel"],
            name=device["name"],
            eep=device.get(CONF_RADIO_METADATA, {}).get("eep"),
        )
        runner = get_d2_01_runner(
            self.hass, self.config_entry.entry_id, self.config_entry.runtime_data
        )
        for attempt in range(UTE_DISCOVERY_VERIFY_ATTEMPTS):
            if generation != self._ute_discovery_generation:
                return
            if attempt:
                await asyncio.sleep(UTE_DISCOVERY_VERIFY_INTERVAL)
                if generation != self._ute_discovery_generation:
                    return
            report = await runner.async_run([target], reason="UTE association proof")
            if report.answered == 1:
                self._complete_ute_discovery(generation, "success")
                return
        self._complete_ute_discovery(generation, "unconfirmed")

    @callback
    def _ute_request_received(self, packet: Any) -> None:
        """Answer exactly one valid, fresh UTE CMD0 during this explicit session."""
        target_id = self._ute_discovery_target_id
        channel = self._ute_discovery_channel
        generation = self._ute_discovery_generation
        token = self._ute_discovery_response_token
        if (
            token is None
            or self._ute_discovery_outcome is not None
            or not isinstance(packet, UTETeachInPacket)
            or target_id is None
            or channel is None
        ):
            return
        rejected = _ute_request_rejection(packet, target_id=target_id, channel=channel)
        if rejected is not None:
            # Named so a field capture can be read against the filter: the
            # sender never appears, every other request field does. The
            # listener stays armed, as it always did for these checks.
            _log_ute_request(
                "UTE request ignored during association, failing check: %s",
                packet,
                channel,
                rejected,
            )
            return
        received = getattr(packet, "received", None)
        if not isinstance(received, datetime) or datetime.now(
            UTC
        ) - received > timedelta(milliseconds=500):
            _log_ute_request(
                "UTE request not answered, failing check: %s",
                packet,
                channel,
                _UTE_CHECK_FRESHNESS,
            )
            get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
            self._complete_ute_discovery(generation, "deadline_missed")
            return
        gateway = self.config_entry.runtime_data
        sender_id = get_gateway_base_id(gateway)
        if sender_id is None:
            _log_ute_request(
                "UTE request not answered: the dongle Base ID is unavailable",
                packet,
                channel,
            )
            get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
            self._complete_ute_discovery(generation, "base_id_unavailable")
            return
        radio = extract_radio_identity(packet)
        device = self._ute_discovery_device_from_target(radio)
        if device is None or self._options_with_ute_discovery_device(device) is None:
            # A D2-01 TYPE outside UTE_ASSOCIATION_EEPS ends the session here
            # without a radio answer, as before 2.19: a profile alone is never
            # taken for a known product.
            _log_ute_request(
                "UTE request not answered, failing check: %s",
                packet,
                channel,
                _UTE_CHECK_EEP
                if radio is None or radio.eep not in UTE_ASSOCIATION_EEPS
                else "row identity",
            )
            get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
            self._complete_ute_discovery(generation, "collision")
            return
        _log_ute_request("UTE request accepted for output %s", packet, channel, channel)
        # Stop before transmitting: this session answers only this matched request.
        get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
        self._ute_discovery_device = device
        response = packet.create_response_packet(sender_id)
        queued = gateway.send(
            response,
            response_callback=lambda accepted: self._ute_discovery_transport_received(
                generation, token, accepted
            ),
            written_callback=lambda: self._ute_discovery_packet_written(
                generation, token
            ),
        )
        if queued:
            self._ute_discovery_queued = True
        else:
            self._complete_ute_discovery(generation, "queue_rejected")

    def _ute_discovery_device_from_target(
        self, radio: RadioIdentity | None
    ) -> dict[str, Any] | None:
        """Build the switch row only from the matching radio-declared UTE request."""
        target_id = self._ute_discovery_target_id
        channel = self._ute_discovery_channel
        if (
            radio is None
            or channel not in UBID1507C.output_channels
            or list(radio.sender_id) != target_id
            or radio.eep not in UTE_ASSOCIATION_EEPS
            or radio.manufacturer_id != NODON_MANUFACTURER_ID
            or radio.channel not in _ute_accepted_db5(radio.eep, channel)
        ):
            return None
        metadata = safe_metadata(radio=radio)
        try:
            return UI_DEVICE_SCHEMA(
                {
                    "id": target_id,
                    "platform": "switch",
                    "name": self._ute_discovery_name,
                    "channel": channel,
                    "switch_type": "default",
                    CONF_RADIO_METADATA: metadata,
                }
            )
        except vol.Invalid:
            return None

    @callback
    def _ute_discovery_packet_written(self, generation: int, token: object) -> None:
        """Record the exact UTE CMD1 physical USB300 write."""
        if (
            generation != self._ute_discovery_generation
            or token is not self._ute_discovery_response_token
            or self._ute_discovery_outcome is not None
            or not self._ute_discovery_queued
        ):
            return
        self._ute_discovery_written = True
        self._complete_ute_discovery_if_confirmed(generation)

    @callback
    def _ute_discovery_transport_received(
        self, generation: int, token: object, accepted: bool
    ) -> None:
        """Record the ESP3 transport result for the one response packet."""
        if (
            generation != self._ute_discovery_generation
            or token is not self._ute_discovery_response_token
            or self._ute_discovery_outcome is not None
            or not self._ute_discovery_queued
        ):
            return
        self._ute_discovery_response_accepted = accepted is True
        self._complete_ute_discovery_if_confirmed(generation)

    @callback
    def _complete_ute_discovery_if_confirmed(self, generation: int) -> None:
        if (
            not self._ute_discovery_queued
            or not self._ute_discovery_written
            or self._ute_discovery_response_accepted is None
        ):
            return
        self._complete_ute_discovery(
            generation,
            "transport_accepted"
            if self._ute_discovery_response_accepted
            else "transport_rejected",
        )

    @callback
    def _complete_ute_discovery(self, generation: int, outcome: str) -> None:
        if generation != self._ute_discovery_generation or (
            self._ute_discovery_outcome is not None
            and self._ute_discovery_outcome != "transport_accepted"
        ):
            return
        self._ute_discovery_outcome = outcome
        self._ute_discovery_response_token = None
        if self._ute_discovery_complete is not None:
            self._ute_discovery_complete.set()

    @callback
    def _cancel_ute_discovery_session(self) -> None:
        get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)
        self._ute_discovery_generation += 1
        self._ute_discovery_response_token = None
        for task in (self._ute_discovery_task, self._ute_discovery_verify_task):
            if task is not None and not task.done():
                task.cancel()
        if self._ute_discovery_complete is not None:
            self._ute_discovery_complete.set()

    async def async_step_ute_discover_result(self, user_input=None):
        """Persist only after a matching request and completed UTE response transport."""
        if self._ute_discovery_outcome == "success" and self._ute_discovery_device:
            updated_options = self._options_with_ute_discovery_device(
                self._ute_discovery_device
            )
            if updated_options is not None:
                return self.async_create_entry(title="", data=updated_options)
            self._ute_discovery_outcome = "collision"
        return self.async_abort(
            reason={
                "no_request": "ute_discovery_no_request",
                "deadline_missed": "ute_discovery_deadline_missed",
                "timeout": "ute_discovery_timeout",
                "write_unconfirmed": "ute_discovery_write_unconfirmed",
                "queue_rejected": "ute_discovery_queue_rejected",
                "base_id_unavailable": "ute_discovery_base_id_unavailable",
                "transport_rejected": "ute_discovery_transport_rejected",
                "unconfirmed": "ute_discovery_unconfirmed",
                "collision": "ute_discovery_collision",
            }.get(self._ute_discovery_outcome or "", "ute_discovery_failed")
        )

    async def async_step_radio_probe(self, user_input=None):
        """Passively capture one valid radio telegram from a named module.

        This path never creates a device, queues a radio packet, or changes
        options. It exists to distinguish an unexpected radio protocol from a
        receiver that sees no complete telegram at all.
        """
        if user_input is None:
            return self.async_show_form(
                step_id="radio_probe", data_schema=_qr_code_schema()
            )
        target_id = _parse_commissioning_code(user_input.get(_CONF_QR_CODE))
        if target_id is None:
            return self.async_show_form(
                step_id="radio_probe",
                data_schema=_qr_code_schema(),
                errors={_CONF_QR_CODE: "invalid_ute_target"},
            )
        self._radio_probe_target_id = target_id
        self._radio_probe_result = None
        self._radio_probe_task = None
        if not get_learn_manager(self.hass).start_ute(
            timeout=LEARN_TIMEOUT_DEFAULT,
            owner=_FLOW_OWNER,
            packet_callback=self._radio_probe_packet_received,
        ):
            return self.async_abort(reason="learn_in_progress")
        return await self.async_step_radio_probe_confirm()

    async def async_step_radio_probe_confirm(self, user_input=None):
        """Confirm a passive receiver probe is armed before the physical action."""
        if user_input is None:
            return self.async_show_form(
                step_id="radio_probe_confirm",
                data_schema=_radio_probe_confirm_schema(),
            )
        if user_input.get(_CONF_UTE_READY) is not True:
            return self.async_show_form(
                step_id="radio_probe_confirm",
                data_schema=_radio_probe_confirm_schema(),
                errors={_CONF_UTE_READY: "ute_not_ready"},
            )
        return await self.async_step_radio_probe_progress()

    async def async_step_radio_probe_progress(self, user_input=None):
        """Wait for one parsed packet from the target without transmitting."""
        if self._radio_probe_target_id is None:
            return self.async_abort(reason="radio_probe_not_ready")
        task = self._radio_probe_task
        if task is None:
            task = self.hass.async_create_task(
                get_learn_manager(self.hass).wait(), "EnOcean passive radio probe"
            )
            self._radio_probe_task = task
        if not task.done():
            return self.async_show_progress(
                step_id="radio_probe_progress",
                progress_action="waiting_for_radio_probe",
                progress_task=task,
                description_placeholders={"timeout": str(LEARN_TIMEOUT_DEFAULT)},
            )
        return self.async_show_progress_done(next_step_id="radio_probe_result")

    @callback
    def _radio_probe_packet_received(self, packet: Any) -> None:
        """Classify a parsed target telegram without retaining its payload."""
        identity = extract_radio_identity(packet)
        if identity is None or list(identity.sender_id) != self._radio_probe_target_id:
            return
        self._radio_probe_result = (
            "ute" if isinstance(packet, UTETeachInPacket) else "other"
        )
        get_learn_manager(self.hass).stop(owner=_FLOW_OWNER)

    async def async_step_radio_probe_result(self, user_input=None):
        """End the passive probe with a bounded, non-sensitive observation."""
        return self.async_abort(
            reason={
                "ute": "radio_probe_target_ute",
                "other": "radio_probe_target_other",
            }.get(self._radio_probe_result or "", "radio_probe_no_target_packet")
        )

    async def async_step_ubiwizz_repeater(self, user_input=None):
        """Collect a repeater diagnostic request without sending or persisting it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            request = parse_ubiwizz_repeater_request(
                user_input.get(_CONF_UBIWIZZ_REPEATER_EEP),
                user_input.get(_CONF_UBIWIZZ_REPEATER_LEVEL),
            )
            if request is not None:
                self._ubiwizz_repeater_request = request
                return await self.async_step_ubiwizz_repeater_blocked()
            errors["base"] = "invalid_ubiwizz_repeater"
        return self.async_show_form(
            step_id="ubiwizz_repeater",
            data_schema=_ubiwizz_repeater_schema(),
            errors=errors,
        )

    async def async_step_ubiwizz_repeater_blocked(self, user_input=None):
        """Enforce the explicit no-radio, no-mutation repeater boundary."""
        request = self._ubiwizz_repeater_request
        if request is None:
            return self.async_abort(reason="ubiwizz_repeater_request_missing")
        if user_input is not None:
            return self.async_create_entry(
                title="", data=dict(self.config_entry.options)
            )
        return self.async_show_form(
            step_id="ubiwizz_repeater_blocked",
            data_schema=vol.Schema({}),
            description_placeholders={
                "eep": request.eep,
                "level": str(request.requested_level),
            },
        )

    async def async_step_import_yaml(self, user_input=None):
        """Confirm and import YAML identities into config-entry options."""
        pending = self._pending_yaml_rows()
        if not pending:
            return self.async_abort(reason="no_yaml_devices_to_import")
        rows, non_importable, invalid = yaml_inventory(self.hass)
        if user_input is None:
            counts = {
                "binary_sensors": sum(
                    row["platform"] == "binary_sensor" for row in pending
                ),
                "switches": sum(row["platform"] == "switch" for row in pending),
                "non_importable": sum(non_importable.values()),
                "invalid": invalid,
            }
            return self.async_show_form(
                step_id="import_yaml",
                data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
                description_placeholders={
                    key: str(value) for key, value in counts.items()
                },
            )
        if not user_input["confirm"]:
            return self.async_abort(reason="yaml_import_cancelled")

        # Read the options here, with no await before the write below, so a
        # concurrent flow (learn, pairing) can neither be clobbered nor clobber
        # this import. Malformed hand-edited rows are carried over untouched.
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        identities = {
            (row["platform"], _unique_id_for(row))
            for row in valid_ui_devices(raw_devices)
        }
        imported = 0
        skipped = 0
        for row in rows:
            identity = (row["platform"], _unique_id_for(row))
            if identity in identities:
                skipped += 1
                continue
            # Already validated by UI_DEVICE_SCHEMA when it was tracked, so the
            # whole batch is appended or nothing is: no partial import.
            raw_devices.append(row)
            identities.add(identity)
            imported += 1
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = raw_devices
        self.hass.config_entries.async_update_entry(
            self.config_entry, options=updated_options
        )
        self._yaml_import_result = {"imported": imported, "skipped": skipped}
        return await self.async_step_import_yaml_success()

    async def async_step_import_yaml_success(self, user_input=None):
        """Show migration results and the required YAML removal sequence."""
        if self._yaml_import_result is None:
            return self.async_abort(reason="no_yaml_devices_to_import")
        if user_input is not None:
            return self.async_create_entry(
                title="", data=dict(self.config_entry.options)
            )
        return self.async_show_form(
            step_id="import_yaml_success",
            data_schema=vol.Schema({}),
            description_placeholders={
                key: str(value) for key, value in self._yaml_import_result.items()
            },
        )

    async def async_step_pair_actuator(self, user_input=None):
        """Identify an actuator from its QR label or strict typed radio ID."""
        errors = {}
        if user_input is not None:
            if parsed := parse_commissioning_identity(user_input.get(_CONF_QR_CODE)):
                self._captured_id = list(parsed.sender_id)
                self._radio_metadata = reconcile_commissioning_metadata(
                    parsed, get_learn_manager(self.hass).captured_metadata
                )
                return await self.async_step_pair_actuator_type()
            errors[_CONF_QR_CODE] = "invalid_qr_code"
        return self.async_show_form(
            step_id="pair_actuator",
            data_schema=_qr_code_schema(),
            errors=errors,
        )

    async def async_step_pair_actuator_type(self, user_input=None):
        """Collect the friendly name and supported actuator family."""
        if self._captured_id is None:
            return self.async_abort(reason="device_form_missing")
        if user_input is not None:
            self._pending_name = user_input[CONF_NAME]
            self._pairing_actuator_type = user_input[_CONF_ACTUATOR_TYPE]
            return await self.async_step_pair_actuator_details()
        return self.async_show_form(
            step_id="pair_actuator_type",
            data_schema=_pair_actuator_type_schema(),
            description_placeholders=self._radio_placeholders(),
        )

    def _pair_actuator_details_schema(self) -> vol.Schema:
        """Build the serializable details schema for the chosen actuator."""
        if self._pairing_actuator_type == _ACTUATOR_RELAY:
            return vol.Schema(
                {vol.Required(CONF_CHANNEL, default="0"): _ubiwizz_output_selector()}
            )
        return vol.Schema(
            {
                vol.Required(CONF_SENDER_ID): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Optional(CONF_CHANNEL, default=0): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=31,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )

    def _show_pair_actuator_details(self, errors: dict[str, str] | None = None):
        """Render the pairing details form."""
        return self.async_show_form(
            step_id="pair_actuator_details",
            data_schema=self._pair_actuator_details_schema(),
            description_placeholders={
                "captured_id": to_hex_string(self._captured_id),
                "name": self._pending_name or "",
            },
            errors=errors or {},
        )

    async def async_step_pair_actuator_details(self, user_input=None):
        """Validate the actuator; relays remain flow-local until radio proof."""
        if (
            self._captured_id is None
            or self._pending_name is None
            or self._pairing_actuator_type not in (_ACTUATOR_RELAY, _ACTUATOR_DIMMER)
        ):
            return self.async_abort(reason="device_form_missing")
        if user_input is None:
            return self._show_pair_actuator_details()

        if self._pairing_actuator_type == _ACTUATOR_RELAY:
            valid_channels = UBID1507C.output_channels
        else:
            valid_channels = tuple(range(32))
        channel = (
            _ubiwizz_output_channel(user_input.get(CONF_CHANNEL))
            if self._pairing_actuator_type == _ACTUATOR_RELAY
            else _exact_int(user_input.get(CONF_CHANNEL, 0))
        )
        if channel is None or channel not in valid_channels:
            return self._show_pair_actuator_details(
                errors={CONF_CHANNEL: "invalid_channel"}
            )

        sender_id = None
        platform = "switch"
        switch_type = "default"
        if self._pairing_actuator_type == _ACTUATOR_DIMMER:
            platform = "light"
            switch_type = None
            sender_id = _parse_sender_id(user_input.get(CONF_SENDER_ID))
            if sender_id is None:
                return self._show_pair_actuator_details(
                    errors={CONF_SENDER_ID: "invalid_sender_id"}
                )

        try:
            device = UI_DEVICE_SCHEMA(
                {
                    "id": self._captured_id,
                    "platform": platform,
                    "name": self._pending_name,
                    "channel": channel,
                    CONF_ACTUATOR_PROFILE: (
                        UBID1507C.profile_id
                        if self._pairing_actuator_type == _ACTUATOR_RELAY
                        else None
                    ),
                    "switch_type": switch_type,
                    "sender_id": sender_id,
                    CONF_RADIO_METADATA: self._radio_metadata,
                }
            )
        except vol.Invalid:
            return self._show_pair_actuator_details(
                errors={"base": "invalid_device_details"}
            )

        if self._options_with_added_device(device) is None:
            return self._show_pair_actuator_details(errors={"base": "unique_id_exists"})
        self._pairing_device = device
        self._pairing_existing = False
        # The legacy 4BS path needs its entity-backed teach-in service. Relay D2
        # commissioning intentionally stays flow-local and entry-reload-free.
        if self._pairing_actuator_type == _ACTUATOR_DIMMER:
            updated_options = self._options_with_added_device(device)
            if updated_options is None:
                return self._show_pair_actuator_details(
                    errors={"base": "unique_id_exists"}
                )
            self.hass.config_entries.async_update_entry(
                self.config_entry, options=updated_options
            )
        return await self.async_step_pair_actuator_instructions()

    def _current_existing_commissioning_row(
        self,
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Return only the exact raw row selected before physical identification.

        The options flow must not redirect a scan to a same-unique-id replacement
        made by a concurrent flow. Equality here is deliberately stricter than
        entity identity: any options mutation makes the run fail closed.
        """
        if (
            not self._pairing_existing
            or self._pairing_device is None
            or self._pairing_existing_raw is None
        ):
            return None
        selected_identity = _unique_id_for(self._pairing_device)
        raw_devices = stored_ui_rows(self.config_entry.options)
        if not isinstance(raw_devices, list):
            return None
        for raw in raw_devices:
            valid = valid_ui_devices([raw])
            if (
                valid
                and _is_eligible_existing_d2_relay(valid[0])
                and _unique_id_for(valid[0]) == selected_identity
                and raw == self._pairing_existing_raw
            ):
                return valid[0], raw
        return None

    def _show_commission_existing_identity(self, errors: dict[str, str] | None = None):
        """Ask for the physical QR/ID after a single existing row was selected."""
        device = self._pairing_device
        if device is None:
            return self.async_abort(reason="commissioning_device_disappeared")
        return self.async_show_form(
            step_id="commission_existing_identity",
            data_schema=_qr_code_schema(),
            description_placeholders={
                "selected_id": to_hex_string(device["id"]),
                "channel": str(device["channel"]),
            },
            errors=errors or {},
        )

    async def async_step_commission_existing(self, user_input=None):
        """Select an existing candidate; physical identity is bound next."""
        choices: dict[str, str] = {}
        raw_devices = stored_ui_rows(self.config_entry.options)
        if not isinstance(raw_devices, list):
            return self.async_abort(reason="no_commissionable_devices")
        for raw in raw_devices:
            valid = valid_ui_devices([raw])
            if not valid or not _is_eligible_existing_d2_relay(valid[0]):
                continue
            device = valid[0]
            choices[_unique_id_for(device)] = (
                f"{device['name']} ({to_hex_string(device['id'])}, "
                f"channel {device['channel']})"
            )
        if not choices:
            return self.async_abort(reason="no_commissionable_devices")
        if user_input is None:
            return self.async_show_form(
                step_id="commission_existing",
                data_schema=_commission_existing_schema(choices),
            )
        try:
            selected_identity = user_input["device"]
            device, raw = next(
                (valid[0], raw)
                for raw in raw_devices
                if (valid := valid_ui_devices([raw]))
                and _is_eligible_existing_d2_relay(valid[0])
                and _unique_id_for(valid[0]) == selected_identity
            )
        except (KeyError, StopIteration, TypeError):
            return self.async_abort(reason="no_commissionable_devices")
        self._pairing_device = device
        self._pairing_existing_raw = copy.deepcopy(raw)
        self._pairing_commissioning_identity = None
        self._pairing_manual_relay_confirmed = False
        self._pairing_actuator_type = _ACTUATOR_RELAY
        self._pairing_existing = True
        return self._show_commission_existing_identity()

    async def async_step_commission_existing_identity(self, user_input=None):
        """Bind a scanned/typed physical ID to the selected options row."""
        current = self._current_existing_commissioning_row()
        if current is None:
            return self.async_abort(reason="commissioning_device_disappeared")
        device, _raw = current
        if user_input is None:
            return self._show_commission_existing_identity()
        commissioning = parse_commissioning_identity(user_input.get(_CONF_QR_CODE))
        if commissioning is None:
            return self._show_commission_existing_identity(
                errors={_CONF_QR_CODE: "invalid_qr_code"}
            )
        if list(commissioning.sender_id) != device["id"]:
            return self._show_commission_existing_identity(
                errors={_CONF_QR_CODE: "commissioning_identity_mismatch"}
            )
        if _commissioning_identity_conflicts_with_existing(device, commissioning):
            return self._show_commission_existing_identity(
                errors={_CONF_QR_CODE: "commissioning_identity_conflict"}
            )
        self._pairing_commissioning_identity = commissioning
        if _has_exact_radio_d2_proof(device):
            return await self.async_step_pair_actuator_instructions()
        return await self.async_step_commission_existing_confirm()

    async def async_step_commission_existing_confirm(self, user_input=None):
        """Require a manual D2 relay/profile assertion when radio proof is absent."""
        current = self._current_existing_commissioning_row()
        if current is None or self._pairing_commissioning_identity is None:
            return self.async_abort(reason="commissioning_device_disappeared")
        if _has_exact_radio_d2_proof(current[0]):
            return self.async_abort(reason="commissioning_relay_unconfirmed")
        if user_input is None:
            return self.async_show_form(
                step_id="commission_existing_confirm",
                data_schema=_commission_existing_confirmation_schema(),
                description_placeholders={
                    "selected_id": to_hex_string(current[0]["id"]),
                    "channel": str(current[0]["channel"]),
                },
            )
        if user_input.get(_CONF_CONFIRM_RELAY_D2) is not True:
            return self.async_abort(reason="commissioning_relay_unconfirmed")
        self._pairing_manual_relay_confirmed = True
        return await self.async_step_pair_actuator_instructions()

    async def async_step_pair_actuator_instructions(self, user_input=None):
        """Tell the user how to put the actuator into pairing mode."""
        if self._pairing_device is None:
            return self.async_abort(reason="device_form_missing")
        # A NodOn ASP-2-1-x0 plug is associated through its own UTE request
        # (``ute_discover``, see docs/nodon-asp-pairing.md), not through this
        # repeated-command relay wizard written for the Ubiwizz UBID1507C.
        metadata = self._pairing_device.get(CONF_RADIO_METADATA) or {}
        if self._pairing_actuator_type == _ACTUATOR_RELAY and is_nodon_asp_eep(
            metadata.get("eep")
        ):
            return self.async_abort(reason="commissioning_asp_not_supported")
        if user_input is not None:
            return await self.async_step_pair_actuator_progress()
        return self.async_show_form(
            step_id="pair_actuator_instructions",
            data_schema=vol.Schema({}),
            description_placeholders={
                "timeout": str(round(PAIRING_TIMEOUT)),
                "software_channel": str(self._pairing_device.get("channel", 0)),
                "hardware_channel": str(self._pairing_device.get("channel", 0) + 1),
            },
        )

    async def async_step_pair_actuator_progress(self, user_input=None):
        """Drive the bounded pairing loop and advance when it completes."""
        if self._pairing_device is None:
            return self.async_abort(reason="device_form_missing")
        if self._pairing_task is None:
            self._pairing_outcome = None
            self._pairing_task = self.hass.async_create_task(
                self._run_pairing_loop(),
                "EnOcean guided actuator pairing",
            )
            return self.async_show_progress(
                step_id="pair_actuator_progress",
                progress_action="pairing_actuator",
                progress_task=self._pairing_task,
                description_placeholders={
                    "timeout": str(round(PAIRING_TIMEOUT)),
                },
            )
        if not self._pairing_task.done():
            return self.async_show_progress(
                step_id="pair_actuator_progress",
                progress_action="pairing_actuator",
                progress_task=self._pairing_task,
                description_placeholders={
                    "timeout": str(round(PAIRING_TIMEOUT)),
                },
            )
        if self._pairing_outcome == "success" and (
            not self._pairing_existing or self._pairing_device_still_persisted()
        ):
            next_step = (
                "pair_relay_success"
                if self._pairing_actuator_type == _ACTUATOR_RELAY
                else "pair_dimmer_success"
            )
        else:
            # A success whose device vanished meanwhile (concurrent delete) is
            # reported as a failure, never as a stale success (review P2-02).
            next_step = "pair_actuator_failure"
        return self.async_show_progress_done(next_step_id=next_step)

    async def _run_pairing_loop(self) -> None:
        """Toggle/send teach-in until confirmed, completed, or timed out."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + PAIRING_TIMEOUT
        try:
            if self._pairing_actuator_type == _ACTUATOR_RELAY:
                self._pairing_status_event = asyncio.Event()

                @callback
                def _status_received(packet) -> None:
                    if self._is_matching_pairing_status(packet):
                        self._pairing_status_event.set()

                self._pairing_unsubscribe = async_dispatcher_connect(
                    self.hass, SIGNAL_RECEIVE_MESSAGE, _status_received
                )
                await self._run_relay_pairing(deadline)
            else:
                await self._run_dimmer_pairing(deadline)
        finally:
            if self._pairing_unsubscribe is not None:
                self._pairing_unsubscribe()
                self._pairing_unsubscribe = None
            self._pairing_status_event = None

    async def _run_relay_pairing(self, deadline: float) -> None:
        """Send directed D2 ON and require ESP3 OK before matching feedback."""
        while self._pairing_status_event is not None:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                self._pairing_outcome = "timeout"
                return
            response = asyncio.get_running_loop().create_future()
            response_token = object()
            self._pairing_response_token = response_token

            @callback
            def _response_received(
                ok: bool, token=response_token, future=response
            ) -> None:
                if self._pairing_response_token is token and not future.done():
                    self._pairing_command_accepted = ok
                    future.set_result(ok)

            device = self._pairing_device
            if device is None:
                self._pairing_outcome = "timeout"
                return
            gateway = self.config_entry.runtime_data
            sender_id = get_gateway_base_id(gateway)
            if sender_id is None:
                # An ERP1 VLD frame carries its sender in DATA. Never emit a
                # placeholder or actuator EURID when this dongle's Base ID has
                # not finished resolving.
                self._pairing_outcome = "base_id_unavailable"
                return
            packet = ESP3Packet(
                PACKET.RADIO_ERP1,
                data=[RORG.VLD, 0x01, device["channel"], 100, *sender_id, 0],
                optional=build_radio_optional(device["id"]),
            )
            queued = bool(gateway and gateway.send(packet, _response_received))
            if not queued:
                await asyncio.sleep(min(PAIRING_RELAY_INTERVAL, remaining))
                continue
            try:
                accepted = await asyncio.wait_for(
                    response,
                    timeout=min(PAIRING_RELAY_INTERVAL, remaining),
                )
            except TimeoutError:
                self._pairing_response_token = None
                continue
            if not accepted:
                remaining = deadline - asyncio.get_running_loop().time()
                await asyncio.sleep(min(PAIRING_RELAY_INTERVAL, max(remaining, 0.0)))
                continue
            # Statuses received before this exact command's OK callback were
            # ignored. Only a later matching ON status can set this event.
            self._pairing_command_accepted = True
            remaining = deadline - asyncio.get_running_loop().time()
            try:
                await asyncio.wait_for(
                    self._pairing_status_event.wait(),
                    timeout=min(PAIRING_RELAY_INTERVAL, max(remaining, 0.0)),
                )
            except TimeoutError:
                self._pairing_command_accepted = False
                continue
            self._pairing_outcome = "success"
            return

    @callback
    def _is_matching_pairing_status(self, packet) -> bool:
        """Return whether a packet confirms this relay, ignoring malformed data."""
        if (
            self._pairing_status_event is None
            or self._pairing_device is None
            or not getattr(self, "_pairing_command_accepted", False)
            or getattr(packet, "sender_int", None)
            != combine_hex(self._pairing_device["id"])
        ):
            return False
        if not is_matching_d2_01_feedback(
            getattr(packet, "data", []),
            self._pairing_device["channel"],
            output_value=100,
        ):
            return False
        # Review finding P2-02: a concurrent options flow may have deleted the
        # device while we wait; a stale success must never be reported.
        return not self._pairing_existing or self._pairing_device_still_persisted()

    def _pairing_device_still_persisted(self) -> bool:
        """Return whether the pairing device identity is still in the options."""
        if self._pairing_device is None:
            return False
        if self._pairing_existing:
            return self._current_existing_commissioning_row() is not None
        unique_id = _unique_id_for(self._pairing_device)
        devices = stored_ui_rows(self.config_entry.options)
        return any(
            valid
            and valid[0]["platform"] == self._pairing_device["platform"]
            and _unique_id_for(valid[0]) == unique_id
            for raw in devices
            if (valid := valid_ui_devices([raw]))
        )

    def _options_after_existing_commissioning(self) -> dict[str, Any] | None:
        """Return success options, changing only justified manual proof metadata.

        Exact radio-declared D2 proof remains byte-for-byte unchanged. For a
        migration row with no such proof, the only allowed final mutation is a
        bounded manual D2-01-12 assertion after the directed ESP3-OK-plus-status
        proof. The scanned raw label itself is never retained.
        """
        current = self._current_existing_commissioning_row()
        if current is None:
            return None
        device, raw = current
        if _has_exact_radio_d2_proof(device):
            return dict(self.config_entry.options)
        existing_metadata = device.get(CONF_RADIO_METADATA)
        # A prior manual/product D2 assertion is already bounded evidence. The
        # physical scan/check may make the commissioning causal, but must not
        # rewrite its product proof into a different provenance class.
        if (
            isinstance(existing_metadata, dict)
            and existing_metadata.get("eep") == _D2_RELAY_EEP
        ):
            return dict(self.config_entry.options)
        if (
            self._pairing_outcome != "success"
            or not self._pairing_manual_relay_confirmed
            or self._pairing_commissioning_identity is None
        ):
            return None
        metadata = safe_metadata(
            commissioning=self._pairing_commissioning_identity,
            manual_eep=_D2_RELAY_EEP,
        )
        if isinstance(existing_metadata, dict):
            # A typed ID proves the physical sender but says nothing about an
            # already persisted Product ID. Preserve that independent evidence
            # instead of silently dropping it while recording the manual EEP.
            for field in ("product_id", "manufacturer_id", "product_reference"):
                if field in existing_metadata:
                    metadata[field] = existing_metadata[field]
        updated_raw = dict(raw)
        updated_raw[CONF_RADIO_METADATA] = metadata
        try:
            UI_DEVICE_SCHEMA(updated_raw)
        except vol.Invalid:
            return None
        raw_devices = stored_ui_rows(self.config_entry.options)
        if not isinstance(raw_devices, list):
            return None
        updated_devices = list(raw_devices)
        try:
            index = raw_devices.index(raw)
        except ValueError:
            return None
        updated_devices[index] = updated_raw
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = updated_devices
        return updated_options

    async def _run_dimmer_pairing(self, deadline: float) -> None:
        """Send the existing A5-38-08 entity service a bounded number of times."""
        sent = 0
        while sent < PAIRING_DIMMER_ATTEMPTS:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                self._pairing_outcome = "timeout"
                return
            try:
                accepted = await asyncio.wait_for(
                    self._async_call_pairing_service(DOMAIN, SERVICE_SEND_TEACH_IN),
                    timeout=remaining,
                )
            except TimeoutError:
                self._pairing_outcome = "timeout"
                return
            if accepted:
                sent += 1
                if sent >= PAIRING_DIMMER_ATTEMPTS:
                    self._pairing_outcome = "success"
                    return
            await asyncio.sleep(min(PAIRING_DIMMER_INTERVAL, max(remaining, 0.0)))
        self._pairing_outcome = "success"

    async def _async_call_pairing_service(self, domain: str, service: str) -> bool:
        """Call an existing entity command after resolving its registry row."""
        device = self._pairing_device
        if device is None:
            return False
        entity_id = er.async_get(self.hass).async_get_entity_id(
            device["platform"], DOMAIN, _unique_id_for(device)
        )
        if entity_id is None:
            return False
        try:
            await self.hass.services.async_call(
                domain,
                service,
                {CONF_ENTITY_ID: entity_id},
                blocking=True,
            )
        except HomeAssistantError:
            return False
        return True

    def _finish_pairing(self, *, associated: bool = False):
        """Finalize exactly once, preserving or adding the exact current row.

        ``associated`` is true only after the relay answered the wizard's
        commands: a new relay whose D2-01 TYPE reports measurements on query
        then gets its power/energy sensor row with it. A row kept after a
        timeout is unproven and gets no sensor row.
        """
        if self._pairing_existing:
            updated_options = self._options_after_existing_commissioning()
            if updated_options is None:
                return self.async_abort(reason="commissioning_device_disappeared")
            return self.async_create_entry(title="", data=updated_options)
        if self._pairing_actuator_type == _ACTUATOR_RELAY:
            updated = self._options_with_added_device(
                self._pairing_device, with_measurement=associated
            )
            if updated is None:
                return self.async_abort(reason="unique_id_exists")
            return self.async_create_entry(title="", data=updated)
        return self.async_create_entry(title="", data=dict(self.config_entry.options))

    async def async_step_pair_relay_success(self, user_input=None):
        """Report confirmed D2-01 relay feedback."""
        if user_input is not None:
            return self._finish_pairing(associated=True)
        return self.async_show_form(
            step_id="pair_relay_success", data_schema=vol.Schema({})
        )

    async def async_step_pair_dimmer_success(self, user_input=None):
        """Report sent teach-in telegrams without claiming radio confirmation."""
        if user_input is not None:
            return self._finish_pairing()
        return self.async_show_form(
            step_id="pair_dimmer_success",
            data_schema=vol.Schema({}),
            description_placeholders={
                "attempts": str(PAIRING_DIMMER_ATTEMPTS),
            },
        )

    async def async_step_pair_actuator_failure(self, user_input=None):
        """Offer retry, keep, or deletion after the pairing timeout."""
        if self._pairing_device is None:
            return self.async_abort(reason="device_form_missing")
        if user_input is None:
            return self.async_show_form(
                step_id="pair_actuator_failure",
                data_schema=_pairing_failure_schema(),
            )

        action = user_input.get(_CONF_FAILURE_ACTION) if user_input else None
        if action not in (_FAILURE_RETRY, _FAILURE_KEEP, _FAILURE_DELETE):
            return self.async_show_form(
                step_id="pair_actuator_failure",
                data_schema=_pairing_failure_schema(),
            )
        if action == _FAILURE_RETRY:
            self._reset_pairing_run()
            return await self.async_step_pair_actuator_instructions()
        if self._pairing_existing:
            # An existing row is never written after an unproven timeout,
            # including its flow-local manual relay assertion.
            return self.async_create_entry(
                title="", data=dict(self.config_entry.options)
            )
        if action == _FAILURE_KEEP:
            return self._finish_pairing()
        if self._pairing_actuator_type == _ACTUATOR_RELAY:
            return self.async_create_entry(
                title="", data=dict(self.config_entry.options)
            )
        updated_options, error = self._options_without_pairing_device()
        if error is not None:
            return self.async_abort(reason=error)
        return self.async_create_entry(title="", data=updated_options)

    @callback
    def _stop_pairing_loop(self) -> None:
        """Cancel the pairing task and remove its dispatcher listener."""
        if self._pairing_task is not None and not self._pairing_task.done():
            self._pairing_task.cancel()
        if self._pairing_unsubscribe is not None:
            self._pairing_unsubscribe()
            self._pairing_unsubscribe = None
        self._pairing_status_event = None
        self._pairing_command_accepted = False
        self._pairing_response_token = None

    def _reset_pairing_run(self) -> None:
        """Reset completed run state before a retry."""
        self._stop_pairing_loop()
        self._pairing_task = None
        self._pairing_outcome = None
        self._pairing_command_accepted = False

    async def async_step_qr_code(self, user_input=None):
        """Capture an EnOcean ID from a commissioning QR payload or typed ID."""
        errors = {}
        if user_input is not None:
            if parsed := parse_commissioning_identity(user_input.get(_CONF_QR_CODE)):
                self._captured_id = list(parsed.sender_id)
                self._radio_metadata = reconcile_commissioning_metadata(
                    parsed, get_learn_manager(self.hass).captured_metadata
                )
                return await self.async_step_device_form()
            errors[_CONF_QR_CODE] = "invalid_qr_code"
        return self.async_show_form(
            step_id="qr_code",
            # Editable default from the admin panel's Adopt button, if any.
            data_schema=_qr_code_schema(pending_adoption_code(self.hass)),
            errors=errors,
        )

    async def async_step_learn(self, user_input=None):
        """Wait for the next unknown EnOcean sender.

        Home Assistant runs this step again whenever the flow is read while
        the progress screen is up; the frontend of 2026.12 reads it right
        after showing it. As long as our own window is still open that is
        answered with the same progress screen. Only a window that really
        closed without a capture is a timeout.
        """
        manager = get_learn_manager(self.hass)
        if manager.capture_is_fresh_for(self._window_started_at):
            self._captured_id = manager.captured
            self._radio_metadata = manager.captured_metadata
            manager.captured = None
            manager.captured_metadata = None
            manager.captured_at = None
            self._window_started_at = None
            self._learn_task = None
            return self.async_show_progress_done(next_step_id="device_form")
        if self._window_started_at is not None:
            task = self._learn_task
            if (
                task is not None
                and manager.is_active
                and manager.window_started_at == self._window_started_at
            ):
                return self._show_learn_progress(task)
            # Our own window expired or was closed without a capture. What
            # the dongle heard meanwhile is summed up now, once: traffic that
            # arrives while the result screen is open does not belong to it.
            self._window_started_at = None
            self._learn_task = None
            self._learn_summary = self._learn_window_summary()
            return self.async_show_progress_done(next_step_id="learn_timeout")
        if not manager.start(LEARN_TIMEOUT_DEFAULT, owner=_FLOW_OWNER):
            return self.async_abort(reason="learn_in_progress")
        self._window_started_at = manager.window_started_at
        self._window_opened_at = datetime.now(UTC)
        self._window_packets_at_start = self._received_radio_packets()
        self._learn_task = self.hass.async_create_task(
            manager.wait(), "EnOcean learn window"
        )
        return self._show_learn_progress(self._learn_task)

    def _show_learn_progress(self, task: asyncio.Task[None]):
        """Return the listening screen bound to the window's own task."""
        return self.async_show_progress(
            step_id="learn",
            progress_action="waiting_for_device",
            progress_task=task,
        )

    async def async_step_learn_timeout(self, user_input=None):
        """Say what was heard while listening, and offer what to do next.

        The window only captures a sender Home Assistant does not know yet, so
        using a device that is already configured ends here. Three screens
        tell the cases apart: a configured device was heard (it is named),
        nothing at all reached the dongle, or messages arrived but none from
        a new device. Read-only: nothing is sent and nothing is saved.
        """
        summary = self._learn_summary or self._learn_window_summary()
        if summary["known"] != UNKNOWN_PLACEHOLDER:
            step_id = "learn_heard_known"
        elif summary["packets"] == "0":
            step_id = "learn_heard_nothing"
        else:
            step_id = "learn_timeout"
        return self.async_show_menu(
            step_id=step_id,
            menu_options=list(_LEARN_TIMEOUT_MENU),
            description_placeholders=summary,
        )

    async def async_step_learn_heard_known(self, user_input=None):
        """Show the result screen again when the flow is read."""
        return await self.async_step_learn_timeout()

    async def async_step_learn_heard_nothing(self, user_input=None):
        """Show the result screen again when the flow is read."""
        return await self.async_step_learn_timeout()

    def _received_radio_packets(self) -> int | None:
        """Return the dongle's received-packet counter, if it can be read."""
        try:
            count = get_gateway(self.hass).received_radio_packets
        except (AttributeError, KeyError, ValueError):
            return None
        return count if isinstance(count, int) and not isinstance(count, bool) else None

    def _learn_window_summary(self) -> dict[str, str]:
        """Describe the radio traffic of the listening window that just ended."""
        opened_at = self._window_opened_at
        before = self._window_packets_at_start
        after = self._received_radio_packets()
        packets = (
            str(max(0, after - before))
            if before is not None and after is not None
            else UNKNOWN_PLACEHOLDER
        )
        names: list[str] = []
        inbox = get_device_inbox(self.hass)
        if inbox is not None and opened_at is not None:
            configured: dict[int, str] = {}
            for row in configured_rows(self.config_entry):
                configured.setdefault(combine_hex(row["id"]), row["name"])
            for sender, observation in inbox.observations():
                name = configured.get(sender)
                if name is not None and observation.last_seen >= opened_at:
                    names.append(name)
        return {
            "timeout": str(LEARN_TIMEOUT_DEFAULT),
            "packets": packets,
            "known": ", ".join(sorted(names)) if names else UNKNOWN_PLACEHOLDER,
        }

    def _declared_generic_eep(self) -> str | None:
        """Return the declared EEP when the generic sensor decoder covers it."""
        return declared_generic_eep(self._radio_metadata)

    def _manual_eep_offered(self) -> bool:
        """Return whether the operator may still assert a profile by hand."""
        return manual_eep_offered(self._radio_metadata)

    def _device_form_schema(self) -> vol.Schema:
        """Build the platform/name form (shared with the subentry flow)."""
        return device_form_schema(
            self._radio_metadata,
            pending_platform=self._pending_platform,
            pending_name=self._pending_name,
            pending_manual_eep=self._pending_manual_eep,
        )

    def _show_device_form(self, errors: dict[str, str] | None = None):
        """Render the platform/name form, pre-filled after a rejected submit."""
        return self.async_show_form(
            step_id="device_form",
            data_schema=self._device_form_schema(),
            description_placeholders=self._radio_placeholders(),
            errors=errors or {},
        )

    async def async_step_device_form(self, user_input=None):
        """Ask for the platform, name and optional manual EEP of the device."""
        if user_input is None:
            return self._show_device_form()
        self._pending_platform = user_input[CONF_PLATFORM]
        self._pending_name = user_input[CONF_NAME]
        # A submission for a device whose profile is already declared cannot
        # carry an assertion, even when the field is forged back into the
        # payload: the declared EEP is simply never reconsidered.
        if not self._manual_eep_offered():
            return await self.async_step_device_details()
        submitted = user_input.get(_CONF_MANUAL_EEP)
        if submitted is None or (isinstance(submitted, str) and not submitted.strip()):
            self._pending_manual_eep = ""
            return await self.async_step_device_details()
        manual_eep = parse_manual_eep(submitted)
        if manual_eep is None:
            self._pending_manual_eep = submitted if isinstance(submitted, str) else ""
            return self._show_device_form(errors={_CONF_MANUAL_EEP: "invalid_eep"})
        self._pending_manual_eep = manual_eep
        self._radio_metadata = apply_manual_eep(self._radio_metadata, manual_eep)
        return await self.async_step_device_details()

    def _suggested_sender_id(self) -> str:
        """Return a free Base ID + offset (1..127) as a default, or "".

        A convenience pre-fill only, never a requirement: the operator can
        still type any sender_id, for instance to re-use the exact ID a
        receiver was already taught by a device this one replaces. Falls
        back to an empty field -- today's behavior -- when the dongle's Base
        ID has not resolved yet or the 127-entry pool is exhausted.
        """
        try:
            base_id = get_gateway_base_id(get_gateway(self.hass))
            options = self.config_entry.options
        except (AttributeError, ValueError):
            # No flow context yet (e.g. a bare schema-shape check): nothing to
            # suggest, same as an unresolved Base ID.
            return ""
        used = used_sender_ids(options.get(CONF_UI_DEVICES, []))
        allocated = allocate_sender_id(base_id, used)
        return to_hex_string(allocated) if allocated is not None else ""

    def _device_details_schema(self, platform: str) -> vol.Schema:
        """Build the platform details form (shared with the subentry flow)."""
        return device_details_schema(
            platform,
            suggested_sender_id=self._suggested_sender_id(),
            declared_eep=self._declared_generic_eep(),
        )

    def _show_details_form(self, platform: str, errors: dict[str, str] | None = None):
        """Render the platform-specific details form."""
        return self.async_show_form(
            step_id="device_details",
            data_schema=self._device_details_schema(platform),
            description_placeholders={
                "captured_id": to_hex_string(self._captured_id),
                "name": self._pending_name or "",
            },
            errors=errors or {},
        )

    async def async_step_device_details(self, user_input=None):
        """Collect platform-specific fields and persist the new device."""
        platform = self._pending_platform
        if platform is None:
            return self.async_abort(reason="device_form_missing")

        if user_input is None:
            return self._show_details_form(platform)

        if self._captured_id is None or self._pending_name is None:
            return self.async_abort(reason="device_form_missing")
        outcome = validate_device_details(
            platform,
            user_input,
            captured_id=self._captured_id,
            name=self._pending_name,
            radio_metadata=self._radio_metadata,
            used_sender_ids=used_sender_ids(stored_ui_rows(self.config_entry.options)),
        )
        if outcome.row is None:
            return self._show_details_form(platform, errors=outcome.errors)
        # A generic EEP picked for a sensor row is a manual assertion the
        # flow keeps, exactly as the radio metadata captured earlier.
        self._radio_metadata = outcome.radio_metadata
        device = outcome.row
        updated_options = self._options_with_added_device(device)
        if updated_options is None:
            return self._show_device_form(errors={"base": "unique_id_exists"})

        return self.async_create_entry(title="", data=updated_options)

    def _ute_discovery_convertible_row(
        self, target_id: list[int], channel: int
    ) -> dict[str, Any] | None:
        """Return the unique unproven or exact-UTE switch row eligible here.

        ``profile_unknown`` means that an observed RPS/1BS sender has not declared
        an EEP; like absent metadata it carries no radio or product proof. Manual
        and profile-unknown rows are convertible. A default switch whose exact
        radio-declared Ubiwizz manufacturer/EEP proof came from UTE is eligible
        for a separately consented retry. Assisted rows, exact rows of another
        origin, ambiguous identities, other platforms and YAML senders are not.
        """
        if combine_hex(target_id) in get_known_ids(self.hass):
            return None
        matches = self._ute_discovery_identity_matches(target_id, channel)
        if len(matches) != 1 or matches[0]["platform"] != "switch":
            return None
        metadata = matches[0].get(CONF_RADIO_METADATA)
        if not metadata:
            return matches[0]
        if metadata.get("product_id") or metadata.get("product_reference"):
            return None
        if metadata.get("evidence") in ("manual", "profile_unknown"):
            return matches[0]
        if _is_exact_ute_row(matches[0]):
            return matches[0]
        return None

    def _ute_discovery_identity_is_occupied(
        self, target_id: list[int], channel: int
    ) -> bool:
        """Reject collisions except one unproven or retryable exact-UTE row."""
        if combine_hex(target_id) in get_known_ids(self.hass):
            return True
        if not self._ute_discovery_identity_matches(target_id, channel):
            return False
        return self._ute_discovery_convertible_row(target_id, channel) is None

    def _ute_discovery_identity_matches(
        self, target_id: list[int], channel: int
    ) -> list[dict[str, Any]]:
        """Return the stored rows standing on the selected output of the target.

        A switch row's own power/energy sensor row (the companion a metering
        plug gets since 2.19.0, and the live hand-added row before it) shares
        its sender and channel by design: it is not a competing identity and
        is left out whenever the switch row is there. Any other platform on
        that output, or a meter row standing alone, still counts.
        """
        matches = [
            row
            for row in valid_ui_devices(stored_ui_rows(self.config_entry.options))
            if row["id"] == target_id and row.get("channel") == channel
        ]
        if any(row["platform"] == "switch" for row in matches):
            matches = [row for row in matches if not is_measurement_row(row)]
        return matches

    def _options_with_ute_discovery_device(
        self, device: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Add, convert an unproven row, or confirm one exact-UTE retry in place.

        The proven row deliberately replaces legacy switch-specific fields:
        ``switch_type`` becomes ``default`` and a historical actuator profile is
        dropped because UTE proves an EEP, not a product. Only the existing name
        survives; sender/channel keep the unique ID and registry identity.
        """
        unique_id = _unique_id_for(device)
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        matching = [
            index
            for index, raw in enumerate(raw_devices)
            if (valid := valid_ui_devices([raw]))
            and valid[0]["platform"] == device["platform"]
            and _unique_id_for(valid[0]) == unique_id
        ]
        if not matching:
            if self._ute_discovery_converting:
                return None
            return self._options_with_added_device(device, with_measurement=True)
        if len(matching) != 1 or not self._ute_discovery_converting:
            return None

        index = matching[0]
        existing = valid_ui_devices([raw_devices[index]])[0]
        if (
            self._ute_discovery_convertible_row(device["id"], device["channel"])
            != existing
        ):
            return None

        # A retry of an already exact UTE row needs no metadata rewrite: the
        # application proof restores confidence while the raw row stays intact.
        if self._ute_discovery_retrying:
            if existing.get(CONF_RADIO_METADATA, {}).get("eep") != device.get(
                CONF_RADIO_METADATA, {}
            ).get("eep"):
                return None
            return dict(self.config_entry.options)

        # The name already exists in HA and must survive the proof upgrade.
        promoted = dict(device)
        promoted["name"] = existing["name"]
        raw_devices[index] = promoted
        raw_devices.extend(
            self._companion_rows_without_collision(
                promoted, valid_ui_devices(raw_devices)
            )
        )
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = raw_devices
        return updated_options

    def _options_with_added_device(
        self, device: dict[str, Any], *, with_measurement: bool = False
    ) -> dict[str, Any] | None:
        """Return options containing a device, or None on identity collision.

        Every entity the row would create is checked against the registry and
        against every entity the stored rows create, so a companion entity
        (energy counter, A5-14-01 supply voltage) can neither be duplicated nor
        silently merged.

        ``with_measurement`` is set by the two association paths (the UTE
        association and the relay pairing wizard): a switch whose D2-01 TYPE
        reports energy or power on query then brings its power/energy sensor
        row along, in the same write. The plain "add a device" forms never do:
        nothing was associated there, and the device's reconfigure form offers
        the same row on demand.
        """
        stored = valid_ui_devices(stored_ui_rows(self.config_entry.options))
        if self._identity_collides(device, stored):
            return None
        rows = [*stored_ui_rows(self.config_entry.options), device]
        if with_measurement:
            rows.extend(
                self._companion_rows_without_collision(device, [*stored, device])
            )
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = rows
        return updated_options

    def _identity_collides(
        self, device: dict[str, Any], stored: list[dict[str, Any]]
    ) -> bool:
        """Return whether any entity the row would create already exists."""
        registry = er.async_get(self.hass)
        stored_identities = {
            identity
            for existing in stored
            for identity in (
                *ui_device_entity_identities(existing),
                *additive_ui_device_entity_identities(existing),
            )
        }
        return any(
            (platform, unique_id) in stored_identities
            or registry.async_get_entity_id(platform, DOMAIN, unique_id) is not None
            for platform, unique_id in (
                *ui_device_entity_identities(device),
                *additive_ui_device_entity_identities(device),
            )
        )

    def _companion_rows_without_collision(
        self, device: dict[str, Any], stored: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Return the measurement row an associated metering actuator brings along.

        A D2-01 TYPE that reports energy or power on query (D2-01-0B, not
        D2-01-0A nor the Ubiwizz D2-01-12) gets its ``powersensor`` row next to
        the switch row, in the same options write: ``ui_devices`` receives
        both, and the update listener builds the device subentry from that
        list, so neither store can hold one row without the other. A companion
        whose entities already exist is left out rather than blocking the
        association.
        """
        companions = []
        registry = er.async_get(self.hass)
        for companion in measurement_companion_rows(device, stored):
            if measurement_row_collides(
                companion, stored, registry, self.config_entry.entry_id
            ):
                LOGGER.warning(
                    "Power/energy sensors of %s already exist; the measurement "
                    "row was not added",
                    device.get("name"),
                )
                continue
            companions.append(companion)
        return companions

    def _options_without_pairing_device(
        self,
    ) -> tuple[dict[str, Any], str | None]:
        """Find this flow's persisted pairing device and use the manage path."""
        device = self._pairing_device
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        if device is None:
            return dict(self.config_entry.options), "no_ui_devices"
        unique_id = _unique_id_for(device)
        index = next(
            (
                index
                for index, raw in enumerate(raw_devices)
                if (valid := valid_ui_devices([raw]))
                and valid[0]["platform"] == device["platform"]
                and _unique_id_for(valid[0]) == unique_id
            ),
            None,
        )
        if index is None:
            return dict(self.config_entry.options), "no_ui_devices"
        return self._options_without_ui_device_at(index)

    def _options_without_ui_device_at(
        self, index: int
    ) -> tuple[dict[str, Any], str | None]:
        """Remove one valid UI device using the protected shared delete path."""
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        if index < 0 or index >= len(raw_devices):
            return dict(self.config_entry.options), "no_ui_devices"
        valid = valid_ui_devices([raw_devices[index]])
        if not valid:
            return dict(self.config_entry.options), "no_ui_devices"
        device = valid[0]
        if combine_hex(device["id"]) in get_known_ids(self.hass):
            return dict(self.config_entry.options), "yaml_managed"

        # Remove every entity this row created, companions included, so no
        # orphaned registry row survives the deletion. The D2-01 refresh
        # button (2.11.0) is keyed by sender and channel like the switch.
        registry = er.async_get(self.hass)
        identities = [
            *ui_device_entity_identities(device),
            *additive_ui_device_entity_identities(device),
            *teach_in_button_identities(device),
        ]
        if device["platform"] == "switch":
            identities.append(
                ("button", d2_01_refresh_unique_id(device["id"], device["channel"]))
            )
        for platform, unique_id in identities:
            entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
            if entity_id is not None:
                registry.async_remove(entity_id)

        raw_devices.pop(index)
        # The radio diagnostics belong to the device, not to the row: they go
        # when the last row of that sender goes.
        if not any(row["id"] == device["id"] for row in valid_ui_devices(raw_devices)):
            for platform, unique_id in (
                *sender_diagnostic_identities(device["id"]),
                ("event", rocker_event_unique_id(device["id"])),
            ):
                entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
                if entity_id is not None:
                    registry.async_remove(entity_id)
        updated_options = dict(self.config_entry.options)
        updated_options[CONF_UI_DEVICES] = raw_devices
        return updated_options, None

    async def async_step_manage(self, user_input=None):
        """List UI devices and let the user pick one to remove."""
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        # Filter hand-edited malformed rows out of the list, but keep mapping
        # choices to their RAW index so deletion always pops the right row.
        choices = {}
        for index, raw in enumerate(raw_devices):
            valid = valid_ui_devices([raw])
            if not valid:
                continue
            device = valid[0]
            choices[str(index)] = (
                f"{device['name']} ({device['platform']}, "
                f"{to_hex_string(device['id'])})"
            )
        if not choices:
            return self.async_abort(reason="no_ui_devices")
        if user_input is not None:
            self._manage_index = int(user_input["device"])
            return await self.async_step_delete_confirm()
        return self.async_show_form(
            step_id="manage",
            data_schema=vol.Schema({vol.Required("device"): vol.In(choices)}),
        )

    async def async_step_delete_confirm(self, user_input=None):
        """Confirm, then remove a UI device from options and the registry.

        Deletion only ever targets the registry rows whose domain, platform and
        unique_id match one of the entities this row created; teach-in re-offers
        the freed EnOcean ID on the next learn window because known ids are
        re-seeded from options.
        """
        raw_devices = list(stored_ui_rows(self.config_entry.options))
        index = self._manage_index
        if index is None or index >= len(raw_devices):
            return self.async_abort(reason="no_ui_devices")
        valid = valid_ui_devices([raw_devices[index]])
        if not valid:
            return self.async_abort(reason="no_ui_devices")
        device = valid[0]

        if user_input is None:
            return self.async_show_form(
                step_id="delete_confirm",
                data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
                description_placeholders={
                    "name": device["name"],
                    "captured_id": to_hex_string(device["id"]),
                    "platform": device["platform"],
                },
            )
        if not user_input["confirm"]:
            return self.async_abort(reason="delete_cancelled")
        updated_options, error = self._options_without_ui_device_at(index)
        if error is not None:
            return self.async_abort(reason=error)
        return self.async_create_entry(title="", data=updated_options)
