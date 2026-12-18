"""D2-01-0A product policy tests.

The NodOn ASP-2-1-00 has one output. Rows created before 2.19 hold channel 0;
the plug itself reports that output as I/O channel 1 (field capture of
2026-12-18, see ``nodon.py``). Both channels are valid, any other is refused.
"""

from unittest import TestCase

from custom_components.enocean_custom.nodon import (
    NODON_ASP_OBSERVED_OUTPUT_CHANNEL,
    NODON_ASP_OUTPUT_CHANNELS,
)
from custom_components.enocean_custom.switch import EnOceanSwitch


class D201ChannelPolicyTests(TestCase):
    def test_nodon_asp_accepts_both_observed_outputs(self) -> None:
        for channel in NODON_ASP_OUTPUT_CHANNELS:
            with self.subTest(channel=channel):
                entity = EnOceanSwitch(
                    [1, 2, 3, 4], "ASP", channel, "default", "D2-01-0A"
                )
                self.assertEqual(entity.channel, channel)

    def test_observed_outputs_are_documented_per_type(self) -> None:
        self.assertEqual(NODON_ASP_OBSERVED_OUTPUT_CHANNEL["D2-01-0A"], 1)
        self.assertEqual(NODON_ASP_OBSERVED_OUTPUT_CHANNEL["D2-01-0B"], 0)
        self.assertEqual(NODON_ASP_OUTPUT_CHANNELS, (0, 1))

    def test_nodon_asp_rejects_other_channels(self) -> None:
        for channel in (2, 31):
            with (
                self.subTest(channel=channel),
                self.assertRaisesRegex(ValueError, "channel 0 or 1 only"),
            ):
                EnOceanSwitch([1, 2, 3, 4], "ASP", channel, "default", "D2-01-0A")

    def test_metering_type_keeps_generic_channel_range(self) -> None:
        # D2-01-0B rows never had the restriction; 2.19 does not add one.
        entity = EnOceanSwitch([1, 2, 3, 4], "ASP metering", 5, "default", "D2-01-0B")
        self.assertEqual(entity.channel, 5)

    def test_other_eep_keeps_generic_channel_range(self) -> None:
        entity = EnOceanSwitch([1, 2, 3, 4], "generic", 31, "default", "D2-01-12")
        self.assertEqual(entity.channel, 31)
