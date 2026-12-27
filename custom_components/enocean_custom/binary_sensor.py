"""Binary sensor platform for EnOcean rocker telegrams."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, override

import voluptuous as vol
from homeassistant.components.binary_sensor import (
    DEVICE_CLASSES_SCHEMA,
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.binary_sensor import (
    PLATFORM_SCHEMA as BINARY_SENSOR_PLATFORM_SCHEMA,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_CLASS, CONF_ID, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from .availability import (
    REPAIR_CATEGORIES,
    AvailabilitySettings,
    availability_settings,
    silence_category,
)
from .const import DOMAIN, ISSUE_SMOKE_PROFILE_MISSING
from .d2_14 import decode_d2_14_30
from .device_rows import (
    add_entities_for_group,
    async_connect_subentry_setup,
    rows_by_subentry,
)
from .eep_catalog import EepField, EepProfile, generic_profile
from .enocean_library.protocol.constants import RORG
from .enocean_library.utils import combine_hex
from .entity import EnOceanEntity, EnOceanGatewayEntity, bs4_data_bytes
from .identity import (
    A514_EEP,
    D2_14_30_BINARY_SUFFIXES,
    D2_14_30_EEP,
    GATEWAY_KEY_CONNECTED,
    GENERIC_SENSOR_DEVICE_CLASS,
    PUSH_BUTTON_EEP,
    SINGLE_INPUT_EEP,
    SMOKE_EEP,
    WATER_LEAK_EEP,
    a514_contact_unique_id,
    binary_sensor_unique_id,
    device_names_by_sender,
    generic_field_key,
    row_names_the_device,
    sensor_unique_id,
    single_input_battery_unique_id,
    smoke_battery_low_unique_id,
)
from .learn import register_known_id
from .schema import ENOCEAN_ID
from .yaml_import import track_yaml_device

# Every state change is pushed by the serial worker; nothing here polls.
PARALLEL_UPDATES = 0

DEFAULT_NAME = "EnOcean binary sensor"
EVENT_BUTTON_PRESSED = "button_pressed"

ATTR_ONOFF, ATTR_WHICH, ATTR_REPEATED_TELEGRAM = (
    "OnOff",
    "Which",
    "Repeated telegram",
)

PLATFORM_SCHEMA = BINARY_SENSOR_PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_ID): ENOCEAN_ID,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_DEVICE_CLASS): DEVICE_CLASSES_SCHEMA,
    }
)


def setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Create a YAML-configured rocker sensor."""
    track_yaml_device(hass, "binary_sensor", config)
    device_id: list[int] = config[CONF_ID]
    register_known_id(hass, device_id)
    add_entities(
        [
            EnOceanBinarySensor(
                device_id,
                config[CONF_NAME],
                config.get(CONF_DEVICE_CLASS),
            )
        ]
    )


