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

// 2.20.0: the panel speaks the user's language. English is the reference and
// the fallback; every helper above still answers in English by default.
const en = logic.translator("en");
const fr = logic.translator("fr");
assert.equal(logic.panelLanguage({ locale: { language: "fr" } }), "fr");
assert.equal(logic.panelLanguage({ language: "fr-CA" }), "fr");
assert.equal(logic.panelLanguage({ language: "FR_be" }), "fr");
assert.equal(logic.panelLanguage({ locale: { language: "de" }, language: "fr" }), "en");
for (const hass of [undefined, null, {}, { language: 7 }, { language: "constructor" }, { language: "__proto__" }]) {
  assert.equal(logic.panelLanguage(hass), "en");
}
assert.equal(en("tab.nearby"), "Add");
assert.equal(fr("tab.nearby"), "Ajouter");
assert.equal(logic.translator("xx")("tab.devices"), "Devices");
assert.equal(logic.translator("constructor")("tab.devices"), "Devices");
assert.equal(fr("no.such.key"), "no.such.key");
assert.equal(fr("constructor"), "constructor");
assert.equal(fr("results", { shown: 2, total: 5 }), "2 sur 5 affichés");
// A value that was not given stays visible instead of printing "undefined".
assert.equal(fr("results", { shown: 2 }), "2 sur {total} affichés");
assert.deepEqual(Object.keys(logic.STRINGS).sort(), ["en", "fr"]);
assert.deepEqual(Object.keys(logic.STRINGS.fr).sort(), Object.keys(logic.STRINGS.en).sort());
const placeholders = (text) => (text.match(/\{\w+\}/g) || []).sort().join();
for (const [key, text] of Object.entries(logic.STRINGS.en)) {
  const translated = logic.STRINGS.fr[key];
  assert.equal(typeof text, "string", key);
  assert.ok(text.trim() && translated.trim(), key);
  assert.equal(placeholders(translated), placeholders(text), key);
  // Texts are written with textContent: none may look like markup.
  assert.ok(!/[<>]/.test(text.replace("Active < 1 hour", "")) && !/[<>]/.test(translated.replace("Actifs < 1 heure", "")), key);
}
assert.deepEqual(logic.TABS, ["devices", "nearby", "telegrams", "gateway"]);
assert.deepEqual(logic.FILTERS, ["all", "attention", "active", "silent"]);
for (const tab of logic.TABS) assert.notEqual(fr(`tab.${tab}`), `tab.${tab}`);
for (const filter of logic.FILTERS) assert.notEqual(fr(`filter.${filter}`), `filter.${filter}`);

assert.equal(logic.plural(en, "packets", 1), "1 message");
assert.equal(logic.plural(en, "packets", 0), "0 messages");
assert.equal(logic.plural(en, "packets", 2), "2 messages");
// French counts zero as singular.
assert.equal(logic.plural(fr, "packets", 0), "0 message");
assert.equal(logic.plural(fr, "packets", 9288, { n: "9 288" }), "9 288 messages");
assert.equal(logic.plural(fr, "add.since", 0), "Aucun message radio reçu depuis l'ouverture");
assert.equal(logic.plural(fr, "add.since", 1), "1 message radio reçu depuis l'ouverture");
assert.equal(logic.plural(en, "status.devices", 0), "No device yet");

