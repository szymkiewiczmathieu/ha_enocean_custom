"""Field-verified facts about the NodOn ASP-2-1-x0 smart plugs.

Captures made with the maintainer's two plugs on 2026-12-18 are the only
source of what follows; nothing here is derived from a product name, an EEP
alone or radio traffic at runtime.

* ASP-2-1-01 (metering) announces itself with the UTE request
  ``D4 A0 01 46 00 0B 01 D2``: EEP ``D2-01-0B``, manufacturer ``0x046``
  (NodOn), DB5 ``0x01``. Its single output answers status queries as I/O
  channel **0** (``CMD 0x4`` with ``DB1 = 0x60``) and it reports energy and
  power on query (``CMD 0x7``, for instance ``20 00 00 00 0A`` = 10 Wh and
  ``60 00 00 00 0E`` = 14 W). The plug never sends a measurement on its own.
* ASP-2-1-00 (no metering) announces ``D4 A0 01 46 00 0A 01 D2``: EEP
  ``D2-01-0A``, manufacturer ``0x046``, DB5 ``0x01``. Its single output
  answers as I/O channel **1** (``DB1 = 0x61``); switching it with ``CMD 0x1``
  on channel 1 is confirmed by ``CMD 0x4`` ``61 80`` / ``61 E4``.

Both TYPEs therefore send the same DB5 value, ``0x01``, which is the *number
of channels* of the plug, not the index of its output (the specification
reads DB5 as "number of individual channel to be taught in", ``0xFF`` for all
channels; these plugs, like the Ubiwizz UBID1507C with its ``0x02``, send a
count instead). The output the integration must drive is the operator's
choice in the association form, never inferred from DB5: ``0x01`` is simply
accepted for either selected output, next to the selected channel itself and
``0xFF``.

A successful UTE exchange with the plug is a toggle: DB6 ``0xA0`` is a
bidirectional query that expects a response and whose request type is ``2``,
"teach-in or deletion of teach-in, not specified". A plug already associated
with this gateway is therefore disassociated by a second successful answer.
``docs/nodon-asp-pairing.md`` explains why a factory reset comes first.
"""

from __future__ import annotations

from typing import Final

# EnOcean Alliance manufacturer ID of NodOn (shared by the Ubiwizz modules,
# which are NodOn hardware). It appears in the plugs' UTE requests above.
NODON_MANUFACTURER_ID: Final = 0x046

# ASP-2-1-00 / ASP-2-1-10: switching only.
NODON_ASP_EEP_NO_METERING: Final = "D2-01-0A"
# ASP-2-1-01 / ASP-2-1-11: switching plus energy and power on query.
NODON_ASP_EEP_METERING: Final = "D2-01-0B"
NODON_ASP_EEPS: Final = frozenset({NODON_ASP_EEP_NO_METERING, NODON_ASP_EEP_METERING})

# The I/O channel each TYPE was observed to use for its single output. The
# association form still asks for the output explicitly; this table is for
# documentation, log lines and tests, never for picking the row's channel.
NODON_ASP_OBSERVED_OUTPUT_CHANNEL: Final = {
    NODON_ASP_EEP_NO_METERING: 1,
    NODON_ASP_EEP_METERING: 0,
}
# Both observed outputs; a stored row must use one of them.
NODON_ASP_OUTPUT_CHANNELS: Final = (0, 1)
# DB5 of both plugs' UTE requests: their channel count.
NODON_ASP_UTE_CHANNEL_COUNT: Final = 0x01

# EEP 2.6.7, UTE DB5: 0xFF means "teach-in of all channels supported".
UTE_ALL_CHANNELS: Final = 0xFF


def is_nodon_asp_eep(eep: object) -> bool:
    """Return whether an EEP string names one of the two ASP-2-1-x0 TYPEs."""
    return isinstance(eep, str) and eep.upper() in NODON_ASP_EEPS


def nodon_asp_accepted_ute_request_channels(channel: int) -> frozenset[int]:
    """Return the UTE CMD0 DB5 values accepted when one output is selected.

    The selected output itself and ``0xFF`` follow the specification; the
    observed ``0x01`` channel count is accepted for either selected output and
    never decides which output is stored.
    """
    return frozenset({channel, UTE_ALL_CHANNELS, NODON_ASP_UTE_CHANNEL_COUNT})


def valid_nodon_asp_channel(eep: object, channel: object) -> bool:
    """Return whether a row channel is one of the two observed ASP outputs.

    Only the no-metering TYPE is constrained: it reports its output as
    channel 1, while a row created before 2.19 could only hold channel 0, so
    both must stay valid. The metering TYPE keeps the generic D2-01 channel
    range it always had.
    """
    if not isinstance(eep, str) or eep.upper() != NODON_ASP_EEP_NO_METERING:
        return True
    return type(channel) is int and channel in NODON_ASP_OUTPUT_CHANNELS