def _row_entities(rows: list[dict], settings: AvailabilitySettings) -> list[Any]:
    """Build the binary sensors of one group of rows (legacy list or one subentry)."""
    names_by_sender = device_names_by_sender(rows)
    configured: list[Any] = []
    for row in rows:
        if row["platform"] == "sensor":
            entities = _generic_binary_entities(row)
        elif row["platform"] == "binary_sensor":
            entities = _entities_for_row(row)
            if entities and row_names_the_device(row, names_by_sender):
                # Bronze has-entity-name: the primary entity's name becomes
                # the device's own name, the exact string already shown
                # today for a sender with a single row. Companions (battery
                # low, D2-14-30 problem flags...) already use their own
                # translation_key and are left untouched.
                entities[0]._attr_has_entity_name = True
                entities[0]._attr_name = None
        else:
            continue
        category = silence_category(row)
        for entity in entities:
            entity.set_radio_metadata(row.get("radio_metadata")).configure_silence(
                settings.timeout_for(category), repair=category in REPAIR_CATEGORIES
            )
            configured.append(entity)
    return configured


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create rocker sensors stored in the entry options, per device subentry.

    The gateway's connectivity sensor belongs to the main entry and is added
    with the legacy group.
    """
    settings = availability_settings(getattr(entry, "options", {}))

    def build(rows: list[dict]) -> list[Any]:
        return _row_entities(rows, settings)

    groups = dict(rows_by_subentry(entry))
    legacy_rows = groups.pop(None, [])
    legacy = build(legacy_rows)
    gateway = getattr(entry, "runtime_data", None)
    entry_id = getattr(entry, "entry_id", None)
    if gateway is not None and entry_id:
        legacy.append(EnOceanGatewayConnectivity(gateway, entry_id))
    add_entities_for_group(async_add_entities, legacy, None, legacy_rows)
    for subentry_id, rows in groups.items():
        add_entities_for_group(async_add_entities, build(rows), subentry_id, rows)
    async_connect_subentry_setup(hass, entry, async_add_entities, build)


def _generic_binary_entities(row: dict) -> list[EnOceanEntity]:
    """Return the binary companions of a generic ``eep`` sensor row (PIR, contact...)."""
    if row.get("device_class") != GENERIC_SENSOR_DEVICE_CLASS:
        return []
    profile = generic_profile((row.get("radio_metadata") or {}).get("eep"))
    if profile is None:
        return []
    return [
        EnOceanEepBinarySensor(row["id"], row["name"], profile, field)
        for field in profile.exposed_fields
        if not field.is_value
    ]


class EnOceanEepBinarySensor(EnOceanEntity, BinarySensorEntity):
    """One enumerated field of a generic EEP.xml profile mapped to a binary sensor."""

    _attr_has_entity_name = True

    def __init__(
        self, dev_id: list[int], dev_name: str, profile: EepProfile, field: EepField
    ) -> None:
        """Bind one enum field (PIR, contact, rain) to one sender."""
        super().__init__(dev_id, dev_name)
        self._profile = profile
        self._field = field
        semantics = field.semantics
        self._on_values = semantics.on_values if semantics else frozenset()
        self._attr_unique_id = sensor_unique_id(dev_id, generic_field_key(field.slug))
        if semantics is not None:
            self._attr_translation_key = semantics.translation_key
            if semantics.device_class is not None:
                self._attr_device_class = BinarySensorDeviceClass(
                    semantics.device_class
                )

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Name the profile and field so the source of a state is auditable."""
        return {"eep": self._profile.eep, "eep_field": self._field.shortcut}

    @override
    def value_changed(self, packet) -> None:
        """Decode a data telegram of the declared profile."""
        decoded = self._profile.decode(getattr(packet, "data", None))
        if decoded is None or self._field.slug not in decoded:
            return
        self._attr_is_on = decoded[self._field.slug] in self._on_values
        self.schedule_update_ha_state()


def _entities_for_row(row: dict) -> list[EnOceanEntity]:
    """Choose the entity classes a binary_sensor row creates.

    The declared EEP decides, never the telegram: a row without a declared
    profile stays the historical rocker/contact decoder, whatever its device
    class says, so existing installations keep their behaviour.
    """
    eep = (row.get("radio_metadata") or {}).get("eep")
    if eep == A514_EEP:
        return [EnOceanA514Contact(row["id"], row["name"])]
    if eep == SMOKE_EEP:
        return [
            EnOceanSmokeDetector(row["id"], row["name"], row["device_class"]),
            EnOceanSmokeBatteryLow(row["id"], row["name"]),
        ]
    if eep == D2_14_30_EEP:
        return [
            EnOceanD21430SmokeAlarm(row["id"], row["name"], row["device_class"]),
            EnOceanD21430Problem(
                row["id"], row["name"], D2_14_30_BINARY_SUFFIXES[0], "sensor_fault"
            ),
            EnOceanD21430Problem(
                row["id"], row["name"], D2_14_30_BINARY_SUFFIXES[1], "maintenance_due"
            ),
        ]
    if eep == SINGLE_INPUT_EEP:
        return [
            EnOceanSingleInputContact(row["id"], row["name"], row["device_class"]),
            EnOceanSingleInputBatteryLow(row["id"], row["name"]),
        ]
    if eep == WATER_LEAK_EEP:
        return [EnOceanWaterLeak(row["id"], row["name"], row["device_class"])]
    if eep == PUSH_BUTTON_EEP:
        return [EnOceanPushButton(row["id"], row["name"], row["device_class"])]
    return [EnOceanBinarySensor(row["id"], row["name"], row["device_class"])]


def decode_a5_30_01(packet) -> tuple[bool, bool] | None:
    """Return ``(contact open, battery low)`` of an A5-30-01 data telegram.

    EEP 2.6.8: DB2 0..120 battery low, 121..255 OK; DB1 0..195 contact closed,
    196..255 open; DB0 bit 3 is 0 in a teach-in telegram, which is ignored.
    """
    data = getattr(packet, "data", None) or ()
    if len(data) != 10 or data[0] != RORG.BS4 or not data[4] & 0x08:
        return None
    return data[3] >= 196, data[2] <= 120