assert.equal(logic.relativeTime(null, NOW, fr), "Jamais entendu");
assert.equal(logic.relativeTime(NOW - 8000, NOW, fr), "il y a 8 s");
assert.equal(logic.relativeTime(NOW - 3 * 3600000, NOW, fr), "il y a 3 h");
assert.equal(logic.relativeTime(NOW - 2 * 86400000, NOW, fr), "il y a 2 j");
assert.equal(logic.freshness(NOW - 30000, NOW, fr).text, "À l'instant");
assert.deepEqual(logic.freshness(NOW - 8 * 3600000, NOW, fr), {
  text: "Silencieux depuis 8 h", tone: "warning", active: false, silent: true,
});
assert.equal(logic.signalLabel(-65, fr), "Bon");
assert.equal(logic.signalLabel(null, fr), "Pas de mesure");
assert.equal(logic.repeaterLabel(1, fr), "via 1 répéteur");
assert.equal(logic.repeaterLabel(2, fr), "via 2 répéteurs");
assert.equal(logic.telegramHopLabel(0, fr), "direct");
assert.equal(logic.telegramHopLabel(2, fr), "2 sauts");
assert.equal(logic.channelLabel(twoChannel.channels[1], fr), "Canal 2");
assert.deepEqual(logic.channelStateDisplay(twoChannel, twoChannel.channels[0], NOW, fr), {
  text: "Allumé", tone: "good", stale: false,
});
assert.equal(
  logic.stateDisplay({ available: true, state: "21.4", unit: "°C", last_seen: NOW - 2 * 86400000 }, NOW, fr).text,
  "21.4 °C · dernière valeur connue",
);
assert.equal(logic.stateDisplay({ available: false, state: "on", last_seen: NOW }, NOW, fr).text, "Indisponible");
// A state the table does not know keeps the generic wording, in any language.
assert.equal(logic.stateDisplay({ available: true, state: "battery_low", last_seen: NOW }, NOW, fr).text, "Battery low");
assert.equal(logic.stateDisplay({ available: true, state: "constructor", last_seen: NOW }, NOW, fr).text, "Constructor");
assert.match(logic.silenceNote(quietRelay, fr), /lorsqu'une sortie change/);

// A refusal the backend names by code reads in the user's language; any
// other error keeps the backend's own bounded text.
const refused = { code: "sender_already_configured", message: "This transmitter is already configured" };
assert.equal(logic.refusalMessage(refused, "fallback"), "This transmitter is already configured");
assert.equal(logic.refusalMessage(refused, "fallback", fr), "Cet appareil est déjà configuré.");
assert.equal(logic.refusalMessage({ code: "gateway_not_loaded" }, "fallback", fr), "La passerelle EnOcean n'est pas chargée.");
assert.equal(logic.refusalMessage({ code: "unknown_code", message: " Boom " }, "fallback", fr), "Boom");
assert.equal(logic.refusalMessage({ code: "constructor" }, "fallback", fr), "fallback");
assert.equal(logic.refusalMessage(null, "fallback", fr), "fallback");

// 2.20.0: one verdict per device. A wall switch, a remote, a window handle,
// a relay or a plug only transmits when it is used: its silence is never an
// alarm. Before, 61 of the 102 cards of a real installation were flagged.
const context = { gatewayHealthy: true, listeningSince: new Date(NOW - 30 * 60000).toISOString() };
const base = { configured: true, available: true, last_rssi_dbm: -70 };
const rocker = { ...base, platforms: ["binary_sensor"], eep: null, device_class: null, last_seen: NOW - 9 * 3600000 };
const relay = { ...base, platforms: ["switch"], eep: "D2-01-12", last_seen: NOW - 3 * 86400000 };
const handle = { ...base, platforms: ["sensor"], eep: "F6-10-00", device_class: "windowhandle", last_seen: NOW - 2 * 86400000 };
const smoke = { ...base, platforms: ["binary_sensor"], eep: "F6-05-02", device_class: "smoke", last_seen: NOW - 5 * 86400000 };
const meteringPlug = { ...base, platforms: ["sensor", "switch"], eep: "D2-01-0B", last_seen: NOW - 86400000 };
for (const quiet of [rocker, relay, handle, smoke, meteringPlug]) {
  assert.equal(logic.reportsByItself(quiet), false);
  assert.deepEqual(logic.deviceHealth(quiet, NOW, context), { level: "ok", reason: null, duration: null });
  assert.equal(logic.needsAttention(quiet, NOW, context), false);
}
assert.deepEqual(
  logic.deviceHealth({ ...relay, last_seen: null, last_rssi_dbm: null }, NOW, context),
  { level: "info", reason: "never_actuator", duration: null },
);
assert.deepEqual(
  logic.deviceHealth({ ...rocker, last_seen: null, last_rssi_dbm: null }, NOW, context),
  { level: "info", reason: "never_event", duration: null },
);
// Sensors, contacts and valves report on a timer: there silence means something.
const thermometer = { ...base, platforms: ["sensor"], eep: "A5-02-05", device_class: "temperature" };
assert.equal(logic.reportsByItself(thermometer), true);
assert.equal(logic.reportsByItself({ ...base, platforms: ["binary_sensor"], eep: "D5-00-01" }), true);
assert.equal(logic.reportsByItself({ ...base, platforms: ["climate"], eep: null }), true);
assert.equal(logic.reportsByItself({ ...base, platforms: ["sensor"], eep: null, device_class: "temperature" }), true);
assert.equal(logic.reportsByItself({ ...base, platforms: ["sensor"], eep: null, device_class: "powersensor" }), true);
assert.equal(logic.reportsByItself({ ...base, platforms: ["sensor"], eep: null, device_class: "windowhandle" }), false);
assert.equal(logic.reportsByItself({ ...base, platforms: ["binary_sensor"], eep: null, device_class: "window" }), false);
assert.equal(logic.reportsByItself({ ...base, platforms: ["light"], eep: "A5-38-08" }), false);
assert.deepEqual(logic.deviceHealth({ ...thermometer, last_seen: NOW - 3 * 3600000 }, NOW, context), {
  level: "ok", reason: null, duration: null,
});
assert.deepEqual(logic.deviceHealth({ ...thermometer, last_seen: NOW - 8 * 3600000 }, NOW, context), {
  level: "warning", reason: "silent_warning", duration: 8 * 3600000,
});
assert.deepEqual(logic.deviceHealth({ ...thermometer, last_seen: NOW - 2 * 86400000 }, NOW, context), {
  level: "critical", reason: "silent_critical", duration: 2 * 86400000,
});
// Never heard is "not yet" just after a start, and a fault hours later.
const unheard = { ...thermometer, last_seen: null, last_rssi_dbm: null };
assert.deepEqual(logic.deviceHealth(unheard, NOW, context), { level: "info", reason: "never_periodic", duration: null });
assert.deepEqual(logic.deviceHealth(unheard, NOW, {}), { level: "info", reason: "never_periodic", duration: null });
assert.equal(
  logic.deviceHealth(unheard, NOW, { ...context, listeningSince: new Date(NOW - 8 * 3600000).toISOString() }).reason,
  "silent_warning",
);
assert.equal(
  logic.deviceHealth(unheard, NOW, { ...context, listeningSince: new Date(NOW - 3 * 86400000).toISOString() }).level,
  "critical",
);
// A weak last signal is worth a look whatever the device is.
assert.deepEqual(logic.deviceHealth({ ...rocker, last_rssi_dbm: -90 }, NOW, context), {
  level: "warning", reason: "weak_signal", duration: null,
});
assert.equal(logic.deviceHealth({ ...thermometer, last_seen: NOW - 60000, last_rssi_dbm: -90 }, NOW, context).reason, "weak_signal");
assert.equal(logic.deviceHealth({ ...thermometer, last_seen: NOW - 8 * 3600000, last_rssi_dbm: -90 }, NOW, context).reason, "silent_warning");
assert.equal(logic.deviceHealth({ ...rocker, last_seen: null, last_rssi_dbm: -90 }, NOW, context).reason, "never_event");
// With the dongle down every device is unavailable for the same reason.
assert.deepEqual(logic.deviceHealth(rocker, NOW, { gatewayHealthy: false }), {
  level: "critical", reason: "gateway_down", duration: null,
});
assert.equal(logic.deviceHealth({ ...rocker, available: false }, NOW, context).reason, "gateway_down");
assert.equal(logic.healthNote(logic.deviceHealth(rocker, NOW, context)), null);
assert.match(logic.healthNote(logic.deviceHealth({ ...thermometer, last_seen: NOW - 8 * 3600000 }, NOW, context)), /^Silent for 8h,/);
assert.match(logic.healthNote(logic.deviceHealth({ ...thermometer, last_seen: NOW - 2 * 86400000 }, NOW, context), fr), /^Silencieux depuis 2 j\./);
assert.match(logic.healthNote(logic.deviceHealth({ ...relay, last_seen: null }, NOW, context), fr), /Normal pour un relais ou une prise/);
assert.ok(!logic.healthNote(logic.deviceHealth({ ...rocker, last_rssi_dbm: -90 }, NOW, context), fr).includes("{"));

const fleet = [
  { ...rocker, name: "Zone rocker" },
  { ...thermometer, name: "Attic", last_seen: NOW - 2 * 86400000 },
  { ...relay, name: "boiler" },
  { ...thermometer, name: "Cellar", last_seen: NOW - 8 * 3600000 },
  { ...relay, name: "Attic fan 10" },
  { ...relay, name: "Attic fan 9" },
];
assert.deepEqual(logic.filterEntries(fleet, "", "attention", NOW, context).map((device) => device.name), ["Attic", "Cellar"]);
assert.equal(logic.filterEntries(fleet, "attic", "attention", NOW, context).length, 1);
// Problems first, then by name, numbers in their natural order.
assert.deepEqual(
  logic.sortDevices(fleet, NOW, context, "en").map((device) => device.name),
  ["Attic", "Cellar", "Attic fan 9", "Attic fan 10", "boiler", "Zone rocker"],
);
assert.equal(fleet[0].name, "Zone rocker");

// 2.20.0: the Add tab lists what was heard since it was opened. A
// transmitter is followed by the reference the backend hands out, never by
// its ID, so this works while IDs are masked.
const REF = (value) => value.toString(16).padStart(16, "0");
assert.equal(logic.adoptableReference(REF(0xabc)), REF(0xabc));
for (const rejected of [
  "", null, undefined, 0x1234, "0123456789abcde", "0123456789abcdef0", "0123456789ABCDEF",
  "0123456789abcdeg", " 0123456789abcdef", "0123456789abcdef\n", "01:02:03:04", "••:••:••:••",
  "<img src=x onerror=alert(1)>", [REF(1)],
]) {
  assert.equal(logic.adoptableReference(rejected), null, String(rejected));
}
const inbox = [
  { ref: REF(1), configured: false, name: null, packet_count: 7, last_rssi_dbm: -52, rorgs: ["0xF6"] },
  { ref: REF(2), configured: true, name: "Hall", packet_count: 40, last_rssi_dbm: -60, rorgs: ["0xF6"] },
  { ref: REF(3), configured: false, name: null, packet_count: 3, last_rssi_dbm: -90, rorgs: ["0xA5"] },
  { ref: REF(5), configured: false, name: null, packet_count: 9, last_rssi_dbm: null, rorgs: ["0xD2"] },
];
const opened = logic.addBaseline(inbox);
assert.deepEqual(opened, { [REF(1)]: 7, [REF(2)]: 40, [REF(3)]: 3, [REF(5)]: 9 });
// Nothing heard yet: nothing to show as new. What is not configured and
// was only heard earlier is kept aside, strongest signal first.
let split = logic.addTabRows(inbox, opened, []);
assert.deepEqual(split.live, []);
assert.deepEqual(split.order, []);
assert.deepEqual(split.earlier.map((row) => row.ref), [REF(1), REF(3), REF(5)]);
// A new wall switch is pressed twice, a configured one once, and a far
// sensor talks once: what can be added comes first, the nearest first.
const pressed = [
  inbox[0],
  { ...inbox[1], packet_count: 41 },
  { ...inbox[2], packet_count: 4 },
  inbox[3],
  { ref: REF(4), configured: false, name: null, packet_count: 2, last_rssi_dbm: -57, rorgs: ["0xF6"] },
];
split = logic.addTabRows(pressed, opened, []);
assert.deepEqual(split.live.map((row) => [row.ref, row.heard]), [[REF(4), 2], [REF(3), 1], [REF(2), 1]]);
assert.deepEqual(split.order, [REF(4), REF(3), REF(2)]);
assert.deepEqual(split.earlier.map((row) => row.ref), [REF(1), REF(5)]);
assert.equal(split.live[2].name, "Hall");
// A card never moves once shown: counters go up in place and a transmitter
// heard later goes below, however strong it is.
const later = [
  { ...inbox[0], packet_count: 8 },
  { ...inbox[1], packet_count: 41 },
  { ...inbox[2], packet_count: 9 },
  inbox[3],
  { ...pressed[4], packet_count: 6 },
];
const again = logic.addTabRows(later, opened, split.order);
assert.deepEqual(again.live.map((row) => [row.ref, row.heard]), [[REF(4), 6], [REF(3), 6], [REF(2), 1], [REF(1), 1]]);
assert.deepEqual(again.earlier.map((row) => row.ref), [REF(5)]);
assert.deepEqual(split.order, [REF(4), REF(3), REF(2)]);
// Evicted from the inbox then heard again, a transmitter restarts at one.
assert.deepEqual(
  logic.addTabRows([{ ...inbox[0], packet_count: 2 }], opened, []).live.map((row) => row.heard),
  [2],
);
// A row without a well-formed reference is never shown as heard just now.
const unnamed = [{ ref: "01:02:03:04", configured: false, packet_count: 50 }, { configured: false, packet_count: 50 }];
assert.deepEqual(logic.addBaseline(unnamed), {});
assert.deepEqual(logic.addTabRows(unnamed, {}, []).live, []);
assert.equal(logic.addTabRows(unnamed, {}, []).earlier.length, 2);
assert.deepEqual(logic.addTabRows(null, null, null), { live: [], earlier: [], order: [] });
assert.deepEqual(logic.addBaseline(undefined), {});

assert.equal(logic.transmitterKind(["0xF6"]), "rps");
assert.equal(logic.transmitterKind(["0xD5"]), "1bs");
assert.equal(logic.transmitterKind(["0xA5"]), "4bs");
assert.equal(logic.transmitterKind(["0xF6", "0xD2"]), "vld");
assert.equal(logic.transmitterKind(["0xD4"]), "other");
assert.equal(logic.transmitterKind(null), "other");
for (const kind of ["rps", "1bs", "4bs", "vld", "other"]) {
  assert.notEqual(fr(`add.kind.${kind}`), `add.kind.${kind}`);
  assert.notEqual(fr(`add.short.${kind}`), `add.short.${kind}`);
}
assert.equal(logic.asksForPairing(["0xD2", "0xD4"]), true);
assert.equal(logic.asksForPairing(["0xD2"]), false);
assert.equal(logic.asksForPairing(undefined), false);

// A periodic read draws the panel again only when what it read changed.
const view = (overrides = {}) => ({
  devices: [{ name: "Hall", sender: "••:••:••:••", state: "off", unit: null, available: true, last_seen: null,
    packet_count: 0, last_rssi_dbm: null, last_repeater_count: null, channels: [], ...overrides.device }],
  nearby: [{ ...inbox[0], sender: "••:••:••:••", ...overrides.nearby }],
  gateway: { available: true, worker_alive: true, received_radio_packets: 10, last_packet_at: null,
    last_error: null, base_id: "••:••:••:••", repeater: { enabled: false, level: 1 }, ...overrides.gateway },
  stream: { enabled: false, size: 0 },
  simulation_allowed: false,
});
assert.equal(logic.snapshotSignature(null), "");
assert.equal(logic.snapshotSignature(view()), logic.snapshotSignature(view()));
for (const change of [
  { device: { state: "on" } }, { device: { name: "Hall 2" } }, { device: { packet_count: 1 } },
  { device: { channels: [{ state: "on" }] } }, { nearby: { packet_count: 8 } }, { nearby: { configured: true } },
  { gateway: { received_radio_packets: 11 } }, { gateway: { available: false } }, { gateway: { last_error: "x" } },
]) {
  assert.notEqual(logic.snapshotSignature(view(change)), logic.snapshotSignature(view()), JSON.stringify(change));
}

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

// 2.20.0: while IDs are masked the transmitter is named by its reference.
async function testAdoptByReferenceWorksWhileIdsAreMasked() {
  const { panel, calls, click } = harness();
  await click({ action: "adopt", ref: REF(4), sender: undefined });
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.ws, [{ type: "enocean_custom/adopt", ref: REF(4) }]);
  assert.deepEqual(calls.navigation, [logic.INTEGRATION_PAGE]);
  assert.equal(panel._error, "");
  assert.equal(panel._notice, "");
}

