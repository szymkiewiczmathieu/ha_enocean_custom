"use strict";

const assert = require("node:assert/strict");

// The production file registers a custom element. Pure helpers and the stream
// contract are tested in Node with only these browser globals; no DOM
// implementation is needed.
let Panel;
global.HTMLElement = class {
  attachShadow() {}
};
global.customElements = {
  define(_name, constructor) {
    Panel = constructor;
  },
};

const logic = require("../custom_components/enocean_custom/www/enocean-custom-panel.js");
const NOW = Date.parse("2026-11-05T12:00:00.000Z");

assert.equal(logic.MAX_TELEGRAMS, 100);
assert.equal(logic.signalLevel(null), 0);
assert.equal(logic.signalLevel(-45), 4);
assert.equal(logic.signalLevel(-60), 4);
assert.equal(logic.signalLevel(-61), 3);
assert.equal(logic.signalLevel(-72), 3);
assert.equal(logic.signalLevel(-73), 2);
assert.equal(logic.signalLevel(-85), 2);
assert.equal(logic.signalLevel(-86), 1);
assert.equal(logic.signalTone(-60), "good");
assert.equal(logic.signalTone(-80), "warning");
assert.equal(logic.signalTone(-95), "critical");
assert.equal(logic.signalLabel(-45), "Excellent");
assert.equal(logic.signalLabel(-65), "Good");
assert.equal(logic.signalLabel(-80), "Fair");
assert.equal(logic.signalLabel(-95), "Weak");
assert.equal(logic.rssi(-45), "−45 dBm");
assert.equal(logic.rssi(0), "0 dBm");
assert.equal(logic.rssi(null), "—");
assert.equal(logic.repeaterLabel(0), null);
assert.equal(logic.repeaterLabel(1), "via 1 repeater");
assert.equal(logic.repeaterLabel(2), "via 2 repeaters");
assert.equal(logic.telegramHopLabel(null), "hops —");
assert.equal(logic.telegramHopLabel(0), "direct");
assert.equal(logic.telegramHopLabel(1), "1 hop");
assert.equal(logic.telegramHopLabel(2), "2 hops");

assert.equal(logic.deviceIcon(["sensor"], "A5-02-05"), "thermometer");
assert.equal(logic.deviceIcon(["sensor"], "A5-04-01"), "thermometer");
assert.equal(logic.deviceIcon(["sensor"], "A5-10-03"), "thermometer");
assert.equal(logic.deviceIcon(["binary_sensor"], "D5-00-01"), "contact");
assert.equal(logic.deviceIcon(["binary_sensor"], "F6-10-00"), "contact");
assert.equal(logic.deviceIcon(["sensor"], "A5-14-01"), "contact");
assert.equal(logic.deviceIcon(["switch"], "F6-02-01"), "rocker");
assert.equal(logic.deviceIcon(["cover"], "D2-05-00"), "cover");
assert.equal(logic.deviceIcon(["switch"], "D2-01-12"), "socket");
assert.equal(logic.deviceIcon(["light"], "D2-01-12"), "light");
assert.equal(logic.deviceIcon(["switch"], null), "socket");
assert.equal(logic.deviceIcon(["light"], null), "light");
assert.equal(logic.deviceIcon(["climate"], "A5-20-04"), "climate");
assert.equal(logic.deviceIcon(["sensor"], null), "radio");
assert.equal(logic.deviceIcon(["cover"], null), "radio");
assert.equal(logic.deviceIcon(["sensor"], "D2-01-12"), "socket");

assert.equal(logic.relativeTime(null, NOW), "Never observed");
assert.equal(logic.relativeTime(NOW - 8000, NOW), "8s ago");
assert.equal(logic.relativeTime(NOW - 3 * 3600000, NOW), "3h ago");
assert.equal(logic.relativeTime(NOW - 2 * 86400000, NOW), "2d ago");

assert.deepEqual(logic.freshness(NOW - 30000, NOW), {
  text: "Just now",
  tone: "fresh",
  active: true,
  silent: false,
});
assert.deepEqual(logic.freshness(NOW - 3 * 3600000, NOW), {
  text: "3h ago",
  tone: "fresh",
  active: false,
  silent: true,
});
assert.deepEqual(logic.freshness(NOW - 8 * 3600000, NOW), {
  text: "Silent for 8h",
  tone: "warning",
  active: false,
  silent: true,
});
assert.deepEqual(logic.freshness(NOW - 2 * 86400000, NOW), {
  text: "Silent for 2d",
  tone: "critical",
  active: false,
  silent: true,
});
assert.equal(logic.freshness(null, NOW).tone, "critical");
assert.equal(logic.freshness(null, NOW).silent, true);
assert.equal(logic.deviceAccent({ available: true, last_seen: NOW - 30000 }, NOW), "neutral");
assert.equal(logic.deviceAccent({ available: true, last_seen: NOW - 8 * 3600000 }, NOW), "warning");
assert.equal(logic.deviceAccent({ available: true, last_seen: NOW - 2 * 86400000 }, NOW), "critical");
assert.equal(logic.deviceAccent({ available: false, last_seen: NOW - 30000 }, NOW), "critical");
assert.equal(logic.deviceAccent({ last_seen: NOW - 30000 }, NOW), "neutral");