class EnOceanSingleInputContact(EnOceanEntity, BinarySensorEntity):
    """A5-30-01 contact, on when open like every contact of this integration."""

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        device_class: BinarySensorDeviceClass | str | None,
    ) -> None:
        """Keep the row's historical identity."""
        super().__init__(dev_id, dev_name)
        self._attr_name = dev_name
        self._attr_device_class = device_class
        self._attr_unique_id = binary_sensor_unique_id(dev_id, device_class)

    @override
    def value_changed(self, packet) -> None:
        """Apply the contact state."""
        if (decoded := decode_a5_30_01(packet)) is None:
            return
        self._attr_is_on = decoded[0]
        self.schedule_update_ha_state()


class EnOceanSingleInputBatteryLow(EnOceanEntity, BinarySensorEntity):
    """A5-30-01 low-battery companion (on = battery low)."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "smoke_battery_low"

    def __init__(self, dev_id: list[int], dev_name: str) -> None:
        """Bind the companion to the contact's sender."""
        super().__init__(dev_id, dev_name)
        self._attr_unique_id = single_input_battery_unique_id(dev_id)

    @override
    def value_changed(self, packet) -> None:
        """Apply the battery state."""
        if (decoded := decode_a5_30_01(packet)) is None:
            return
        self._attr_is_on = decoded[1]
        self.schedule_update_ha_state()


class EnOceanD21430SmokeAlarm(EnOceanEntity, BinarySensorEntity):
    """Smoke alarm bit of a D2-14-30 multi-sensor detector (row primary entity)."""

    _attr_device_class = BinarySensorDeviceClass.SMOKE

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        device_class: BinarySensorDeviceClass | str | None,
    ) -> None:
        """Keep the row's historical identity."""
        super().__init__(dev_id, dev_name)
        self._attr_name = dev_name
        self._attr_unique_id = binary_sensor_unique_id(dev_id, device_class)

    @override
    def value_changed(self, packet) -> None:
        """Apply the smoke alarm bit."""
        status = decode_d2_14_30(getattr(packet, "data", None))
        if status is None:
            return
        self._attr_is_on = status.smoke_alarm
        self.schedule_update_ha_state()


class EnOceanD21430Problem(EnOceanEntity, BinarySensorEntity):
    """Diagnostic problem flags of a D2-14-30 detector (sensor fault, maintenance)."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True

    def __init__(
        self, dev_id: list[int], dev_name: str, suffix: str, attribute: str
    ) -> None:
        """Bind one status flag to the detector."""
        super().__init__(dev_id, dev_name)
        self._attribute = attribute
        self._attr_unique_id = f"{combine_hex(dev_id)}{suffix}"
        self._attr_translation_key = f"d2_14_30_{attribute}"

    @override
    def value_changed(self, packet) -> None:
        """Apply the flag of this entity."""
        status = decode_d2_14_30(getattr(packet, "data", None))
        if status is None:
            return
        self._attr_is_on = bool(getattr(status, self._attribute))
        self.schedule_update_ha_state()


# The three DB0 values EEP F6-05-02 defines (alarm off, alarm on, energy low).
F6_05_02_VALUES = frozenset({0x00, 0x10, 0x30})


def smoke_profile_issue_id(dev_id: list[int]) -> str:
    """Return the Repair issue id of one undeclared smoke detector."""
    return f"{ISSUE_SMOKE_PROFILE_MISSING}_{''.join(f'{byte:02X}' for byte in dev_id)}"


@dataclass(frozen=True, slots=True)
class SmokeStatus:
    """Decoded F6-05-02 DB0: alarm state (None when the frame says nothing about it)."""

    alarm: bool | None
    battery_low: bool


def decode_f6_05_02(packet) -> SmokeStatus | None:
    """Decode the three documented F6-05-02 values, ignoring everything else.

    EEP F6-05-02 (vendored EEP.xml): DB0 ``0x00`` smoke alarm off, ``0x10``
    smoke alarm on, ``0x30`` energy low. An energy-low frame says nothing
    about the alarm, so the alarm state is left untouched by it.
    """
    if getattr(packet, "rorg", None) != RORG.RPS or len(packet.data) < 2:
        return None
    value = packet.data[1]
    if value == 0x00:
        return SmokeStatus(alarm=False, battery_low=False)
    if value == 0x10:
        return SmokeStatus(alarm=True, battery_low=False)
    if value == 0x30:
        return SmokeStatus(alarm=None, battery_low=True)
    return None


class EnOceanSmokeDetector(EnOceanEntity, BinarySensorEntity):
    """F6-05-02 smoke alarm, created only for a row that declares the profile."""

    _attr_device_class = BinarySensorDeviceClass.SMOKE

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        device_class: BinarySensorDeviceClass | str | None,
    ) -> None:
        """Keep the row's historical identity so an upgraded row keeps its entity."""
        super().__init__(dev_id, dev_name)
        self._attr_name = dev_name
        self._attr_unique_id = binary_sensor_unique_id(dev_id, device_class)

    @override
    async def async_added_to_hass(self) -> None:
        """Close the hint raised while this row had no declared profile."""
        await super().async_added_to_hass()
        ir.async_delete_issue(self.hass, DOMAIN, smoke_profile_issue_id(self.dev_id))

    @override
    def _contact_lost(self) -> None:
        """Forget the alarm: a fire alert is never replayed from a stale state.

        F6-05-02 repeats "alarm on" every 10 s while smoke is present, so a
        real alarm is received again as soon as contact is back.
        """
        self._attr_is_on = None

    @override
    def value_changed(self, packet) -> None:
        """Apply the alarm state; an energy-low frame leaves it alone."""
        status = decode_f6_05_02(packet)
        if status is None or status.alarm is None:
            return
        self._attr_is_on = status.alarm
        self.schedule_update_ha_state()


