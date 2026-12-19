"""Opt-in measurement read of metering D2-01 actuators (2.19.0).

A metering plug such as the NodOn ASP-2-1-01 (D2-01-0B) never reports power or
energy on its own; it answers the Actuator Measurement Query, CMD 0x6 (EEP
2.6.7 p. 137): ``D2 06 00`` asks channel 0 for its energy, ``D2 06 20`` for its
power. The entry option ``d2_01_measurement_poll_minutes`` (0 = disabled, the
default) reads every metering actuator at that period, and once about three
seconds after each ON/OFF command sent to one of them.

What is proved here, without Home Assistant's test harness:

* with the option absent or 0 nothing is scheduled and no frame is ever
  transmitted beyond the command itself;
* a read is the measurement queries only (no status query), through the
  entry's runner: serialized, at least 250 ms apart, never retried;
* only actuators with a profile that reports on query *and* a power/energy
  sensor row are read; the rows are looked at again at every period;
* one single read follows a burst of commands, counted from the last one.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

try:  # The bare unit-test environment has no Home Assistant installed.
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import device_registry as dr

    from custom_components.enocean_custom import d2_01, switch
    from custom_components.enocean_custom.options_flow import EnOceanOptionsFlow
    from custom_components.enocean_custom.schema import (
        CONF_UI_DEVICES,
        UI_DEVICE_SCHEMA,
    )

    HA_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - exercised by bare CI env
    HA_AVAILABLE = False

PLUG = [0x05, 0x8F, 0x22, 0x33]
OTHER = [0x05, 0x8F, 0x22, 0x34]
THIRD = [0x05, 0x8F, 0x22, 0x35]
BASE_ID = [0xFF, 0x87, 0xCA, 0x00]
OPTION = "d2_01_measurement_poll_minutes"

# Wire contract (field capture of an ASP-2-1-01, 2026-12-18): the dongle asks
# ``D2 06 00`` (energy) then ``D2 06 20`` (power) for I/O channel 0.
ENERGY_QUERY = [0xD2, 0x06, 0x00]
POWER_QUERY = [0xD2, 0x06, 0x20]


def _switch(sender=PLUG, *, eep="D2-01-0B", channel=0, switch_type="default", **extra):
    row = {
        "id": sender,
        "platform": "switch",
        "name": "Plug",
        "channel": channel,
        "switch_type": switch_type,
        **extra,
    }
    if eep is not None:
        row["radio_metadata"] = {"eep": eep}
    return UI_DEVICE_SCHEMA(row)


def _meter(sender=PLUG, *, channel=0):
    return UI_DEVICE_SCHEMA(
        {
            "id": sender,
            "platform": "sensor",
            "name": "Plug",
            "channel": channel,
            "device_class": "powersensor",
        }
    )


def _frames(dongle):
    """Return RORG, command byte and channel byte of every transmitted frame."""
    return [packet.data[:3] for packet in dongle.sent]


class ManualTimers:
    """Stand in for ``async_call_later``: the test decides when a delay is over.

    Where the order of a command and of the read that follows it is the
    subject of a test, a real timer would make the verdict depend on how fast
    the machine runs the test. Every armed timer is recorded with its delay
    and whether it was cancelled; ``fire`` runs the one that is still pending.
    """

    def __init__(self):
        self.armed = []

    def __call__(self, hass, delay, action):
        timer = SimpleNamespace(
            delay=delay, action=action, cancelled=False, fired=False
        )
        self.armed.append(timer)

        def cancel():
            timer.cancelled = True

        return cancel

    @property
    def pending(self):
        return [t for t in self.armed if not (t.cancelled or t.fired)]

    def fire(self):
        (timer,) = self.pending
        timer.fired = True
        timer.action(None)


class FakeDongle:
    """Deliver ESP3 results and the physical write the way EnOceanDongle does."""

    def __init__(self, hass, *, accept=True, base_id=BASE_ID):
        self.hass = hass
        self.available = True
        self.base_id = base_id
        self.entry_id = "entry"
        self.accept = accept
        self.sent = []
        self.written_at = []

    def send(self, packet, response_callback=None, written_callback=None):
        self.sent.append(packet)
        if not self.accept:
            return False
        loop = self.hass.loop
        if written_callback is not None:
            loop.call_soon_threadsafe(written_callback)
        if response_callback is not None:
            loop.call_soon_threadsafe(response_callback, True)
        self.written_at.append(loop.time())
        return True


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class OptionValueTests(unittest.TestCase):
    """Only an exact integer of 1..1440 minutes enables the read."""

    def test_missing_zero_and_malformed_values_all_mean_disabled(self):
        self.assertEqual(d2_01.CONF_D2_01_MEASUREMENT_POLL_MINUTES, OPTION)
        self.assertEqual(d2_01.MEASUREMENT_POLL_MAX_MINUTES, 1440)
        for options in (
            {},
            {OPTION: 0},
            {OPTION: None},
            {OPTION: -5},
            {OPTION: 1441},
            {OPTION: True},
            {OPTION: 5.0},
            {OPTION: "5"},
            {OPTION: [5]},
            None,
            "not options",
        ):
            with self.subTest(options=options):
                self.assertEqual(d2_01.measurement_poll_minutes(options), 0)

    def test_an_exact_number_of_minutes_enables_it(self):
        for minutes in (1, 5, 60, 1440):
            with self.subTest(minutes=minutes):
                self.assertEqual(
                    d2_01.measurement_poll_minutes({OPTION: minutes}), minutes
                )

    def test_the_read_after_a_command_waits_three_seconds(self):
        # Documented value (docs/nodon-asp-pairing.md, option help): a field
        # contract, not a tunable.
        self.assertEqual(d2_01.POST_COMMAND_READ_DELAY_SECONDS, 3.0)


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class MeasurementTargetTests(unittest.TestCase):
    """Who is read: a profile that reports on query, with its sensor row."""

    def test_only_metering_actuators_with_a_sensor_row_are_read(self):
        rows = [
            _switch(PLUG, eep="D2-01-0B"),
            _meter(PLUG),
            # Same profile, no power/energy sensor row: nothing would receive
            # the answer, so nothing is asked.
            _switch(OTHER, eep="D2-01-0B"),
            # NodOn ASP-2-1-00 (D2-01-0A) does not meter, sensor row or not.
            _switch(THIRD, eep="D2-01-0A", channel=1),
            _meter(THIRD, channel=1),
            # Ubiwizz D2-01-12, an undeclared profile and a rocker-emulating
            # row are never read either.
            _switch([0x05, 0x8F, 0x22, 0x36], eep="D2-01-12"),
            _meter([0x05, 0x8F, 0x22, 0x36]),
            _switch([0x05, 0x8F, 0x22, 0x37], eep=None),
            _meter([0x05, 0x8F, 0x22, 0x37]),
            _switch(
                [0x05, 0x8F, 0x22, 0x38],
                eep=None,
                switch_type="RPS",
                actuator_profile="ubiwizz_ubid1507c",
            ),
        ]
        targets = d2_01.d2_01_measurement_targets(rows)
        self.assertEqual(
            [
                (list(t.dev_id), t.channel, t.query_energy, t.query_power)
                for t in targets
            ],
            [(PLUG, 0, True, True)],
        )
        # Every D2-01 channel above still has its status target (refresh button).
        self.assertEqual(len(d2_01.d2_01_targets(rows)), 5)

    def test_an_energy_only_profile_is_asked_for_energy_only(self):
        targets = d2_01.d2_01_measurement_targets(
            [_switch(PLUG, eep="D2-01-00"), _meter(PLUG)]
        )
        self.assertEqual(
            [(t.query_energy, t.query_power) for t in targets], [(True, False)]
        )


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class ActuatorsFormTests(unittest.IsolatedAsyncioTestCase):
    """Configure -> D2-01 actuators carries the period, 0 by default."""

    def _flow(self, options):
        flow = EnOceanOptionsFlow()
        entry = SimpleNamespace(options=options)
        flow.hass = SimpleNamespace(
            config_entries=SimpleNamespace(async_get_known_entry=lambda entry_id: entry)
        )
        flow.handler = "entry"
        return flow

    @staticmethod
    def _defaults(result):
        return {
            str(key.schema): key.default() if callable(key.default) else key.default
            for key in result["data_schema"].schema
        }

    async def test_period_defaults_to_zero_and_counts_the_metering_channels(self):
        rows = [_switch(PLUG), _meter(PLUG), _switch(OTHER, eep="D2-01-0A", channel=1)]
        flow = self._flow({CONF_UI_DEVICES: rows})
        result = await flow.async_step_actuators()
        self.assertEqual(result["step_id"], "actuators")
        self.assertEqual(result["errors"], {})
        defaults = self._defaults(result)
        self.assertEqual(defaults[OPTION], 0)
        self.assertIs(defaults["d2_01_query_on_start"], False)
        self.assertIs(defaults["d2_01_feedback_check"], False)
        self.assertEqual(
            result["description_placeholders"], {"count": "2", "metering_count": "1"}
        )

    async def test_period_is_saved_as_an_exact_integer_without_touching_rows(self):
        flow = self._flow({CONF_UI_DEVICES: [{"sentinel": True}], "other": "kept"})
        saved = await flow.async_step_actuators(
            {
                "d2_01_query_on_start": False,
                "d2_01_feedback_check": False,
                # The number selector of the frontend submits a float.
                OPTION: 5.0,
            }
        )
        self.assertEqual(saved["type"].value, "create_entry")
        self.assertEqual(saved["data"][OPTION], 5)
        self.assertIsInstance(saved["data"][OPTION], int)
        self.assertEqual(saved["data"][CONF_UI_DEVICES], [{"sentinel": True}])
        self.assertEqual(saved["data"]["other"], "kept")
        self.assertIs(saved["data"]["d2_01_query_on_start"], False)
        self.assertIs(saved["data"]["d2_01_feedback_check"], False)

        # The saved value is what the form shows next time, and 0 turns it off.
        flow = self._flow(dict(saved["data"]))
        self.assertEqual(self._defaults(await flow.async_step_actuators())[OPTION], 5)
        off = await flow.async_step_actuators(
            {"d2_01_query_on_start": True, "d2_01_feedback_check": True, OPTION: 0}
        )
        self.assertEqual(off["data"][OPTION], 0)
        self.assertIs(off["data"]["d2_01_query_on_start"], True)
        self.assertIs(off["data"]["d2_01_feedback_check"], True)

    async def test_a_submission_without_the_period_keeps_the_stored_one(self):
        flow = self._flow({CONF_UI_DEVICES: [], OPTION: 15})
        saved = await flow.async_step_actuators(
            {"d2_01_query_on_start": True, "d2_01_feedback_check": False}
        )
        self.assertEqual(saved["data"][OPTION], 15)
        # A malformed stored value is not carried over: it reads as disabled.
        flow = self._flow({CONF_UI_DEVICES: [], OPTION: "15"})
        saved = await flow.async_step_actuators(
            {"d2_01_query_on_start": True, "d2_01_feedback_check": False}
        )
        self.assertEqual(saved["data"][OPTION], 0)

    async def test_a_period_that_is_not_an_exact_minute_count_is_refused(self):
        for value in (2.5, -1, 1441, True, "5", None):
            with self.subTest(value=value):
                flow = self._flow({CONF_UI_DEVICES: []})
                result = await flow.async_step_actuators(
                    {
                        "d2_01_query_on_start": True,
                        "d2_01_feedback_check": True,
                        OPTION: value,
                    }
                )
                self.assertEqual(result["type"].value, "form")
                self.assertEqual(result["errors"], {OPTION: "invalid_exact_integer"})


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant not installed")
class _HassTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._config_dir = TemporaryDirectory()
        self.hass = HomeAssistant(self._config_dir.name)
        self.dongle = FakeDongle(self.hass)
        gateway_entry = SimpleNamespace(runtime_data=self.dongle)
        self.hass.config_entries = SimpleNamespace(
            async_entries=lambda domain: [gateway_entry]
        )
        # The actuator stays silent in most tests: shorten the 300 ms answer
        # window and the 250 ms spacing, both proved at full length below.
        for name, value in (
            ("RESPONSE_WINDOW_SECONDS", 0.01),
            ("MIN_SPACING_SECONDS", 0.0),
        ):
            patcher = patch.object(d2_01, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self._config_dir.cleanup()


class MeasurementReadPassTests(_HassTestCase):
    """``status=False``: the measurement queries only, same discipline."""

    def _target(self, **flags):
        return d2_01.D201Target(tuple(PLUG), 0, "Plug", "D2-01-0B", **flags)

    async def test_a_read_asks_energy_then_power_and_no_status(self):
        runner = d2_01.D201QueryRunner(self.hass, self.dongle)
        report = await runner.async_run(
            [self._target(query_energy=True, query_power=True)],
            reason="test",
            status=False,
        )
        self.assertEqual(_frames(self.dongle), [ENERGY_QUERY, POWER_QUERY])
        # Addressed to the plug, sent from the dongle Base ID.
        for packet in self.dongle.sent:
            self.assertEqual(packet.data[3:7], BASE_ID)
            self.assertEqual(packet.optional[1:5], PLUG)
        # A silent plug is asked once: two frames, both unanswered, no retry.
        self.assertEqual((report.sent, report.answered, report.unanswered), (2, 0, 2))

    async def test_a_target_without_measurement_is_skipped_without_a_frame(self):
        runner = d2_01.D201QueryRunner(self.hass, self.dongle)
        report = await runner.async_run([self._target()], reason="test", status=False)
        self.assertEqual(self.dongle.sent, [])
        self.assertEqual(report.outcomes, [])
        # The default pass is unchanged: status first, then the measurements.
        await runner.async_run(
            [self._target(query_energy=True, query_power=True)], reason="test"
        )
        self.assertEqual(
            _frames(self.dongle), [[0xD2, 0x03, 0x00], ENERGY_QUERY, POWER_QUERY]
        )

    async def test_a_read_keeps_the_spacing_and_the_runner_lock(self):
        runner = d2_01.D201QueryRunner(self.hass, self.dongle)
        target = self._target(query_energy=True, query_power=True)
        with (
            patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.300),
            patch.object(d2_01, "MIN_SPACING_SECONDS", 0.250),
        ):
            # Two reads started together are serialized, never interleaved.
            await asyncio.gather(
                runner.async_run([target], reason="first", status=False),
                runner.async_run([target], reason="second", status=False),
            )
        self.assertEqual(
            _frames(self.dongle),
            [ENERGY_QUERY, POWER_QUERY, ENERGY_QUERY, POWER_QUERY],
        )
        gaps = [
            later - earlier
            for earlier, later in zip(
                self.dongle.written_at, self.dongle.written_at[1:], strict=False
            )
        ]
        for gap in gaps:
            self.assertGreaterEqual(gap, 0.250)

    async def test_a_refused_or_unaddressable_read_is_not_retried(self):
        refusing = FakeDongle(self.hass, accept=False)
        report = await d2_01.D201QueryRunner(self.hass, refusing).async_run(
            [self._target(query_energy=True, query_power=True)],
            reason="test",
            status=False,
        )
        self.assertEqual(len(refusing.sent), 2)  # one attempt per query
        self.assertEqual((report.sent, report.rejected), (0, 2))
        no_base_id = FakeDongle(self.hass, base_id=None)
        report = await d2_01.D201QueryRunner(self.hass, no_base_id).async_run(
            [self._target(query_energy=True, query_power=True)],
            reason="test",
            status=False,
        )
        self.assertEqual(no_base_id.sent, [])
        self.assertEqual(report.skipped_no_base_id, 1)


class PeriodicReadTests(_HassTestCase):
    """``async_start_measurement_poll``: nothing at 0, one pass per period."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.rows = [
            _switch(PLUG),
            _meter(PLUG),
            _switch(OTHER, eep="D2-01-0A", channel=1),
            _switch(THIRD, eep="D2-01-12"),
        ]
        self.tasks = []
        self.unsubscribe = Mock()
        self.track = Mock(return_value=self.unsubscribe)
        patcher = patch.object(d2_01, "async_track_time_interval", self.track)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _entry(self, options):
        def create_background_task(hass, target, name):
            task = hass.async_create_background_task(target, name)
            self.tasks.append(task)
            return task

        return SimpleNamespace(
            options=options,
            entry_id="entry",
            async_create_background_task=create_background_task,
        )

    def _start(self, options):
        return d2_01.async_start_measurement_poll(
            self.hass, self._entry(options), self.dongle, lambda: self.rows
        )

    async def _elapse(self):
        """Fire the period the way Home Assistant's interval tracker does."""
        action = self.track.call_args.args[1]
        action(None)
        await asyncio.gather(*self.tasks)

    async def test_disabled_by_default_schedules_and_sends_nothing(self):
        for options in ({}, {OPTION: 0}, {OPTION: True}, {OPTION: "5"}):
            with self.subTest(options=options):
                self.assertIsNone(self._start(options))
        self.track.assert_not_called()
        self.assertEqual(self.tasks, [])
        self.assertEqual(self.dongle.sent, [])

    async def test_the_period_is_the_configured_number_of_minutes(self):
        stop = self._start({OPTION: 5})
        self.assertTrue(callable(stop))
        self.track.assert_called_once()
        hass, _action, interval = self.track.call_args.args
        self.assertIs(hass, self.hass)
        self.assertEqual(interval, timedelta(minutes=5))
        # Nothing is transmitted at start-up: the first pass is one period away.
        self.assertEqual(self.dongle.sent, [])
        self.assertEqual(self.tasks, [])
        stop()
        self.unsubscribe.assert_called_once_with()

    async def test_each_period_reads_every_metering_actuator_and_no_other(self):
        self.rows += [
            _switch([0x05, 0x8F, 0x22, 0x36]),
            _meter([0x05, 0x8F, 0x22, 0x36]),
        ]
        self._start({OPTION: 5})
        await self._elapse()
        self.assertEqual(
            [(packet.data[:3], packet.optional[1:5]) for packet in self.dongle.sent],
            [
                (ENERGY_QUERY, PLUG),
                (POWER_QUERY, PLUG),
                (ENERGY_QUERY, [0x05, 0x8F, 0x22, 0x36]),
                (POWER_QUERY, [0x05, 0x8F, 0x22, 0x36]),
            ],
        )
        # A silent plug is not asked again before the next period.
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.dongle.sent), 4)
        await self._elapse()
        self.assertEqual(len(self.dongle.sent), 8)

    async def test_the_rows_are_read_again_at_every_period(self):
        self.rows = [_switch(PLUG)]  # associated, measurement not enabled yet
        self._start({OPTION: 1})
        await self._elapse()
        self.assertEqual(self.dongle.sent, [])
        self.assertEqual(self.tasks, [])
        # The operator ticks "Enable consumption metering": no reload happens,
        # the next period finds the new row.
        self.rows = [_switch(PLUG), _meter(PLUG)]
        await self._elapse()
        self.assertEqual(_frames(self.dongle), [ENERGY_QUERY, POWER_QUERY])
        # The device is deleted: the following period sends nothing more.
        self.rows = []
        await self._elapse()
        self.assertEqual(len(self.dongle.sent), 2)

    async def test_a_period_during_a_running_pass_is_skipped_not_queued(self):
        self._start({OPTION: 1})
        action = self.track.call_args.args[1]
        with patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 0.05):
            action(None)
            await asyncio.sleep(0)
            self.assertEqual(len(self.tasks), 1)
            self.assertFalse(self.tasks[0].done())
            action(None)
            action(None)
            self.assertEqual(len(self.tasks), 1)
            await asyncio.gather(*self.tasks)
        self.assertEqual(_frames(self.dongle), [ENERGY_QUERY, POWER_QUERY])

    async def test_an_unavailable_dongle_is_not_asked_to_transmit(self):
        self._start({OPTION: 1})
        self.dongle.available = False
        await self._elapse()
        self.assertEqual(self.tasks, [])
        self.assertEqual(self.dongle.sent, [])
        self.dongle.available = True
        await self._elapse()
        self.assertEqual(len(self.dongle.sent), 2)

    async def test_stopping_cancels_the_timer_and_the_pass_in_progress(self):
        stop = self._start({OPTION: 1})
        action = self.track.call_args.args[1]
        with patch.object(d2_01, "RESPONSE_WINDOW_SECONDS", 5.0):
            action(None)
            await asyncio.sleep(0.01)
            self.assertEqual(_frames(self.dongle), [ENERGY_QUERY])
            stop()
            await asyncio.gather(*self.tasks, return_exceptions=True)
        self.unsubscribe.assert_called_once_with()
        self.assertTrue(self.tasks[0].cancelled())
        # The power query of the cancelled pass never left.
        self.assertEqual(_frames(self.dongle), [ENERGY_QUERY])
        # The runner is free again for a button press.
        runner = d2_01.get_d2_01_runner(self.hass, "entry", self.dongle)
        await runner.async_run(
            [d2_01.D201Target(tuple(PLUG), 0, "Plug", "D2-01-0B")], reason="button"
        )
        self.assertEqual(self.dongle.sent[-1].data[:3], [0xD2, 0x03, 0x00])