assert.deepEqual(logic.stateDisplay({
  available: true, state: "21.4", unit: "°C", last_seen: NOW - 30000,
}, NOW), { text: "21.4 °C", tone: "neutral", stale: false });
assert.deepEqual(logic.stateDisplay({
  available: true, state: "21.4", unit: "°C", last_seen: NOW - 2 * 86400000,
}, NOW), { text: "21.4 °C · last known", tone: "neutral", stale: true });
assert.deepEqual(logic.stateDisplay({
  available: true, state: "21.4", last_seen: NOW - 30000,
}, NOW), { text: "21.4", tone: "neutral", stale: false });
assert.deepEqual(logic.stateDisplay({
  available: false, state: "unavailable", unit: "°C", last_seen: NOW - 30000,
}, NOW), { text: "Unavailable", tone: "critical", stale: false });

let activity = [];
activity = logic.recordActivitySample(activity, 100, NOW - 120000);
activity = logic.recordActivitySample(activity, 160, NOW - 60000);
assert.equal(logic.activityBuckets(activity, NOW).ready, false);
activity = logic.recordActivitySample(activity, 280, NOW);
const buckets = logic.activityBuckets(activity, NOW);
assert.equal(buckets.ready, true);
assert.equal(buckets.values.length, 30);
assert.equal(buckets.values[28], 60);
assert.equal(buckets.values[29], 120);
assert.ok(buckets.values.slice(0, 28).every((value) => value === 0));
const reset = logic.activityBuckets([
  { count: 500, at: NOW - 120000 },
  { count: 20, at: NOW - 60000 },
  { count: 40, at: NOW },
], NOW);
assert.equal(reset.ready, true);
assert.equal(reset.values[28], 0);
assert.equal(reset.values[29], 20);
let bounded = [];
for (let index = 0; index < 130; index += 1) {
  bounded = logic.recordActivitySample(bounded, index, NOW + index * 1000);
}
assert.equal(bounded.length, 120);
assert.equal(bounded[0].count, 10);

assert.equal(logic.averageRssi([
  { last_rssi_dbm: -45 },
  { last_rssi_dbm: null },
  { last_rssi_dbm: -75 },
]), -60);
assert.equal(logic.averageRssi([{ last_rssi_dbm: null }]), null);
assert.equal(logic.rorgName("0xF6"), "RPS");
assert.equal(logic.rorgName("0xD5"), "1BS");
assert.equal(logic.rorgName("0xA5"), "4BS");
assert.equal(logic.rorgName("0xD2"), "VLD");
assert.equal(logic.rorgName("0xD4"), "Other");
assert.equal(logic.primaryPlatform(["binary_sensor", "cover"]), "cover");
assert.equal(logic.primaryPlatform(["switch"]), "switch");
assert.equal(logic.primaryPlatform([]), "other");

const entries = [
  { name: "Living room light", configured: true, last_seen: NOW - 1000,
    sender: "masked", eep: "D2-01-01", platforms: ["light"], state: "on" },
  { name: "Attic sensor", configured: true, last_seen: NOW - 2 * 86400000,
    sender: "masked", eep: "A5-02-05", platforms: ["sensor"], state: "20" },
  { name: "Observed transmitter", configured: false, last_seen: NOW - 1000,
    sender: "masked", eep: null, platforms: [], state: null, rorgs: ["0xF6"] },
];
assert.equal(logic.filterEntries(entries, "", "all", NOW).length, 3);
assert.equal(logic.filterEntries(entries, "", "active", NOW).length, 2);
assert.equal(logic.filterEntries(entries, "", "silent", NOW).length, 1);
assert.equal(logic.filterEntries(entries, "", "unconfigured", NOW).length, 1);
assert.equal(logic.filterEntries(entries, "attic", "all", NOW).length, 1);
assert.equal(logic.filterEntries(entries, "a5-02", "all", NOW).length, 1);
assert.equal(logic.filterEntries(entries, "missing", "all", NOW).length, 0);