async function testAdoptNamesTheTransmitterOnce() {
  // Revealed IDs: the button carries both, the backend is given one.
  const both = harness();
  await both.click({ action: "adopt", ref: REF(4), sender: "01:02:03:04" });
  assert.deepEqual(both.calls.ws, [{ type: "enocean_custom/adopt", ref: REF(4) }]);
  // A forged reference is dropped; a well-formed revealed ID still works.
  const forged = harness();
  await forged.click({ action: "adopt", ref: "0123456789ABCDEF", sender: "01:02:03:04" });
  assert.deepEqual(forged.calls.ws, [{ type: "enocean_custom/adopt", sender: "01:02:03:04" }]);
  // Nothing well formed: nothing is sent, the notice explains.
  for (const ref of ["01:02:03:04", "<svg onload=1>", `${REF(4)} `, ""]) {
    const { panel, calls, click } = harness();
    await click({ action: "adopt", ref, sender: "••:••:••:••" });
    assert.deepEqual(calls.ws, []);
    assert.deepEqual(calls.navigation, []);
    assert.match(panel._notice, /Show IDs/);
  }
}

async function testPanelAnswersInTheLanguageOfHomeAssistant() {
  const refusedInFrench = harness({
    callWS() {
      throw { code: "sender_not_observed", message: "This transmitter is no longer in the passive inbox" };
    },
  });
  refusedInFrench.panel.hass = { ...refusedInFrench.panel._hass, locale: { language: "fr" } };
  await refusedInFrench.click({ action: "adopt", ref: REF(4) });
  assert.match(refusedInFrench.panel._error, /^Cet appareil n'est plus dans la liste/);
  assert.deepEqual(refusedInFrench.calls.navigation, []);

  const masked = harness();
  masked.panel.hass = { ...masked.panel._hass, language: "fr" };
  await masked.click({ action: "adopt", sender: "••:••:••:••" });
  assert.match(masked.panel._notice, /Afficher les ID/);
  assert.deepEqual(masked.calls.ws, []);
}

// Constraint: a navigation button of the panel has no radio effect and
// calls no service. Opening the Add tab only reads the snapshot once more.
async function testOpeningTheAddTabOnlyReadsTheSnapshot() {
  let snapshot = view({ gateway: { received_radio_packets: 42 } });
  const settled = () => new Promise((resolve) => setImmediate(resolve));
  const { panel, calls, click } = harness({ callWS: () => snapshot });
  await click({ tab: "nearby", shortcut: "true" });
  await settled();
  assert.equal(panel._tab, "nearby");
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.navigation, []);
  assert.deepEqual(calls.events, []);
  assert.deepEqual(calls.ws, [{ type: "enocean_custom/panel", anonymize: true }]);
  // What the inbox held at that moment is what "before" means.
  assert.deepEqual(panel._addBaseline, { [REF(1)]: 7 });
  assert.equal(panel._addPacketsAtOpen, 42);
  // Later reads do not move it: what is heard meanwhile is counted.
  snapshot = view({ nearby: { packet_count: 9 }, gateway: { received_radio_packets: 44 } });
  await panel._refresh({ silent: true });
  assert.deepEqual(panel._addBaseline, { [REF(1)]: 7 });
  assert.equal(panel._addPacketsAtOpen, 42);
  // Starting over counts again from now; still nothing but a read.
  await click({ action: "add-restart" });
  await settled();
  assert.deepEqual(panel._addBaseline, { [REF(1)]: 9 });
  assert.equal(panel._addPacketsAtOpen, 44);
  assert.deepEqual(panel._addOrder, []);
  // Leaving and coming back starts a new listening period.
  await click({ tab: "devices" });
  snapshot = view({ nearby: { packet_count: 12 }, gateway: { received_radio_packets: 50 } });
  await click({ tab: "nearby" });
  await settled();
  assert.deepEqual(panel._addBaseline, { [REF(1)]: 12 });
  assert.equal(panel._addPacketsAtOpen, 50);
  assert.ok(calls.ws.length >= 4);
  assert.ok(calls.ws.every((message) => message.type === "enocean_custom/panel" && message.anonymize === true));
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.navigation, []);
}