class EnOceanSmokeBatteryLow(EnOceanEntity, BinarySensorEntity):
    """F6-05-02 energy-low companion (on = battery low)."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "smoke_battery_low"

    def __init__(self, dev_id: list[int], dev_name: str) -> None:
        """Bind the companion to the detector's sender."""
        super().__init__(dev_id, dev_name)
        self._attr_unique_id = smoke_battery_low_unique_id(dev_id)

    @override
    def value_changed(self, packet) -> None:
        """Energy low on 0x30; an alarm-on/off frame means the battery is fine."""
        status = decode_f6_05_02(packet)
        if status is None:
            return
        self._attr_is_on = status.battery_low
        self.schedule_update_ha_state()


class EnOceanGatewayConnectivity(EnOceanGatewayEntity, BinarySensorEntity):
    """Report whether the serial worker currently owns a live dongle."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, gateway, entry_id: str) -> None:
        """Bind the connectivity sensor to the dongle."""
        super().__init__(gateway, entry_id, GATEWAY_KEY_CONNECTED)

    @property
    def is_on(self) -> bool:
        """Mirror the dongle availability without becoming unavailable itself."""
        return bool(self._gateway.available)


class EnOceanBinarySensor(EnOceanEntity, BinarySensorEntity):
    """Represent an F6-02-01/F6-02-02 energy-bow rocker."""

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        device_class: BinarySensorDeviceClass | None,
    ) -> None:
        """Initialize a rocker entity with its legacy identity."""
        super().__init__(dev_id, dev_name)
        self._attr_device_class = device_class
        self._attr_name = dev_name
        self._attr_unique_id = binary_sensor_unique_id(dev_id, device_class)
        self.onoff = -1
        self.which = -1
        self.repeated_telegram: int = -1
        self._smoke_profile_hint_raised = False

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Take the undeclared-profile hint away with the entity."""
        await super().async_will_remove_from_hass()
        if self._smoke_profile_hint_raised:
            ir.async_delete_issue(
                self.hass, DOMAIN, smoke_profile_issue_id(self.dev_id)
            )

    def _hint_undeclared_smoke_profile(self) -> None:
        """Tell the operator, once, that this smoke row needs F6-05-02 declared.

        The row keeps the rocker decoder it was created with: a profile is
        never inferred from a telegram. But a smoke row receiving F6-05-02
        values under status bits that are neither a press nor a release will
        never turn on here, and an alarm automation would wait forever.
        """
        if self._smoke_profile_hint_raised or getattr(self, "hass", None) is None:
            return
        self._smoke_profile_hint_raised = True
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            smoke_profile_issue_id(self.dev_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_SMOKE_PROFILE_MISSING,
            translation_placeholders={"name": str(self.dev_name), "eep": SMOKE_EEP},
        )

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        """Expose the decoded rocker direction and repeater count."""
        return dict(
            zip(
                (ATTR_ONOFF, ATTR_WHICH, ATTR_REPEATED_TELEGRAM),
                (self.onoff, self.which, self.repeated_telegram),
                strict=True,
            )
        )

    def _pushed(self, packet) -> int | None:
        """Return press (1) or release (0) from the RPS status bits T21/NU."""
        return {3: 1, 2: 0}.get(packet.status >> 4)

    @override
    def value_changed(self, packet) -> None:
        """Decode supported RPS rocker and D5-00-01 contact telegrams."""
        if packet.rorg == RORG.BS1:
            if len(packet.data) < 2 or packet.data[1] not in (0x08, 0x09):
                return
            # D5-00-01: DB0 bit 0 is 1 when the contact is closed.
            # Home Assistant's door binary sensor is on when open.
            self._attr_is_on = not bool(packet.data[1] & 0x01)
            self.schedule_update_ha_state()
            return

        if packet.rorg != RORG.RPS or len(packet.data) < 7:
            return

        status = packet.status
        pushed = self._pushed(packet)
        self.repeated_telegram = status & 0x0F

        if (
            pushed is None
            and self._attr_device_class == BinarySensorDeviceClass.SMOKE
            and packet.data[1] in F6_05_02_VALUES
        ):
            self._hint_undeclared_smoke_profile()

        if pushed is not None:
            self._attr_is_on = bool(pushed)
        self.schedule_update_ha_state()

        action_map = {
            0x70: (0, 0),
            0x50: (0, 1),
            0x30: (1, 0),
            0x10: (1, 1),
            0x37: (10, 0),
            0x15: (10, 1),
        }
        if (decoded := action_map.get(packet.data[1])) is not None:
            self.which, self.onoff = decoded

        event_data = {
            "name": str(self.dev_name),
            "id": list(self.dev_id),
            "pushed": pushed,
            "which": int(self.which),
            "onoff": int(self.onoff),
            "repeated_telegram": int(self.repeated_telegram),
        }
        if getattr(packet, "simulated", False) is True:
            event_data["simulated"] = True
        self.hass.bus.fire(EVENT_BUTTON_PRESSED, event_data)