// 2.18.0: one card per module, one line per configured row (relay output).
const twoChannel = {
  configured: true,
  available: true,
  platforms: ["switch"],
  eep: "D2-01-12",
  last_seen: NOW - 30000,
  channels: [
    { name: "Hall", platform: "switch", channel: 0, entity_id: "switch.hall", state: "on", unit: null },
    { name: "Hall Canal 2", platform: "switch", channel: 1, entity_id: "switch.hall_2", state: "off", unit: null },
  ],
};
assert.equal(logic.deviceChannels(twoChannel).length, 2);
assert.deepEqual(logic.deviceChannels({}), []);
assert.deepEqual(logic.deviceChannels({ channels: [null, "x", { name: "ok" }] }), [{ name: "ok" }]);
assert.equal(logic.channelLabel(twoChannel.channels[0]), "Channel 1");
assert.equal(logic.channelLabel(twoChannel.channels[1]), "Channel 2");
assert.equal(logic.channelLabel({ platform: "binary_sensor", channel: 0 }), null);
assert.equal(logic.channelLabel({ platform: "switch", channel: null }), null);
assert.equal(logic.channelLabel({ platform: "switch", channel: true }), null);
assert.deepEqual(logic.channelStateDisplay(twoChannel, twoChannel.channels[1], NOW), {
  text: "Off", tone: "neutral", stale: false,
});
assert.deepEqual(logic.channelStateDisplay(twoChannel, twoChannel.channels[0], NOW), {
  text: "On", tone: "good", stale: false,
});
assert.equal(
  logic.channelStateDisplay({ ...twoChannel, available: false }, twoChannel.channels[0], NOW).text,
  "Unavailable",
);
assert.equal(logic.filterEntries([twoChannel], "switch.hall_2", "all", NOW).length, 1);
assert.equal(logic.filterEntries([twoChannel], "canal 2", "all", NOW).length, 1);

// An actuator that has not transmitted since start-up is expected, not a fault.
const quietRelay = { configured: true, available: true, platforms: ["switch"], last_seen: null };
assert.equal(logic.deviceAccent(quietRelay, NOW), "neutral");
assert.match(logic.silenceNote(quietRelay), /only when an output changes/);
const quietSensor = { configured: true, available: true, platforms: ["binary_sensor"], last_seen: null };
assert.equal(logic.deviceAccent(quietSensor, NOW), "critical");
assert.equal(logic.silenceNote(quietSensor), "Not heard since the integration started.");
assert.equal(logic.silenceNote({ ...quietRelay, last_seen: NOW - 1000 }), null);
assert.equal(logic.silenceNote({ configured: false, platforms: [], last_seen: null }), null);

// Section counts: wall rockers (binary_sensor rows) get their own group
// instead of being filed under sensors while "Switches" held only relays.
assert.equal(logic.deviceGroup({ configured: true, platforms: ["binary_sensor"], eep: "F6-02-01" }), "rocker");
assert.equal(
  logic.deviceGroup({ configured: true, platforms: ["binary_sensor"], eep: null, device_class: null }),
  "rocker",
);
assert.equal(
  logic.deviceGroup({ configured: true, platforms: ["binary_sensor"], eep: null, device_class: "window" }),
  "binary_sensor",
);
assert.equal(logic.deviceGroup({ configured: true, platforms: ["binary_sensor"], eep: null }), "binary_sensor");
assert.equal(logic.deviceGroup({ configured: true, platforms: ["binary_sensor"], eep: "D5-00-01" }), "binary_sensor");
assert.equal(logic.deviceGroup({ configured: true, platforms: ["switch"], eep: "D2-01-12" }), "switch");
assert.equal(logic.deviceGroup({ configured: true, platforms: ["sensor"], eep: "A5-02-05" }), "binary_sensor");
assert.equal(logic.deviceGroup({ configured: false, platforms: [] }), "unconfigured");

async function testTelegramStreamUsesConnectionApi() {
  const panel = new Panel();
  panel._render = () => {};

  let receiveTelegram;
  let subscription;
  let subscriptionOptions;
  let unsubscribeCalls = 0;
  const telegram = { sender: "••:••:••:••", simulated: true };
  const hass = {
    async callWS() {},
    connection: {
      async subscribeMessage(callback, message, options) {
        receiveTelegram = callback;
        subscription = message;
        subscriptionOptions = options;
        return async () => {
          unsubscribeCalls += 1;
        };
      },
    },
  };
  assert.equal(hass.subscribeMessage, undefined);

  panel.hass = hass;
  await panel._startStream();
  assert.equal(panel._error, "");
  assert.equal(panel._streamActive, true);
  assert.deepEqual(subscription, {
    type: "enocean_custom/telegram_stream/subscribe",
    anonymize: true,
  });
  assert.deepEqual(subscriptionOptions, { resubscribe: true });
  assert.equal(typeof panel._streamUnsubscribe, "function");

  receiveTelegram(telegram);
  assert.deepEqual(panel._telegrams, [telegram]);

  panel._stopStream();
  assert.equal(unsubscribeCalls, 1);
  assert.equal(panel._streamActive, false);
  assert.equal(panel._streamUnsubscribe, null);

}