async function testShortcutsAndMenuStayInsideThePanel() {
  const { panel, calls, click } = harness({ callWS: () => view() });
  panel.dispatchEvent = (event) => calls.events.push(event.type);
  await click({ action: "attention" });
  assert.equal(panel._tab, "devices");
  assert.equal(panel._filter, "attention");
  await click({ action: "see-nearby" });
  assert.equal(panel._tab, "nearby");
  assert.equal(panel._olderOpen, true);
  await click({ action: "menu" });
  assert.deepEqual(calls.events, ["hass-toggle-menu"]);
  assert.deepEqual(calls.service, []);
  assert.deepEqual(calls.navigation, []);
  assert.ok(calls.ws.every((message) => message.type === "enocean_custom/panel"));
  // An unknown tab name changes nothing.
  await click({ tab: "constructor" });
  assert.equal(panel._tab, "nearby");
}

async function testPeriodicReadDrawsOnlyWhenSomethingChanged() {
  let current = view();
  const { panel, calls } = harness({ callWS: () => current });
  await panel._refresh({ silent: true });
  assert.equal(calls.renders, 1);
  await panel._refresh({ silent: true });
  await panel._refresh({ silent: true });
  assert.equal(calls.renders, 1);
  current = view({ nearby: { packet_count: 8 } });
  await panel._refresh({ silent: true });
  assert.equal(calls.renders, 2);
  // The refresh button shows progress, then the result.
  await panel._refresh();
  assert.equal(calls.renders, 4);
  assert.equal(panel._loading, false);
  // An error is drawn once, and so is the recovery.
  const failing = harness({
    callWS() {
      throw { code: "gateway_not_loaded", message: "The EnOcean gateway is not loaded" };
    },
  });
  await failing.panel._refresh({ silent: true });
  await failing.panel._refresh({ silent: true });
  assert.equal(failing.calls.renders, 1);
  assert.equal(failing.panel._error, "The EnOcean gateway is not loaded");
  assert.equal(failing.panel._snapshot, null);
}

(async () => {
  await testTelegramStreamUsesConnectionApi();
  await testOpenCommissioningOnlyNavigates();
  await testAdoptPrefillsTheObservedSenderWithoutLearning();
  await testAdoptWithMaskedOrForgedSenderStaysLocal();
  await testAdoptRefusalIsShownAndDoesNotNavigate();
  await testAdoptByReferenceWorksWhileIdsAreMasked();
  await testAdoptNamesTheTransmitterOnce();
  await testPanelAnswersInTheLanguageOfHomeAssistant();
  await testOpeningTheAddTabOnlyReadsTheSnapshot();
  await testShortcutsAndMenuStayInsideThePanel();
  await testPeriodicReadDrawsOnlyWhenSomethingChanged();
  console.log("PANEL_LOGIC_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