class EnOceanA514Contact(EnOceanEntity, BinarySensorEntity):
    """Expose the contact bit of an A5-14-01 window/door sender."""

    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, dev_id: list[int], dev_name: str) -> None:
        """Initialize an automatically mapped contact."""
        super().__init__(dev_id, dev_name)
        self._attr_name = dev_name
        self._attr_unique_id = a514_contact_unique_id(dev_id)

    @override
    def value_changed(self, packet) -> None:
        """Decode CT at EEP bit offset 31 (DB0 bit 0)."""
        # A teach-in telegram (DB0 bit 3 clear; RadioPacket.learn is its
        # inverse) carries FUNC/TYPE/manufacturer in DB3..DB1 and no contact
        # state at all, so it must never move the entity.
        if (data_bytes := bs4_data_bytes(packet)) is None:
            return
        self._attr_is_on = bool(data_bytes[3] & 0x01)
        self.schedule_update_ha_state()


class EnOceanPushButton(EnOceanBinarySensor):
    """F6-01-01 push button: DB0 bit 4 is the state, the status bits say nothing."""

    @override
    def _pushed(self, packet) -> int | None:
        """Return press or release from the data byte (EEP 2.6.8, F6-01-01)."""
        return {0x10: 1, 0x00: 0}.get(packet.data[1])


class EnOceanWaterLeak(EnOceanBinarySensor):
    """F6-05-01 leak sensor: 0x11 is the only documented value.

    Status 0x30 means water (EEP 2.6.8). Eltako documents status 0x20 as "no
    water" for its FWS81; both are the press/release bits of the parent class.
    """

    def __init__(
        self,
        dev_id: list[int],
        dev_name: str,
        device_class: BinarySensorDeviceClass | str | None,
    ) -> None:
        """Show moisture unless the row chose another class; identity unchanged."""
        super().__init__(dev_id, dev_name, device_class)
        self._attr_device_class = device_class or BinarySensorDeviceClass.MOISTURE

    @override
    def value_changed(self, packet) -> None:
        """Ignore anything but the documented value."""
        if packet.rorg == RORG.RPS and len(packet.data) == 7 and packet.data[1] == 0x11:
            super().value_changed(packet)