// Issue #14: "Open commissioning" and "Adopt" used to call the
// enocean_custom.learn action, opening an invisible 60-second learn window
// that made the options flow abort with "already in progress".
assert.equal(logic.INTEGRATION_PAGE, "/config/integrations/integration/enocean_custom");
assert.equal(logic.adoptableSender("05:8F:22:33"), "05:8F:22:33");
for (const rejected of [
  "••:••:••:••", "", null, undefined, 0x058f2233, "058F2233", "05:8F:22",
  "05:8F:22:33:44", "05:8f:22:33", "05:8F:22:3G", " 05:8F:22:33", "05:8F:22:33\n",
  "05-8F-22-33", "<img src=x onerror=alert(1)>", ["05:8F:22:33"],
]) {
  assert.equal(logic.adoptableSender(rejected), null, String(rejected));
}
assert.equal(logic.panelMessage(new Error("  Refused  "), "fallback"), "Refused");
assert.equal(logic.panelMessage({}, "fallback"), "fallback");
assert.equal(logic.panelMessage(null, "fallback"), "fallback");
assert.equal(logic.panelMessage({ message: { html: "<b>" } }, "fallback"), "fallback");
assert.equal(logic.panelMessage({ message: "x".repeat(5000) }, "fallback").length, 300);

function harness({ callWS } = {}) {
  const calls = { ws: [], service: [], navigation: [], events: [], renders: 0 };
  global.window = {
    history: { pushState: (_state, _title, url) => calls.navigation.push(url) },
    dispatchEvent: (event) => calls.events.push(event.type),
  };
  const panel = new Panel();
  panel._render = () => {
    calls.renders += 1;
  };
  panel.hass = {
    async callWS(message) {
      calls.ws.push(message);
      return callWS ? callWS(message) : { prefilled: true };
    },
    async callService(...args) {
      calls.service.push(args);
    },
    connection: {},
  };
  const click = (dataset) => panel._onClick({ target: { closest: () => ({ dataset }) } });
  return { panel, calls, click };
}

async function testOpenCommissioningOnlyNavigates() {
  const { calls, click } = harness();
  await click({ action: "commissioning" });
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.ws, []);
  assert.deepEqual(calls.navigation, [logic.INTEGRATION_PAGE]);
  assert.deepEqual(calls.events, ["location-changed"]);
}

async function testAdoptPrefillsTheObservedSenderWithoutLearning() {
  const { panel, calls, click } = harness();
  await click({ action: "adopt", sender: "01:02:03:04" });
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.ws, [{ type: "enocean_custom/adopt", sender: "01:02:03:04" }]);
  assert.deepEqual(calls.navigation, [logic.INTEGRATION_PAGE]);
  assert.equal(panel._error, "");
  assert.equal(panel._notice, "");
}

async function testAdoptWithMaskedOrForgedSenderStaysLocal() {
  for (const sender of [undefined, "••:••:••:••", "01:02:03:04; DROP", "<svg onload=1>"]) {
    const { panel, calls, click } = harness();
    await click({ action: "adopt", sender });
    assert.deepEqual(calls.service, []);
    assert.deepEqual(calls.ws, []);
    assert.deepEqual(calls.navigation, []);
    assert.match(panel._notice, /Show IDs/);
    assert.equal(panel._error, "");
    assert.equal(calls.renders, 1);
  }
}

async function testAdoptRefusalIsShownAndDoesNotNavigate() {
  const { panel, calls, click } = harness({
    callWS() {
      throw { code: "sender_already_configured", message: "This transmitter is already configured" };
    },
  });
  await click({ action: "adopt", sender: "01:02:03:04" });
  assert.deepEqual(calls.navigation, []);
  assert.deepEqual(calls.service, []);
  assert.equal(panel._error, "This transmitter is already configured");
  assert.equal(panel._adopting, false);
}

(async () => {
  await testTelegramStreamUsesConnectionApi();
  await testOpenCommissioningOnlyNavigates();
  await testAdoptPrefillsTheObservedSenderWithoutLearning();
  await testAdoptWithMaskedOrForgedSenderStaysLocal();
  await testAdoptRefusalIsShownAndDoesNotNavigate();
  console.log("PANEL_LOGIC_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
