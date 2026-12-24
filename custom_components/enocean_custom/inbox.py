"""Bounded, passive, in-memory observations of received EnOcean senders."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .enocean_library.protocol.constants import RORG
from .runtime import get_inbox
from .signal_telegram import (
    MID_PRODUCT_ID,
    MID_RX_CHANNEL_QUALITY,
    SignalSnapshot,
    decode_signal_telegram,
)

MAX_UNCONFIGURED_SENDERS = 64
_REPEATER_RORGS = frozenset((int(RORG.RPS), int(RORG.BS1), int(RORG.BS4)))
# ERP1 radio data is at most 21 bytes (RORG, payload, sender, status); anything
# longer is not a telegram this integration decodes and is not retained.
MAX_PAYLOAD_BYTES = 24
# An adoption request made from the admin panel pre-fills the manual add form
# for this long. It is a convenience default only: it sends no radio, opens no
# learn window and is never persisted.
ADOPTION_TTL_SECONDS = 600.0
_SENDER_TEXT = re.compile(r"[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){3}")
# A reference is what the admin panel holds instead of a masked sender ID: a
# keyed digest that names one heard sender without revealing its ID.
REFERENCE_LENGTH = 16
_REFERENCE_TEXT = re.compile(r"[0-9a-f]{16}")


def parse_sender_text(value: Any) -> int | None:
    """Return the sender of an exact ``AA:BB:CC:DD`` string, else None.

    ``fullmatch`` on purpose: no surrounding whitespace, no trailing newline,
    no other separator and no 6-byte EURID is accepted or truncated.
    """
    if not isinstance(value, str) or _SENDER_TEXT.fullmatch(value) is None:
        return None
    return int(value.replace(":", ""), 16)


def parse_reference_text(value: Any) -> str | None:
    """Return an exact 16-digit lowercase hex reference, else None."""
    if not isinstance(value, str) or _REFERENCE_TEXT.fullmatch(value) is None:
        return None
    return value


@dataclass(frozen=True, slots=True)
class PacketObservation:
    """Minimal immutable packet snapshot transferred to the HA loop.

    ``payload`` is the ERP1 data with the four sender bytes blanked, so a
    device diagnostic can show the last raw telegram without exposing the
    identifier a second time.
    """

    sender_id: int
    rorg: int
    rssi_dbm: int | None
    repeater_count: int | None
    payload: tuple[int, ...] | None = None
    signal: SignalSnapshot | None = None


@dataclass(slots=True)
class InboxEntry:
    """Latest radio facts for one sender; never persisted or logged."""

    last_seen: datetime
    packet_count: int = 1
    last_rssi_dbm: int | None = None
    last_repeater_count: int | None = None
    rorgs: set[int] = field(default_factory=set)
    last_payload: tuple[int, ...] | None = None
    last_signal: SignalSnapshot | None = None


def _anonymized_payload(data: Any) -> tuple[int, ...] | None:
    """Return ERP1 data with its own and any embedded identifiers zeroed."""
    if not isinstance(data, (list, tuple)) or not 6 <= len(data) <= MAX_PAYLOAD_BYTES:
        return None
    if any(
        isinstance(byte, bool) or not isinstance(byte, int) or not 0 <= byte <= 0xFF
        for byte in data
    ):
        return None
    masked = list(data)
    masked[-5:-1] = [0, 0, 0, 0]
    if masked[0] == RORG.SIGNAL and len(masked) >= 2:
        # SIGNAL carries identifiers beyond the ERP1 sender field: a Product ID
        # (MID 0x12) and the *other* sender whose RX quality MID 0x0A reports.
        if masked[1] == MID_PRODUCT_ID and len(masked) == 13:
            masked[2:8] = [0] * 6
        elif masked[1] == MID_RX_CHANNEL_QUALITY and len(masked) == 14:
            masked[2:6] = [0] * 4
    return tuple(masked)


def packet_observation(packet: Any) -> PacketObservation | None:
    """Copy bounded radio facts without retaining the mutable packet."""
    try:
        sender_id = packet.sender_int
        rorg = int(packet.rorg)
        rssi = packet.dBm
        status = packet.status
    except (AttributeError, TypeError, ValueError):
        return None
    if (
        isinstance(sender_id, bool)
        or not isinstance(sender_id, int)
        or not 0 <= sender_id <= 0xFFFFFFFF
        or not 0 <= rorg <= 0xFF
    ):
        return None
    rssi_dbm = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else None
    repeater_count = None
    if (
        rorg in _REPEATER_RORGS
        and isinstance(status, int)
        and not isinstance(status, bool)
    ):
        # ERP1 status bits 0..3 are the repeater counter for RPS/1BS/4BS.
        repeater_count = status & 0x0F
    payload = _anonymized_payload(getattr(packet, "data", None))
    signal = decode_signal_telegram(getattr(packet, "data", None))
    return PacketObservation(sender_id, rorg, rssi_dbm, repeater_count, payload, signal)


class DeviceInbox:
    """LRU registry whose unknown-sender portion is strictly bounded."""

    def __init__(self, configured_ids) -> None:
        """Accept a live callable so UI/YAML changes take effect immediately."""
        self._configured_ids = configured_ids
        self._entries: OrderedDict[int, InboxEntry] = OrderedDict()
        self._adoption: tuple[int, float] | None = None
        # Drawn for each inbox, kept in memory only: a reference means nothing
        # after a reload and cannot be turned back into a sender ID.
        self._reference_key = secrets.token_bytes(32)
        # The inbox starts empty: a sender absent from it was not heard since
        # this moment, which is not the same as never heard.
        self.since = datetime.now(UTC)

    def observe(self, observation: PacketObservation) -> None:
        """Update one observation on Home Assistant's event-loop thread."""
        now = datetime.now(UTC)
        entry = self._entries.pop(observation.sender_id, None)
        first_seen = entry is None
        if entry is None:
            entry = InboxEntry(now)
        else:
            entry.last_seen = now
            entry.packet_count += 1
        entry.last_rssi_dbm = observation.rssi_dbm
        entry.last_repeater_count = observation.repeater_count
        entry.rorgs.add(observation.rorg)
        if observation.payload is not None:
            entry.last_payload = observation.payload
        if observation.signal is not None:
            entry.last_signal = observation.signal
        self._entries[observation.sender_id] = entry
        if first_seen:
            # Only a sender heard for the first time can grow the registry. A
            # telegram from a known sender changes recency, never membership,
            # so nothing can be due for eviction and the configuration is not
            # resolved for it. A sender dropped from the configuration is
            # therefore evicted with the next new sender, not immediately.
            self._evict_unknown_lru()

    def _evict_unknown_lru(self) -> None:
        # Resolving the configured set re-validates every UI row, so it must not
        # run for each received telegram. While the whole registry fits inside
        # the cap the unknown subset trivially does too, and nothing can be due
        # for eviction.
        if len(self._entries) <= MAX_UNCONFIGURED_SENDERS:
            return
        configured = set(self._configured_ids())
        unknown = [sender for sender in self._entries if sender not in configured]
        for sender in unknown[:-MAX_UNCONFIGURED_SENDERS]:
            self._entries.pop(sender, None)

    def get(self, sender_id: int) -> InboxEntry | None:
        """Return current facts without changing LRU recency."""
        return self._entries.get(sender_id)

    def observations(self) -> list[tuple[int, InboxEntry]]:
        """Return a shallow copy of current sender observations for the admin panel."""
        return list(self._entries.items())

    def reference(self, sender_id: int) -> str:
        """Return the opaque handle the panel uses for one sender."""
        digest = hmac.new(
            self._reference_key, sender_id.to_bytes(4, "big"), hashlib.sha256
        )
        return digest.hexdigest()[:REFERENCE_LENGTH]

    def sender_for_reference(self, reference: Any) -> int | None:
        """Return the currently heard sender a reference names, else None.

        Only senders in the inbox are compared, so a reference can never
        name a sender this gateway did not hear.
        """
        if parse_reference_text(reference) is None:
            return None
        for sender_id in self._entries:
            if hmac.compare_digest(self.reference(sender_id), reference):
                return sender_id
        return None

    @property
    def observed_senders_count(self) -> int:
        """Return the sole privacy-safe diagnostic view."""
        return len(self._entries)

    def request_adoption(self, sender_id: int) -> str | None:
        """Remember one observed, unconfigured sender for the manual add form.

        Returns None on success, otherwise the refusal reason. Only a sender
        this gateway actually heard can be requested, so the pre-fill can
        never carry an arbitrary caller-chosen value into a flow.
        """
        if sender_id not in self._entries:
            return "sender_not_observed"
        if sender_id in self._configured_ids():
            return "sender_already_configured"
        self._adoption = (sender_id, time.monotonic() + ADOPTION_TTL_SECONDS)
        return None

    def pending_adoption(self) -> int | None:
        """Return the requested sender while it is fresh and still unconfigured."""
        if self._adoption is None:
            return None
        sender_id, expires_at = self._adoption
        if time.monotonic() >= expires_at or sender_id in self._configured_ids():
            self._adoption = None
            return None
        return sender_id

    def clear(self) -> None:
        """Drop every sender observation on unload/reload."""
        self._entries.clear()
        self._adoption = None
        self.since = datetime.now(UTC)


def get_device_inbox(hass) -> DeviceInbox | None:
    """Return the entry-owned inbox when the integration is loaded."""
    return get_inbox(hass)


def pending_adoption_code(hass) -> str | None:
    """Return the panel-requested sender as ``AA:BB:CC:DD`` for a form default."""
    inbox = get_inbox(hass)
    pending = getattr(inbox, "pending_adoption", None)
    sender_id = pending() if callable(pending) else None
    if sender_id is None:
        return None
    return ":".join(f"{byte:02X}" for byte in sender_id.to_bytes(4, "big"))