class PostCommandReadTests(_HassTestCase):
    """One read ~3 s after an ON/OFF command of a metering actuator."""

    DELAY = 0.03

    async def asyncSetUp(self):
        await super().asyncSetUp()
        patcher = patch.object(switch, "POST_COMMAND_READ_DELAY_SECONDS", self.DELAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _entities(self, rows, **kwargs):
        entities = switch._switch_entities(rows, **kwargs)
        for index, entity in enumerate(entities):
            entity.hass = self.hass
            entity.entity_id = f"switch.plug_{index}"
            entity.schedule_update_ha_state = Mock()
            entity.async_write_ha_state = Mock()
        return entities

    async def _settle(self, delay=None):
        await asyncio.sleep((self.DELAY if delay is None else delay) + 0.05)
        await self.hass.async_block_till_done()

    async def test_without_the_option_a_command_is_followed_by_nothing(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)])
        self.assertIsNone(plug._measurement_target)
        with patch.object(switch, "async_call_later") as call_later:
            plug.turn_on()
            plug.turn_off()
            await self._settle()
        call_later.assert_not_called()
        # The two commands and nothing else: D2 01 <channel> <output>.
        self.assertEqual(
            [packet.data[:4] for packet in self.dongle.sent],
            [[0xD2, 0x01, 0x00, 0x64], [0xD2, 0x01, 0x00, 0x00]],
        )

    async def test_platform_setup_follows_the_entry_option(self):
        rows = [_switch(PLUG), _meter(PLUG)]
        for options, expected in (
            ({CONF_UI_DEVICES: rows}, False),
            ({CONF_UI_DEVICES: rows, OPTION: 0}, False),
            ({CONF_UI_DEVICES: rows, OPTION: "5"}, False),
            ({CONF_UI_DEVICES: rows, OPTION: 5}, True),
        ):
            with self.subTest(options=options.get(OPTION)):
                created: list = []
                with patch.object(switch, "_async_register_ubiwizz_repeater_service"):
                    await switch.async_setup_entry(
                        self.hass, SimpleNamespace(options=options), created.extend
                    )
                self.assertEqual(len(created), 1)
                self.assertIs(created[0]._measurement_target is not None, expected)

    async def test_a_command_is_followed_by_one_read_after_the_delay(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        self.assertEqual(
            plug._measurement_target,
            d2_01.D201Target(tuple(PLUG), 0, "Plug", "D2-01-0B", True, True),
        )
        plug.turn_on()
        await asyncio.sleep(0)
        # Nothing but the command leaves before the delay has elapsed.
        self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]])
        await self._settle()
        self.assertEqual(
            _frames(self.dongle), [[0xD2, 0x01, 0x00], ENERGY_QUERY, POWER_QUERY]
        )
        # One read, not a poll: nothing follows it.
        await self._settle()
        self.assertEqual(len(self.dongle.sent), 3)
        # Switching off is followed by its own read.
        plug.turn_off()
        await self._settle()
        self.assertEqual(
            _frames(self.dongle)[3:], [[0xD2, 0x01, 0x00], ENERGY_QUERY, POWER_QUERY]
        )

    async def test_the_delay_armed_is_the_documented_three_seconds(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        cancel = Mock()
        with (
            patch.object(switch, "POST_COMMAND_READ_DELAY_SECONDS", 3.0),
            patch.object(switch, "async_call_later", return_value=cancel) as call_later,
        ):
            plug.turn_on()
            await asyncio.sleep(0)
            call_later.assert_called_once_with(
                self.hass,
                d2_01.POST_COMMAND_READ_DELAY_SECONDS,
                plug._measurement_read_due,
            )
            self.assertEqual(call_later.call_args.args[1], 3.0)
            # A newer command restarts the delay instead of adding a read.
            plug.turn_off()
            await asyncio.sleep(0)
            cancel.assert_called_once_with()
            self.assertEqual(call_later.call_count, 2)

    async def test_a_burst_of_commands_is_followed_by_a_single_read(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        timers = ManualTimers()
        with patch.object(switch, "async_call_later", timers):
            for command in (plug.turn_on, plug.turn_off, plug.turn_on):
                command()
                await asyncio.sleep(0)
            # Every command restarted the delay: the two earlier reads were
            # cancelled before they left, one is pending.
            self.assertEqual(
                [(timer.delay, timer.cancelled) for timer in timers.armed],
                [(self.DELAY, True), (self.DELAY, True), (self.DELAY, False)],
            )
            self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]] * 3)
            timers.fire()
            await self.hass.async_block_till_done()
        self.assertEqual(
            _frames(self.dongle),
            [[0xD2, 0x01, 0x00]] * 3 + [ENERGY_QUERY, POWER_QUERY],
        )
        self.assertEqual(timers.pending, [])

    async def test_a_read_still_queued_behind_the_runner_is_not_doubled(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        runner = d2_01.get_d2_01_runner(self.hass, "entry", self.dongle)
        timers = ManualTimers()
        with patch.object(switch, "async_call_later", timers):
            # Another pass holds the runner (the periodic read of many plugs,
            # a UTE association proof): the read of the first command waits.
            await runner._lock.acquire()
            try:
                plug.turn_on()
                await asyncio.sleep(0)
                timers.fire()
                await asyncio.sleep(0)
                waiting = plug._measurement_read_task
                self.assertFalse(waiting.done())
                # A second command, and its delay is over while that read is
                # still waiting: no second read is queued behind it.
                plug.turn_off()
                await asyncio.sleep(0)
                timers.fire()
                await asyncio.sleep(0)
                self.assertIs(plug._measurement_read_task, waiting)
                self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]] * 2)
            finally:
                runner._lock.release()
            await self.hass.async_block_till_done()
        # One read, sent after the second command: it covers both.
        self.assertEqual(
            _frames(self.dongle),
            [[0xD2, 0x01, 0x00]] * 2 + [ENERGY_QUERY, POWER_QUERY],
        )

    async def test_only_metering_actuators_get_a_read(self):
        rows = [
            # Metering profile without its sensor row.
            _switch(PLUG),
            # NodOn ASP-2-1-00: no metering, even with a sensor row.
            _switch(OTHER, eep="D2-01-0A", channel=1),
            _meter(OTHER, channel=1),
            # Ubiwizz D2-01-12 relay and a rocker-emulating row.
            _switch(THIRD, eep="D2-01-12"),
            _meter(THIRD),
            _switch(
                [0x05, 0x8F, 0x22, 0x36],
                eep=None,
                switch_type="RPS",
                actuator_profile="ubiwizz_ubid1507c",
            ),
        ]
        entities = self._entities(rows, measurement_read=True)
        self.assertEqual(len(entities), 4)
        for entity in entities:
            self.assertIsNone(entity._measurement_target)
            entity.turn_on()
        await self._settle()
        self.assertEqual(
            [packet.data[:2] for packet in self.dongle.sent],
            # Three D2 commands, then the rocker press and release.
            [[0xD2, 0x01]] * 3 + [[0xF6, 0x50], [0xF6, 0x00]],
        )

    async def test_a_rocker_row_on_the_identity_of_a_plug_gets_no_read(self):
        # Only a hand-edited storage could hold a rocker-emulating row on the
        # sender and channel of a metering plug. Its commands are RPS
        # telegrams, not D2 commands: they are never followed by a query.
        rows = [
            _switch(PLUG),
            _meter(PLUG),
            _switch(
                PLUG,
                eep=None,
                switch_type="RPS",
                actuator_profile="ubiwizz_ubid1507c",
            ),
        ]
        plug, rocker = self._entities(rows, measurement_read=True)
        self.assertIsNotNone(plug._measurement_target)
        self.assertIsNone(rocker._measurement_target)
        rocker.turn_on()
        await self._settle()
        self.assertEqual(
            [packet.data[:2] for packet in self.dongle.sent],
            [[0xF6, 0x50], [0xF6, 0x00]],
        )

    async def test_a_second_output_of_the_same_plug_is_read_on_its_own_channel(self):
        rows = [_switch(PLUG, channel=0), _switch(PLUG, channel=1), _meter(PLUG)]
        first, second = self._entities(rows, measurement_read=True)
        second.turn_on()
        await self._settle()
        self.assertEqual(
            _frames(self.dongle),
            [[0xD2, 0x01, 0x01], [0xD2, 0x06, 0x01], [0xD2, 0x06, 0x21]],
        )
        self.assertEqual(first._measurement_target.channel, 0)

    async def test_a_refused_command_arms_no_read(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        self.dongle.accept = False
        with self.assertRaises(HomeAssistantError):
            plug.turn_on()
        await self._settle()
        self.assertEqual(len(self.dongle.sent), 1)  # the refused command only
        self.assertIsNone(plug._measurement_read_timer)

    async def test_a_removed_entity_cancels_its_pending_read(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        plug.turn_on()
        await asyncio.sleep(0)
        self.assertIsNotNone(plug._measurement_read_timer)
        plug._disable_measurement_read()  # what async_on_remove runs
        self.assertIsNone(plug._measurement_read_timer)
        # A command that was still finishing in the executor arms nothing.
        plug._schedule_measurement_read()
        self.assertIsNone(plug._measurement_read_timer)
        await self._settle()
        self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]])

    async def test_an_unavailable_dongle_at_read_time_sends_nothing(self):
        (plug,) = self._entities([_switch(PLUG), _meter(PLUG)], measurement_read=True)
        plug.turn_on()
        await asyncio.sleep(0)
        self.dongle.available = False
        await self._settle()
        self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]])

    async def test_a_feedback_check_resend_restarts_the_delay(self):
        (plug,) = self._entities(
            [_switch(PLUG), _meter(PLUG)], feedback_check=True, measurement_read=True
        )
        # The verifier looks the device up when it gives up.
        dr.async_setup(self.hass)
        await dr.async_load(self.hass, load_empty=True)
        timers = ManualTimers()
        # No status feedback: the command is resent twice, then one read
        # follows the last resend -- never one read per attempt.
        with (
            patch.object(switch, "FEEDBACK_TIMEOUT_SECONDS", 0.01),
            patch.object(switch, "async_call_later", timers),
        ):
            plug.turn_on()
            # Waits for the verifier: the command, two resends, then it gives up.
            await self.hass.async_block_till_done()
            self.assertEqual(_frames(self.dongle), [[0xD2, 0x01, 0x00]] * 3)
            # The command and each resend armed the delay; only the last one
            # is still pending.
            self.assertEqual(
                [timer.cancelled for timer in timers.armed], [True, True, False]
            )
            timers.fire()
            await self.hass.async_block_till_done()
        self.assertEqual(
            _frames(self.dongle),
            [[0xD2, 0x01, 0x00]] * 3 + [ENERGY_QUERY, POWER_QUERY],
        )
        self.assertEqual(timers.pending, [])


if __name__ == "__main__":
    unittest.main()
