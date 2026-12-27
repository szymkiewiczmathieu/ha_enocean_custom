# EnOcean Custom

[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/default)
[![Validation](https://github.com/szymkiewiczmathieu/ha_enocean_custom/actions/workflows/validate.yml/badge.svg?branch=main&style=for-the-badge)](https://github.com/szymkiewiczmathieu/ha_enocean_custom/actions/workflows/validate.yml)
[![GitHub stars](https://img.shields.io/github/stars/szymkiewiczmathieu/ha_enocean_custom?style=for-the-badge&logo=github&label=Stars)](https://github.com/szymkiewiczmathieu/ha_enocean_custom/stargazers)

Local-first Home Assistant integration for ESP3 EnOcean USB dongles (USB 300
and compatible). It provides configuration-entry and YAML setup, guided device
learning, diagnostics, native rocker triggers, automation blueprints and
bounded actuator control without cloud services or telemetry.

**Current release:** [v2.21.0](CHANGELOG.md) · Apache-2.0 · available in the HACS default store

![EnOcean admin panel: your devices by kind, their state and signal, and how many need a look](https://raw.githubusercontent.com/szymkiewiczmathieu/ha_enocean_custom/main/docs/images/panel-devices.png)

## Contents

- [Install](#install)
- [Quick start: add a sensor or switch](#quick-start-add-a-sensor-or-switch)
- [Configure devices](#configure-devices)
- [How data is updated](#how-data-is-updated)
- [Actions](#actions)
- [Admin panel and simulated telegrams](#admin-panel-and-simulated-telegrams)
- [Triggers and events](#triggers-and-events)
- [Automation blueprints](#automation-blueprints)
- [Use cases](#use-cases)
- [Supported devices](#supported-devices)
- [Known limitations](#known-limitations)
- [Ubiwizz UBID1507C](#ubiwizz-ubid1507c)
- [NodOn ASP-2-1-x0 smart plugs](#nodon-asp-2-1-x0-smart-plugs)
- [Device subentries, migration and rollback](#device-subentries-migration-and-rollback)
- [Removing devices or the integration](#removing-devices-or-the-integration)
- [Troubleshooting](#troubleshooting)
- [Diagnostics and support](#diagnostics-and-support)
- [Hardware-free development](#hardware-free-development)
- [Release and licensing](#release-and-licensing)

## Install

### Quick start (beginners)

1. [Install HACS](https://hacs.xyz/docs/setup/download/).
2. In HACS, search for **EnOcean Custom** (it is listed in the HACS default
   store, no custom repository needed) and install it.
3. Restart Home Assistant.
4. Plug in your dongle.
   - **EnOcean USB 300:** it is discovered automatically. Open **Settings →
     Devices & services**, find **EnOcean Custom** under *Discovered* and click
     **Add**.
   - **Another dongle model:** find its path in **Settings → System → Hardware
     → All hardware**, filter on `tty`, and copy the stable path that looks like
     `/dev/serial/by-id/usb-EnOcean_GmbH_EnOcean_USB_300_...`. Then open
     **Settings → Devices & services → Add integration → EnOcean Custom** and
     paste it.
5. Add your first device: see [Quick start: add a sensor or switch](#quick-start-add-a-sensor-or-switch).

That is all you need. Everything below the next heading is optional reference.

### Advanced: serial device, reconnection and limits

The only installation parameter is the serial device:

- `device`: Path of the ESP3 serial port, preferably the stable `/dev/serial/by-id/usb-EnOcean_GmbH_EnOcean_USB_300_...` alias. A `socket://host:port` or `rfc2217://host:port` URL also works, for a dongle shared over the network through ser2net, ESPHome's `stream_server`, or esp-ha-usb-gateway.

Local USB paths and network links reconnect on their own after an unexpected
stop: a growing backoff (2s, 5s, 15s, 30s, 60s), then an unlimited 60-second
plateau. The previous worker is joined before reopening, and the backoff resets
only after the dongle answers a valid version request. A stable
`/dev/serial/by-id` path is recommended because a `/dev/ttyUSB*` number may
change when the device is plugged in again.

A dongle must have one reader. Do not configure `enocean` and `enocean_custom`
against the same serial device. If the port changes, use **Reconfigure** on the
existing entry rather than creating a second entry. Minimum Home Assistant
release: 2026.7.3 (declared in `hacs.json`); the test matrix also validates
2026.10.x.

## Quick start: add a sensor or switch

New to EnOcean? You need neither the ID of the device nor its profile. For a
battery-powered button, a contact or a temperature sensor:

1. Click **EnOcean** in the sidebar and open the **Add** tab.
2. Press the button of the device (or open the window, or press its learn
   button). Its card appears within a couple of seconds; press again and its
   counter goes up, so you know it is the right one.
3. Select **Add this device**, then **+ Add device** on the page that opens:
   the ID is already filled in.
4. Give it a name and answer **What is it?**: *Wall switch, remote, contact or
   detector (binary_sensor)* for anything you press or that detects something,
   *Relay or plug (switch)* for a module that Home Assistant turns on and off.
   Leave **EEP profile** empty unless you know it; you can set it later with
   **Reconfigure**.
5. On the next screen, pick what the device detects (door, window, smoke,
   motion…) so that Home Assistant shows the right icon and words. Leave it
   empty for a wall switch or a remote.
6. Save, then use the device once and check that the new entity updates.

Nothing is sent over the radio during these steps. If you already know the ID
(`AA:BB:CC:DD`, printed on the product label or in its commissioning QR code),
skip the panel: open **Settings → Devices & services → EnOcean Custom**, click
**+ Add device** and type it.

Use **Configure → Add a device → Press a button on the device** for **radio
learning**: Home Assistant opens a 60-second listening window that captures the first **unknown** sender
transmitting while the window is open. A sender already added manually (or
present in YAML) is deliberately ignored by radio learning — open the existing
device and choose **Reconfigure** instead, or delete its subentry first if you
really want to learn it from scratch.

## Configure devices

**Beginners:** you only need [Quick start: add a sensor or switch](#quick-start-add-a-sensor-or-switch)
above. The rest of this section is reference for profiles, actuators and YAML.

### Advanced: subentries, profiles and actuators

Since 2.11.0 every radio device is its own **config subentry** under the
integration (Settings → Devices & services → EnOcean Custom): the integration
page lists the devices, each with *Reconfigure*, *Rename* and *Delete*, and an
**Add device** button for a radio-silent add from an EnOcean ID or an EnOcean
Alliance commissioning label. Adding, reconfiguring or deleting a device
creates or removes that device's entities in place; the other devices are not
reloaded any more. See [Device subentries, migration and
rollback](#device-subentries-migration-and-rollback).

Use **Configure** on the integration for everything that involves radio or a
guided procedure: learn a device from its next telegram, add a QR/ID, pair an
actuator, associate a Ubiwizz module or a NodOn ASP smart plug from its UTE
request, declare the profile of an existing device, manage UI-backed devices,
or import eligible YAML `binary_sensor` and `switch` rows. Since 2.20.0 the
menu is grouped by intent: **Add a device**, **Repair or check a device**,
**Remove a device** and **Settings**; each guided flow sits one level down,
with a line saying what it is for. Those flows write
the same device rows and end up in the same subentries. YAML remains supported
and can coexist with UI-managed devices.

**Repair or check a device → Set the profile of a device that shows no
values** records an EEP on a row whose
profile is unknown or was only asserted by hand. The existing entity keeps its
identity; decoders and companion entities follow the declared profile. The
typical case is a smoke detector added as a plain `smoke` binary sensor: declare
`F6-05-02` and it becomes a real detector (alarm from DB0 `0x10`/`0x00`) with a
diagnostic **Battery low** entity (`0x30`). Until then such a row is decoded as
a rocker and can stay `unknown` for ever: an F6-05-02 detector is not a rocker,
and its status bits need not look like a press or a release. When that happens
a Repair issue names the device and asks for the profile; it clears itself once
the profile is declared or the device is removed. A profile that would turn the
entity into a different class is refused; remove and re-add the device instead.
Instead of typing the EEP, a **Product** picker lists catalog recipes whose
platform matches the row (e.g. "Nexelec Insafe+ Origin" for a smoke detector,
"NodOn ASP-2-1-00" for a switch); picking one fills in the exact same EEP
field and is recorded exactly the same way, `eep_source: manual` included —
a recipe is a convenience, never proof of what the hardware actually is. The
bundled catalog (`custom_components/enocean_custom/data/products.json`)
covers NodOn ASP-2-1-00/01, SIN-2-2-01, SIN-2-RS-01, CWS-2-1-01, Eltako FT55, HOPPE
SecuSignal, Nexelec Insafe+ Origin, and placeholders for the Micropelt
MVA005 and Kieback & Peter MD15 valve actuators pending the experimental
valve item below.

```yaml
switch:
  - platform: enocean_custom
    name: Living room rocker
    id: [0xFF, 0xD9, 0x04, 0x81]
    switch_type: RPS
    channel: 0
```

The integration supports binary sensors, switches, lights, sensors, and climate
entities. Platform-specific schemas, migration boundaries, and the local
identity model are in [Device Intelligence](docs/device-intelligence.md).

**Profiles the bundled catalog lacks can be described in
`<config>/enocean_custom/profiles.json`** (plain JSON, strict schema, nothing
executed): they join the generic decoder's picker without a release. A profile
a built-in decoder already covers is refused rather than overridden, and an
invalid file disables every user profile and raises a Repair issue. Format and
rules: [User profile definitions](docs/device-intelligence.md#user-profile-definitions-configenocean_customprofilesjson).

**Adding a light or climate actor suggests a sender ID instead of asking you
to invent one.** A5-38-08 dimmer teach-in and the SRC-D08 climate panel each
need their own virtual transmitter identity, distinct from every other one
and from the dongle itself. The *Add device* form now pre-fills the Sender
ID field with the dongle's own Base ID plus the lowest free offset (1..127,
computed in software — never `CO_WR_IDBASE`), still free to override, for
instance to re-use the exact ID a receiver was already taught by a device
this one replaces. A sender ID already in use by another light, climate
actor or RPS-emulated switch is refused rather than silently shared. Every
existing row keeps the sender ID it already has.

### Configuration and radio boundaries

- **Learn and QR are different operations.** A learn session captures an unknown
  sender; adding a QR/typed ID is configuration-only and does not commission a
  factory-fresh actuator.
- **An EEP is not a product identity.** A sender ID identifies a radio and an
  EEP identifies a data profile. Model claims require exact Product-ID evidence;
  manual EEP values remain operator assertions.
- **UTE association is request-driven and bounded.** For UBID1507C, enter the
  exact label EURID and the output in the guided flow. Home Assistant arms a
  180-second listener and sends nothing. Then run the documented local
  association sequence (three short `PRESS` presses for output 1, plus one more
  for output 2): the module transmits its UTE teach-in request (`D4`, CMD0).
  Only a matching request (exact EURID, bidirectional with response expected,
  `D2-01-08`/`D2-01-12`, manufacturer `0x046`, DB5 equal to the selected
  output, `0xFF`, or the observed `0x02` channel count), parsed less than
  500 ms earlier, is answered with exactly one directed standard
  `D4 91 [DB5 from request] 46 00 [12 or 08] 01 D2 [dongle Base ID] 00` telegram
  to that EURID. After the dongle confirms the physical write and ESP3 `OK`,
  bounded read-only D2 status queries must still get a response from the
  selected output before the switch row is saved. Its profile comes from the
  module's own request. The flow never broadcasts UTE and never sends a D2
  relay command.
  Since 2.19.0 the same flow, under the same conditions, also answers the two
  NodOn ASP smart plugs: `D2-01-0A` (ASP-2-1-00) and `D2-01-0B` (ASP-2-1-01,
  metering), manufacturer `0x046`. Both send DB5 `0x01`, their number of
  channels: it is accepted for either selected output and never used to
  choose one. No other D2-01 TYPE is answered. See
  [NodOn ASP-2-1-x0 smart plugs](#nodon-asp-2-1-x0-smart-plugs).
  A separate **passive radio test** listens for one telegram from an EURID and
  sends nothing at all.
- **ESP3 `OK` is transport evidence, not device evidence.** Switch and light
  state changes require matching inbound feedback where the profile supports it.
- **Diagnostics are privacy-aware.** They expose lifecycle and aggregate radio
  evidence while redacting configured paths and device identifiers.

## How data is updated

The integration is `local_push`: nothing is polled. A single serial worker
thread owns the dongle, parses every ESP3 frame and dispatches radio telegrams
on Home Assistant's event loop. Each entity listens only to telegrams from its
own four-byte sender ID.

- **Battery-less transmitters** (rockers, handles, contacts, A5 sensors) update
  the instant their telegram is received; between telegrams the last value is
  kept.
- **Actuators** (switches, lights) change state only on their own feedback
  telegram (D2-01 status, A5-12 power report), never on the command alone.
  ESP3 `OK` is recorded in the `last_command_esp3_accepted` attribute.
- **D2-01 actuators can be asked for their state.** After a start-up a D2-01
  relay stays `unknown` until it sends a telegram. Two ways to ask it, both
  radio-silent unless you act: the **Refresh state (channel N)** button on
  each D2-01 actuator sends one Actuator Status Query (CMD 0x3) on demand;
  **Configure → Settings → D2-01 actuators** optionally (off by default) sends that same
  query to every D2-01 actuator channel once after each start-up or reload.
  Queries are serialized (one ESP3 command in flight), at least 250 ms apart,
  never repeated, and the actuator's answer is awaited within the 300 ms
  window the EEP specification gives it (EEP 2.6.7, D2-01 CMD 0x3, p. 135).
  Profiles whose TYPE reports measurements on query (EEP 2.6.7 D2-01
  capability table, pp. 131-132: for instance D2-01-0B, not D2-01-0A nor
  D2-01-12) also get an energy and/or power Measurement Query (CMD 0x6) when
  a power/energy sensor row exists on the same sender to receive the answer.
  Rows emulating a rocker (Ubiwizz UBID1507C `RPS` rows) are never queried.
  The only local setting an actuator reports back, local control, is shown
  read-only as `d2_local_control_enabled`; see Known limitations for the
  local-settings write (CMD 0x2), offered for the two NodOn plugs only.
- **Metering D2-01 actuators can be read on a schedule.** Some of them, such
  as the NodOn ASP-2-1-01 smart plug, never send their power or energy on
  their own: the sensors only change when a query is answered. Besides the
  **Refresh state** button, **Configure → Settings → D2-01 actuators** has a read period
  in minutes, `0` (never) by default. From `1` to `1440`, every D2-01 channel
  with a metering profile and its power/energy sensor row is asked for its
  energy and power at that period (CMD 0x6 only, no status query), and once
  about 3 seconds after each ON/OFF command Home Assistant sends to it. The
  queries go through the same queue as above: one at a time, at least 250 ms
  apart, never repeated. The read that follows a command is not a settled
  value, because the plug reports a running average: a 14 W lamp read 4 W
  three seconds after switching on and 8 W three seconds after switching
  off, and 14 W from 19 seconds on. A change made with the actuator's
  own button is picked up by the next periodic read.
- **Availability** mirrors the serial worker: when the dongle stops, every
  entity becomes unavailable and a Repair issue is raised; availability returns
  when the link is back (the integration reconnects on its own) or after a
  reload. Entities then show the last state they received: a telegram missed
  during the outage is not known. The one exception is an F6-05-02 smoke
  alarm, which is forgotten rather than shown again.
- **What is transmitted without a user action.** A D2-05-00 cover sends one
  position query (CMD 0x3) after each start-up or reload, and one after a
  stop command. A climate row sends its control frame at its command
  frequency, and an A5-20-04 valve is additionally answered once after each
  of its own status telegrams (see Known limitations). The D2-01 start-up
  query and the D2-01 measurement read above are off by default. Nothing
  else is: no teach-in is ever
  answered automatically, and a simulated telegram never makes the radio
  transmit.
- **Silence detection is optional.** Under **Configure → Settings → Availability and
  silent devices** you can make sensors, contacts, smoke detectors and handles
  unavailable after a configurable number of minutes without a telegram
  (defaults: sensors 180 min, contacts 24 h, smoke detectors and handles 0 =
  never, because many of those models only transmit on events). Contacts,
  smoke detectors and handles additionally raise a Repair issue that clears
  itself on the next telegram. Rockers, relays and climate controllers never
  time out. The grace period restarts at every reload and every time the
  dongle reconnects: nothing can be heard while the dongle is down, so its
  outage is never counted as a device's silence. A device that returns is
  published once, with what its telegram says. For an F6-05-02 smoke
  detector, EEP 2.6.8 has "Smoke Alarm OFF" repeated every 20 minutes (one
  Ubiwizz UBILD001 installation showed exactly that: 66 telegrams in 22 hours),
  so a timeout of 60 to 90 minutes tolerates two or three lost telegrams; the
  D2-14-30 interval has not been measured.
- **Devices can be deleted from their device page or from the integration
  page.** Deleting a radio device removes its subentry, its rows and its
  entities immediately; the gateway device and YAML-configured senders refuse
  deletion.
- **Exactly one ESP3 command is in flight.** The worker waits for the dongle's
  response before writing the next packet; a missing response stops the
  transport instead of mis-attributing a later response.
- **Radio health is observable.** The dongle appears as its own device
  (firmware and chip version read with `CO_RD_VERSION`, received-telegram
  counter, last telegram, connectivity, Base ID). Every radio device carries
  four diagnostic sensors, disabled by default: signal strength (dBm, icon by
  range), last telegram, repeater hops, and remaining energy as self-reported
  by a SIGNAL telegram (RORG `0xD0`, MID `0x06`) on the rare devices that send
  one. Enable them from the device page to build a coverage dashboard; they
  cost nothing while disabled. A device that also sends other SIGNAL MIDs
  (firmware revision, heartbeat, RX-channel quality, Product ID) shows the
  latest one in its diagnostics download; this integration only ever listens
  for them, never triggers them — see
  [`docs/device-intelligence.md`](docs/device-intelligence.md).

## Actions

**Beginners:** you do not need any action to use the integration. Add devices
with [Quick start: add a sensor or switch](#quick-start-add-a-sensor-or-switch).
Actions are only for automations and scripts (**Developer tools → Actions** lets
you try one). The reference below lists all of them.

### Reference

- `enocean_custom.learn`
  - Target / fields: `timeout` (15–300 s, default 60)
  - What it does: Opens one teach-in window; the first unknown sender fires `enocean_custom_device_learned` with its ID, hex form and safe radio evidence. Refused while another window is open or the dongle is not loaded.
  - Radio transmission: none
- `enocean_custom.send_teach_in`
  - Target / fields: one or more `light` entities
  - What it does: Sends the A5-38-08 4BS teach-in telegram with the light's configured sender ID.
  - Radio transmission: yes, on request
- `enocean_custom.climate_teach_in_actor`
  - Target / fields: one or more `climate` entities
  - What it does: Sends the configured profile's 4BS Variation-3 teach-in response (SRC-D08 panel, A5-20-04, or the experimental A5-20-01/A5-20-06).
  - Radio transmission: yes, on request
- `enocean_custom.climate_teach_in_actor_switch`
  - Target / fields: one or more `climate` entities
  - What it does: Sends the legacy RPS rocker teach-in of an SRC-D08; refused on other profiles.
  - Radio transmission: yes, on request
- `enocean_custom.reload`
  - Target / fields: —
  - What it does: Reloads YAML-configured platforms.
  - Radio transmission: none
- `enocean_custom.simulate`
  - Target / fields: `preset`, explicit `sender_id`, optional `position`
  - What it does: Admin-only and disabled by default. Injects a marked test telegram into the real receive chain after the opt-in under *Configure → Settings → Simulated telegrams*.
  - Radio transmission: none

The simulator supports `window_open`, `window_closed`, `temperature`, `button`,
`smoke_alarm`, `smoke_alarm_off` and `cover_position`. It never creates a teach-in telegram, never
persists a packet, and never bypasses the configured device's normal decoder.

Every refusal (unknown Base ID, dongle unavailable, missing sender ID,
rejected teach-in, unsupported profile) is reported as a translated error in
the UI and in automation traces.

## Admin panel and simulated telegrams

![Live telegram feed in the dark theme, with a simulated telegram clearly marked](https://raw.githubusercontent.com/szymkiewiczmathieu/ha_enocean_custom/main/docs/images/panel-telegrams-dark.png)

### Quick start: add a device from the panel

![Add tab: the device that was just pressed shows up with its counter and an Add this device button](https://raw.githubusercontent.com/szymkiewiczmathieu/ha_enocean_custom/main/docs/images/panel-add-dark.png)

1. Click **EnOcean** in the sidebar (administrators only) and open **Add**.
2. Use the device: press its button, open the window, or press its learn
   button. It appears under **Heard just now** within a couple of seconds.
   Press again: its counter goes up, so you know which card is yours.
3. Select **Add this device**. Home Assistant opens the integration page;
   click **+ Add device** there: the ID is **already filled in**. Choose the
   type, give it a name and save.

Nothing is sent over the radio and nothing is saved until you submit the form.
The IDs can stay masked the whole time. A relay, a dimmer or a plug does not
transmit when you press it: pair it from **Configure → Add a device** instead
(the Add tab says so and links to the integration page).

### Advanced: views, privacy and simulated telegrams

Administrators get an **EnOcean** item in the Home Assistant sidebar. The
panel follows the language of Home Assistant (English and French; any other
language gets English). One status line under the title says whether the
dongle answers, when the last radio message arrived, how many devices you have
and how many of them need a look. The four views are local and read-mostly:

- **Devices** shows your own devices and nothing else: one card per radio
  module with its name, state, last-heard time, signal, declared profile and
  message count. A module configured with several rows (the two outputs of a
  D2-01 relay, for example) lists one line per output with its own name,
  *Channel N* and state; the radio facts stay on the card because they belong
  to the module. Cards are grouped into *Lights*, *Switches & relays*,
  *Shutters*, *Climate*, *Sensors & contacts* and *Rockers & buttons*, and the
  cards that need a look come first in their group. *Details* opens the normal
  Home Assistant entity dialog.

  A card is flagged only when something is wrong: the dongle is down, the
  signal is weak, or a device that reports by itself (a temperature sensor, a
  door contact, a heating valve) has been silent for six hours or more. A wall
  switch, a remote, a window handle, a relay or a plug transmits only when it
  is used, so its silence is never an alarm: the card merely says that it was
  not heard since the integration started. The **To check** filter and the
  count in the status line list exactly the flagged cards.
- **Add** shows what the dongle hears while the tab is open. A transmitter
  that sends a message appears as a card within about two seconds, with a
  counter that goes up at every new message, its signal and a plain hint about
  what sends that kind of message (taken from the telegram type alone: never a
  product, never a guessed EEP). **Add this device** pre-fills the **+ Add
  device** form with that transmitter. The card of a device you already
  configured says *Already added* instead, and a faint transmitter is marked
  as probably a neighbour's. Transmitters heard before you opened the tab are
  folded away under *N other transmitters heard earlier*. **Start over**
  forgets what the tab counted so far. The tab only reads the passive inbox
  the integration already keeps: it opens no learning window, sends nothing by
  radio and saves nothing.
- **Telegrams** is stopped by default. *Start stream* enables an admin
  websocket subscription, keeps at most the newest 100 records in memory, and
  clears the backlog when the last subscriber disconnects. Decoding uses only a
  profile already declared on the configured row. Simulated records have a
  visible `SIMULATED` badge.
- **Gateway** shows application/API/chip versions, worker health, packet
  counters, the activity chart and repeater state, and what to check when the
  dongle does not answer. The serial path and chip ID are omitted.

Sender IDs and the Base ID are masked by default; **Show IDs** changes only the
current panel and is never saved. **Add this device** works while they are
masked: the panel names the transmitter by an opaque reference that the backend
hands out for the transmitters currently in its inbox (a keyed hash held in
memory, different after every restart), so the radio ID never has to reach the
browser. The pre-fill lasts ten minutes and also applies to **Configure → Add
a device → Enter its ID or scan its QR code**. It is radio-silent, nothing is
saved until you submit the form, and only a transmitter the gateway has
actually heard and that is not configured yet is accepted.

**Add a device** in the panel header and **Open the integration page** are
navigation only; the phone menu button only opens the Home Assistant sidebar.
None of them calls a service or starts a radio learning window. Radio learning
stays an explicit choice under **Configure → Add a device → Press a button on
the device**, where Home Assistant
shows the 60-second window while it runs. There is no new pairing protocol and
no automatic UTE answer.
All panel data uses admin-decorated websocket commands; the static JavaScript
URL serves only the panel shell. The frontend requires no build step or remote
asset.

For a receive-chain drill, first enable **Configure → Settings → Simulated telegrams**.
Every `enocean_custom.simulate` request logs a warning and fires
`enocean_custom_simulated_telegram` with `simulated: true`, the preset and the
explicit sender before the packet reaches entities. Rocker bus events also
carry `simulated: true`. Treat the smoke preset as a test only: it can trigger
existing automations, although its provenance event is always marked.

## Triggers and events

### Quick start: one automation per button

1. Press each key of your remote once, then open the device's **event** entity
   (for example `Bouton bascule`) and read its last event type. That tells you
   which physical key is which (`button_ai_…`, `button_ao_…`, `button_bi_…`,
   `button_bo_…`).
2. Open **Settings → Automations & scenes → Create automation → Add trigger →
   Entity → Event received**, and pick the event entity.
3. Choose the event type of the key, for example `button_ai_pressed`.
4. Add your action and save. Repeat once per key.

No YAML is needed. Everything below is reference for advanced triggers.

### Advanced: device triggers, bus events and feedback

Every rocker device (a `binary_sensor` row for an F6-02 switch) offers native
device triggers in the automation editor:

- `button_pressed`: fires when any button is pressed
- `button_released`: fires when the rocker is released
- `button_pressed_channel_0`: fires when rocker B is pressed (shown as
  "Channel 1 button pressed")
- `button_pressed_channel_1`: fires when rocker A is pressed (shown as
  "Channel 2 button pressed")

Each trigger accepts the optional filters `which` (`0`, `1`, `10` for both) and
`onoff` (`1` = I side, `0` = O side). In EEP F6-02-01 terms, `which: 1` is
rocker A (buttons AI/AO, data `0x10`/`0x30`) and `which: 0` is rocker B
(buttons BI/BO, data `0x50`/`0x70`). Which physical key carries which name
depends on the product and how it is mounted, so press each key once to check.
The same information is available in the `button_pressed` bus event:

```yaml
event_type: button_pressed
data:
  name: Kitchen rocker
  id: [0, 58, 170, 240]
  pushed: 1          # 1 pressed, 0 released, null for other telegrams
  which: 0           # rocker: 0 (B), 1 (A), or 10 for both
  onoff: 1           # 1 = I, 0 = O
  repeated_telegram: 0
```

`enocean_custom_device_learned` is fired once per captured sender during a
learn window (`id`, `hex`, `evidence`, `support`, and the declared `eep` when a
UTE or 4BS teach-in carried one).

When **Configure → Settings → D2-01 actuators → Verify state after D2-01 commands** is
enabled, a directed switch command must receive matching CMD 0x4 feedback for
the requested new state. After three total attempts (the initial command and
two retries), `enocean_custom_no_feedback` fires with `entity_id`, `device_id`,
`command` (`turn_on` or `turn_off`) and `attempts: 3`. The 1.5-second wait is a
local choice because D2-01 CMD 0x1 has no response deadline in EEP 2.6.7
p. 133. No event means only that the optional check did not exhaust its
attempts; it is not a replacement for actual state feedback.

Every rocker device also gets a companion `event` entity, enabled by default,
next to the existing triggers above (nothing above changes or stops working).
It gives the same facts a typed, translatable shape with its own history
timeline in the UI, with no custom trigger needed to react to a specific
button: `channel_0_pressed`/`released`, `channel_1_pressed`/`released`, and
`both_pressed`/`released` for the bitfield telegram some rockers send when
both halves are pressed together. A rocker has no telegram of its own for a
long press, so `channel_0_long_pressed`, `channel_1_long_pressed` and
`both_long_pressed` are computed locally: held for one full second between
the press and the release telegrams, fired right after the matching
`_released` event. The entity only ever listens to the same `button_pressed`
bus event above; it never parses a radio telegram itself, so the two can
never disagree.

To react to one specific key without writing YAML, use **Add trigger → Event
received** on that entity and pick one of the per-button types
`button_ai_pressed`, `button_ao_pressed`, `button_bi_pressed` or
`button_bo_pressed` (each also has `_released` and `_long_pressed`). They are
named after the EEP F6-02-01 buttons and are fired just before the matching
`channel_…` type, which is still sent, so one press produces two entries in the
entity's history. A release telegram does not name a button: it is attributed
to the last key pressed. Four keys of a two-rocker remote therefore map to four
automations, one per `button_…_pressed` type.

## Automation blueprints

Three ready-made automations live in
[`blueprints/automation/enocean_custom/`](blueprints/automation/enocean_custom/).
Import each one with its button (or paste the raw file URL into **Settings →
Automations & scenes → Blueprints → Import blueprint**), then create an
automation from the blueprint and fill in the inputs.

- `rocker_to_light.yaml` — [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fszymkiewiczmathieu%2Fha_enocean_custom%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fenocean_custom%2Frocker_to_light.yaml)
  One half of an F6-02 rocker turns a light on (I) and off (O) through the native device trigger. Home Assistant transmits nothing: the rocker keeps driving its directly paired relays as well.
- `handle_open_hvac_off.yaml` — [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fszymkiewiczmathieu%2Fha_enocean_custom%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fenocean_custom%2Fhandle_open_hvac_off.yaml)
  A window handle left `open` or `tilt` beyond a grace period switches the chosen climate entities off and notifies you; `closed` restores the HVAC mode you pick.
- `smoke_alarm_notify.yaml` — [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fszymkiewiczmathieu%2Fha_enocean_custom%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fenocean_custom%2Fsmoke_alarm_notify.yaml)
  A smoke alarm notifies every phone (`notify.notify`) and turns the chosen lights fully on; a second message is sent when the alarm clears.

## Use cases

- **Lighting from battery-less rockers.** Learn each F6-02 wall switch, keep it
  paired with its relay, and additionally drive Home Assistant lights or scenes
  from the native triggers (blueprint `rocker_to_light.yaml`).
- **Window handles that pause heating.** HOPPE/Ubiwizz F6-10-00 handles report
  `open`, `tilt` and `closed`; pause the room's climate entity while a window is
  open and restore it when it closes (blueprint `handle_open_hvac_off.yaml`).
- **Smoke alarms on every phone.** A smoke `binary_sensor` turns the escape
  route on and notifies the household (blueprint `smoke_alarm_notify.yaml`).
- **Relays with real feedback.** Ubiwizz UBID1507C and NodOn D2-01 actuators are
  switched with directed D2 commands and only report `on`/`off` after their own
  status telegram, so dashboards never show a state the relay did not confirm.
- **Consumption of a plugged-in appliance.** A NodOn ASP-2-1-01 smart plug
  gets a power (W) and an energy (Wh) sensor next to its switch; set a read
  period under **Configure → Settings → D2-01 actuators** to keep them up to date.
- **Door and window contacts.** D5-00-01 contacts and A5-14-01 window sensors
  feed presence, security and ventilation automations.
- **Roller shutters with position feedback.** Declare D2-05-00 TYPE 0x00 on a
  compatible actuator such as a NodOn SIN-2-RS-01, then open, close, stop or
  set its open percentage. Home Assistant follows CMD 0x4 position replies
  rather than estimating movement from elapsed time.
- **Eltako radio relays and shutters.** FSR61, FR62, FSB61, FSB71 and FJ62 use
  the type `eltako`. The position of a shutter is estimated from its run time;
  see [the setup steps](docs/device-intelligence.md#eltako-radio-relays-and-covers).

## Supported devices

The authoritative matrix of decoded profiles (EEP), their platforms,
configuration mode and support level is maintained in
[docs/device-intelligence.md](docs/device-intelligence.md#implementation-matrix).
In short: F6-02-01/02 rockers, F6-05-02 smoke detectors, F6-10-00 handles,
D5-00-01 contacts, A5-14-01 window sensors, A5-12-01 meters, 8-bit A5
temperature/humidity profiles with a manual scale, D2-14-30/41 multi-sensors,
the generic EEP.xml sensor decoder, A5-38-08 dimmer commands, A5-20-04 valves
(YAML), D2-01 actuators (D2-01-0A/0B/08/12, with power and energy read on
query for a metering TYPE such as D2-01-0B), D2-01-0C pilot-wire mode selects,
D2-05-00 TYPE 0x00 roller shutters, Eltako radio relays and shutters, F6-05-01
water leak sensors, F6-01-01 push buttons and A5-30-01 contacts. A5-20-01 and A5-20-06 valves
are also implemented but **experimental and not validated on real
hardware**: YAML-only, refused without an explicit `experimental_valve_ack:
true`, see [docs/device-intelligence.md](docs/device-intelligence.md#experimental-valve-strategies-a5-20-01-and-a5-20-06).

## Known limitations

- **One dongle per Home Assistant instance** (`single_config_entry`). A second
  dongle needs a second instance.
- **No automatic UTE acknowledgement.** The integration never answers a
  teach-in it did not explicitly ask for; pairing is always an operator action
  in the guided flows. Devices that require an unsolicited answer must be
  paired through those flows.
- **Ordinary RPS (F6) and 1BS (D5) telegrams carry no EEP.** Rockers, handles
  and contacts stay `profile_unknown` until you choose the platform/profile;
  nothing is inferred from an ID.
- **8-bit A5 sensors need a manual scale** (`min_temp`, `max_temp`,
  `range_from`, `range_to`) in this release.
- **A5-20-01 and A5-20-06 valves are experimental and unvalidated on real
  hardware.** They reply to the valve's own status telegram from inside the
  dispatcher callback to respect the EEP's one-second budget; the actual
  round-trip latency has never been measured against a real dongle or valve.
- **The A5-20-04 answer is unvalidated on real hardware.** EEP 2.6.8 has the
  valve listen only after its own status telegram (1100 ms with the 4BS
  teach-in), so each status telegram is answered at once with the current
  command, in addition to the periodic control frame. No A5-20-04 valve has
  been driven with it.
- **D2-05-00 cover support is protocol-tested, not hardware-validated.** Only
  the one-output TYPE 0x00 and channel `0` are accepted. CMD 0x5 motor timing,
  alarm and locking configuration is not written, and slat angle is not exposed
  as a tilt control. Validate commissioning, direction and physical limits on
  the exact shutter before automating it.
- **Eltako relays and covers are frame-tested, not hardware-validated.** A cover
  position is an estimate, and both need the actuator's confirmation telegrams.
- **ESP3 `OK` only proves the dongle transmitted.** It never proves that a
  relay switched or that a device retained a pairing.
- **Changing the availability, D2-01 or simulation settings still reloads the
  whole entry** (entities are unavailable for about a second while the serial worker
  restarts). Adding, reconfiguring or removing a device no longer does.
- **D2-01 local settings (CMD 0x2) are written only to the NodOn ASP-2-1-00
  and ASP-2-1-01 plugs, from one form; measurement settings (CMD 0x5) are
  never written.** CMD 0x2 rewrites every local setting at once (taught-in devices
  enable, over-current behaviour, local control, dim timers, day/night mode,
  power-failure detection, default state) with no "keep" value, and the D2-01
  family defines no read-back for most of them ("Response Timing: None",
  EEP 2.6.7 pp. 133-134), so a change can neither be limited to one setting
  nor fully verified. The form therefore asks for every value and shows none
  as the plug's own. The auto-off timer (CMD 0xB) is not offered: the EEP
  capability table does not give it to these two plugs.
- **Metering D2-01 actuators are read, not subscribed to.** Because CMD 0x5
  is not written, an actuator that does not report on its own (the NodOn
  ASP-2-1-01 for instance) only updates its power and energy sensors when
  it answers a query: the **Refresh state** button or the optional read
  period. Between two reads the sensors keep their last value, and the read
  taken 3 seconds after a command is a transient average.
- **Secure (encrypted) telegrams, Smart Ack and Remote Management are not
  supported.** Secure telegrams are parsed as opaque frames and ignored.
- **The 868 MHz band allows about 1 % transmit duty cycle.** Avoid automations
  that hammer D2 actuators with commands every few seconds.

## Ubiwizz UBID1507C

The explicit `ubiwizz_ubid1507c` profile represents the documented two-output
`D2-01-12` module. It permits only channels `0` and `1`; selecting that profile
is an operator choice and is never inferred from a telegram, QR code, EURID or
switch type. Rows created before 2.10.0 with `switch_type: RPS`, which the
switch platform used to treat as UBID1507C at runtime, were migrated once to
carry the profile explicitly so their behaviour is unchanged.

The guided association offers an explicit **Output 1 / Output 2** choice
(internal channels `0` and `1`, defaulting to Output 1). A successful UTE
association **toggles** the module's association with this gateway: if it is
already associated, another successful association disassociates it. Run only
one armed cycle and one PRESS sequence per output. After ESP3 confirms the UTE
response, the flow makes four bounded, read-only D2 status attempts at 0, 10,
20 and 30 seconds. It writes nothing until the selected output answers; a
silent module leaves every existing row unchanged.

If a switch row for the selected EURID and output already exists without radio
or product proof (including a legacy `RPS` row), the flow can convert it **in
place** after explicit consent. A UTE-created `exact` default row can instead be
retried through a separate consent screen. Both screens name the row and warn
about the association toggle before arming the listener. On success, conversion
replaces the unproven row while preserving its name, entity ID, unique ID,
device, area and subentry; retry leaves the raw row unchanged. Commands use D2
with the gateway Base ID, the other output is untouched, and no `_2` entity is
created. Legacy `switch_type`, actuator-profile and other row-specific fields
are replaced only during conversion. Assisted/product-proven rows, ambiguous
duplicates, other platforms and senders still managed in YAML remain refused.
Take a Home Assistant backup first: interface conversion has no undo button.
For a converted but silent row, retry the same output once without deleting it.

```yaml
switch:
  - platform: enocean_custom
    name: Ubiwizz output 1
    id: [0x01, 0x02, 0x03, 0x04]
    eep: D2-01-12
    actuator_profile: ubiwizz_ubid1507c
    channel: 0
```

Read [the Ubiwizz installation guide](docs/ubiwizz-installation.md) before
using local association or directed D2 control. It covers both outputs,
HOPPE/Ubiwizz handles, D5-00-01 contacts, NodOn boundaries, and the required
safety checks.

### Repeater safety boundary

The **Ubiwizz repeater diagnostic** in the options flow remains deliberately
read-only: it sends no radio, observes no state, and persists nothing. Every
eligible Ubiwizz switch row instead has a **Repeater** configuration `select`
on the module's device page (off, level 1, level 2). Choosing an option sends
one documented manufacturer-`0x046` MSC command. The entity action
`enocean_custom.ubiwizz_set_repeater` uses the same transport and remains
available for scripts and a possible operator-created reactivation automation.
Neither path runs at start-up, on a schedule, or from the diagnostic flow.

There is no module read-back. The select starts **unknown** after every Home
Assistant restart and is never restored; after an accepted write it displays
only the last level requested in the current session, not a proven module
state. An ESP3 `OK` acknowledges only dongle transport. Verify the module's
effect through the **Repeater hops** diagnostics and the RSSI of weak devices.
Firmware behavior and persistence after a power cut must be tested on one
module before any automation. See the
[Ubiwizz installation guide](docs/ubiwizz-installation.md#repeater-boundary)
for the frame, sources and field procedure. Do not confuse the module repeater
with the USB gateway's `CO_WR_REPEATER` command.

The **dongle's own repeater** is a different thing and is exposed as the
`select` entity **Repeater** on the gateway device (off, level 1, level 2). It
uses the documented ESP3 commands `CO_WR_REPEATER` and `CO_RD_REPEATER`: the
setting is read at start-up, written only when you pick an option, and the
displayed value always comes from the read-back that follows the write. An
enabled repeater makes the USB 300 retransmit every telegram it hears, which
extends coverage from a central location but adds radio traffic; leave it off
unless a far device needs it.

## NodOn ASP-2-1-x0 smart plugs

Since 2.19.0 the two NodOn EnOcean smart plugs are associated through the same
guided flow as the Ubiwizz module, **Configure → Add a device → Associate a Ubiwizz
module or a NodOn smart plug**. The plug announces its own profile; you
choose the output:

| Plug | EEP it announces | Output to select | Consumption |
| --- | --- | --- | --- |
| ASP-2-1-01, with metering | `D2-01-0B` | **Output 1 (channel 0)** | Power (W) and energy (Wh) sensors, created with the switch |
| ASP-2-1-00, without metering | `D2-01-0A` | **Output 2 (channel 1)** | None |

1. Plug it in about one metre from the dongle and reset it: hold its button
   about 5 seconds, until the LED turns orange.
2. In Home Assistant, enter the plug's EURID and the output, then arm the
   listener.
3. Only then hold the plug's button about 2 seconds, until the LED turns red.
   Do it once.

The reset is not optional. The plug's request does not say whether it is a
teach-in or a deletion: a plug that already knows the gateway is
disassociated by the very same exchange, and then ignores every command. A
reset leaves it with no association, so the one exchange can only be a
teach-in. Home Assistant saves the device only after the selected output has
answered a read-only status query.

The metering plug never sends its measurements on its own. Press **Refresh
state**, or set the read period described under
[How data is updated](#how-data-is-updated). A metering plug that was
configured before 2.19, or added by hand, gets its sensors from its
**Reconfigure** form: tick **Enable consumption metering**; the switch keeps
its entity and unique ID.

**Configure → Settings → NodOn plug** writes the LED mode, the state after a
power cut, the button, power failure detection and the paired switches, all at
once ([details](docs/nodon-asp-pairing.md#plug-settings)).

Read [NodOn ASP-2-1-x0 smart plugs: pairing](docs/nodon-asp-pairing.md) for
the full procedure, the failure messages, the captured telegrams and what is
not proven yet.

## Device subentries, migration and rollback

**What changed in 2.11.0.** Each radio device (one four-byte EnOcean sender)
is a Home Assistant *config subentry* of the EnOcean Custom entry: its unique
ID is the sender, its title the device name, its data the configuration rows
of that sender. Home Assistant's rule "a device belongs to exactly one config
entry or subentry" (enforced since 2026.10) is therefore met by construction,
and adding, reconfiguring or deleting one device touches only that device's
entities. The dongle itself (the *EnOcean gateway* device and its diagnostic
entities) stays on the main entry.

**Migration.** On the first start with 2.11.0 the config entry moves to minor
version 3: the existing `ui_devices` rows are grouped by sender, one subentry
is created per sender, and each sender's existing registry device and
entities are re-attached to that subentry in place. Nothing is created,
renamed or deleted: every `unique_id`, `entity_id` and device id, every custom
name, area, label and disabled state is exactly as before, so automations,
dashboards and history are untouched. The migration is replayed by the test
suite on a copy of a real 43-row / 41-device / 231-entity installation
against both supported Home Assistant releases. The log line
`Migrated EnOcean entry to minor version 3: N radio device(s) now live in
their own config subentry` confirms it ran.

**The `ui_devices` option stays as a mirror.** The rows every subentry holds
are also kept in the entry's `ui_devices` option, exactly where 2.10.x stores
them. The guided flows under *Configure* keep reading and writing that list,
and the integration keeps the two in step (a device added from the
integration page shows up in *Remove a device*, a device removed under
*Configure* loses its subentry, and so on). Since 2.19.0 the two are also
aligned at every start-up without dropping a row: a row that only one of
them holds is added to the other, and where both hold a different version of
the same row the subentry's is kept.

**Rollback.** The recommended way back is to restore the Home Assistant
backup taken before the upgrade; Home Assistant has no "un-migrate".
Downgrading in place to 2.10.x is nevertheless non-destructive: 2.10.x only
reads `ui_devices`, which still holds every row, so every device keeps
working with its existing entities (the registry re-attaches them to the
main entry at the next start; Home Assistant 2026.10 logs one deprecation
line per device while doing so). The subentries then sit unused in
`.storage/core.config_entries` until you upgrade again, at which point they
are the source of truth: devices you added under 2.10.x in the meantime are
adopted into new subentries, while devices you deleted under 2.10.x come back
because their subentry still exists. Delete them again from the device page.

## Removing devices or the integration

- **One UI-managed device:** from its device page (⋮ → *Delete*), from the
  integration page (its subentry → *Delete*), or **Configure → Remove a
  device** to remove a single row of a multi-channel device. The device's
  subentry and every entity registry row it created are deleted; the sender
  ID becomes teachable again immediately.
- **A YAML device:** delete its block from `configuration.yaml` and restart
  Home Assistant. A UI deletion is refused while the same ID is still in YAML.
- **The whole integration:** **Settings → Devices & services → EnOcean Custom →
  Delete**. The serial worker is stopped and joined before the entry is removed,
  UI devices disappear with the entry, and no files are written outside
  Home Assistant's own `.storage`. Remove any remaining `enocean_custom:` YAML
  blocks and imported blueprints yourself; the dongle keeps its own
  configuration (Base ID, learned links) untouched.

## Troubleshooting

### Start here (most common first-setup problems)

- **I cannot find my dongle path.** Open **Settings → System → Hardware → All
  hardware**, filter on `tty`, and copy the `/dev/serial/by-id/...` path.
- **I added a device but nothing happens.** Press the physical button once and
  check the entity again. Battery-less devices only report when used, and they
  stay `unknown` until their first telegram.
- **Radio learning finds nothing, or says Home Assistant is already
  listening.** Since 2.20.0 the screen that follows 60 seconds of listening
  without a new device says how many radio messages the dongle received
  meanwhile and names the already-configured devices it heard, then offers to
  listen again, to type the ID instead or to choose another method. You do not
  need radio learning to add a device: **+ Add device** on the integration page
  takes the ID directly.
- **"Add device" says the ID is already configured.** The device exists:
  open it and use **Reconfigure**.
- **All entities are unavailable.** Check that the dongle is plugged in; the
  integration reconnects by itself.

### Full list

- **"No valid dongle found for this path"** when adding the integration
  Use the `/dev/serial/by-id/...` alias, make sure no other integration or container opens the port, and that the user running Home Assistant may access it.
- **Repair issue "The EnOcean serial worker stopped"** and all entities unavailable
  The dongle was unplugged, the port vanished or a response timed out. Reconnect the dongle: the integration retries on its own (2 s to 60 s between attempts) and the issue clears itself. Reloading the integration (**Settings → Devices & services → EnOcean Custom → ⋮ → Reload**) retries immediately.
- **Error "The dongle has not reported its Base ID"** on a switch
  The start-up `CO_RD_IDBASE` read was refused or lost. The integration retries it automatically (three attempts with backoff); wait a few seconds or reload.
- **Error "The dongle refused to queue the command"**
  The serial worker is stopped or its transmit queue is full. Check the Repair issue and the logs.
- **A rocker/contact entity never changes**
  Confirm the four-byte ID with a learn session or the passive radio test; the row must use the sender ID printed in the telegram, not the dongle's Base ID.
- **A switch stays `unknown` after a command**
  Normal until the actuator answers with its status telegram. If it never does, the module is not paired with the dongle's Base ID: run the guided pairing or UTE association.
- **A D2-01 switch stays `unknown` after a restart**
  Press its **Refresh state** button, or enable **Configure → Settings → D2-01 actuators** to ask every D2-01 actuator once after each start-up. If the button leaves it `unknown`, the actuator did not answer within 300 ms: check pairing, range (signal strength sensor) and that the row's channel matches the actuator's output.
- **The power and energy of a metering plug never change**
  The plug only answers queries. Press **Refresh state**, or set **Configure → Settings → D2-01 actuators → Read the measurements of metering actuators every (minutes)** above 0. No **Power** or **Energy** entity on the device: open it, choose **Reconfigure** and tick **Enable consumption metering** (offered when its declared profile reports on query, such as `D2-01-0B`).
- **The power shown right after switching a metering plug looks wrong**
  The read taken about 3 seconds after a command is a running average that still mixes the load before and after the switch (a 14 W lamp read 4 W after switching on, 8 W after switching off). The next periodic read brings the settled value; do not trigger an automation on that first figure.
- **A NodOn ASP plug answers the association but the device is not saved, or it ignores commands afterwards**
  Its UTE exchange toggles the association: a plug that already knew the gateway has just been disassociated. Reset it (hold the button about 5 seconds until the LED turns orange), keep it about one metre from the dongle, check the output (channel 0 for the metering ASP-2-1-01, channel 1 for the ASP-2-1-00) and run the association once more. See [docs/nodon-asp-pairing.md](docs/nodon-asp-pairing.md).
- **"Add device" says the ID is already configured**
  That sender already has a subentry (one per EnOcean ID). Open that device to reconfigure it, or use **Configure → Add a device** to add another channel/row to the same sender.
- **The listening screen closes at once with "Invalid flow specified" (Home Assistant 2026.12, integration 2.19.0 or older)**
  That frontend reads a flow again right after showing a progress screen, and up to 2.19.0 the listening step took any second read for an expired window. 2.20.0 keeps listening. On an older version, add the device with **+ Add device** on the integration page instead.
- **"Add a device" says Home Assistant is already listening for a device** (up to 2.19.0: "A teach-in window is already in progress")
  Up to 2.16.8 the admin panel caused this itself: **Open commissioning** and every **Adopt** button silently started a hidden 60-second learning window, so the dialog you opened next was always refused, and clicking again restarted the window ([#14](https://github.com/szymkiewiczmathieu/ha_enocean_custom/issues/14)). Update the integration and reload the browser tab (or restart the mobile app) so the new panel script is loaded; the panel no longer starts any learning window. On an older version, do not go through the panel: open **Settings → Devices & services → EnOcean Custom** directly, wait one minute, then choose **Configure → Add a device**.
  Otherwise, only one 60-second learning window can run at a time, shared with the passive radio probe and the `enocean_custom.learn` action (check your automations and scripts for it). Close any other EnOcean options dialog or browser tab still on a learning step and wait for the previous window to finish (restarting Home Assistant clears a stuck window). Note that radio learning ignores senders already configured in the UI or YAML: for a device you already added with **+ Add device**, use **Reconfigure** rather than radio learning.
- **The Add device form is not pre-filled after "Add this device" in the panel**
  Since 2.20.0 **Add this device** works while IDs are masked. Up to 2.19.0 the button was called **Adopt** and asked for **Show IDs** first: if you still see it after updating, reload the browser tab (or restart the mobile app) so the new panel script is loaded. The pre-fill lasts ten minutes and applies to **+ Add device** and **Configure → Add a device → Enter its ID or scan its QR code**; it disappears once that ID is configured. "This transmitter is no longer in the passive inbox" means the integration was reloaded or the observation was evicted: use the device again, or type its ID by hand.
- **A device deleted under 2.10.x came back after upgrading again**
  Its subentry still existed; subentries win over the `ui_devices` mirror on upgrade. Delete the device from its page once more.
- **After the upgrade a device shows no entities**
  Check the log for `Migrated EnOcean entry to minor version 3`; download the integration diagnostics and look at `subentries.legacy_rows` (should be 0) and the device diagnostics `in_subentry` (should be true). Reload the integration once; if a row stays legacy, its sender has a malformed row in `.storage` that was never a working entity.
- **Handle shows `unknown`**
  Only the documented F6-10-00 nibbles map to `open`/`tilt`/`closed`; any other value is deliberately `unknown`.
- **Repair issue "… has gone silent"** or a sensor/contact is unavailable while the dongle works
  Silence detection is enabled for that category and the timeout elapsed. Check the device's battery/energy harvesting and range (signal strength sensor), or raise/disable the timeout under **Configure → Settings → Availability and silent devices**.
- **Repair issue "… needs its smoke detector profile declared"**
  The row is a `smoke` binary sensor without a declared profile and it receives F6-05-02 telegrams the rocker decoder cannot interpret, so the entity may never report an alarm. Use **Configure → Repair or check a device → Set the profile of a device that shows no values** and enter `F6-05-02`; the entity keeps its identity.
- **`Message incomplete, buffered_bytes=N` in older logs**
  A serial read ended inside the six-byte ESP3 header and the next read completed the frame: ordinary fragmentation, nothing was lost. It is no longer logged as a warning (it stays available at debug level) and is counted as `partial_header_reads` under `dongle.esp3_framing` in the integration diagnostics. The other counters there are real link faults and are still logged as errors: `header_crc_errors`, `data_crc_errors`, `invalid_frame_lengths`, `frame_timeouts`. A few of those over weeks are noise; a steady stream points at the cable, a USB hub or interference.
- **Need details for a bug report**
  Enable debug logging for `custom_components.enocean_custom` and download the diagnostics (identifiers are redacted).

## Diagnostics and support

Use **Download diagnostics** when reporting an issue, either on the integration
(serial worker health, counters, dongle version, availability settings) or on a
single device (its configured rows by shape, radio facts from the inbox, the
last raw telegram with its sender bytes blanked, and its entities). Both exports
redact identifiers, names and the serial path. Include the Home Assistant and
integration versions, dongle model, exact profile, reproduction steps, and
redacted logs. See [SUPPORT.md](SUPPORT.md) for the issue checklist and support
options.

## Hardware-free development

`scripts/fake_esp3_module.py` is a standard-library ESP3 peer used by the
integration tests. It implements the frame CRCs and the actual start-up
requests made by this integration; it is not a fake dispatcher or a mock of
`EnOceanDongle`.

```bash
python3 scripts/fake_esp3_module.py --link /tmp/enocean-fake
```

Configure the printed pseudo-terminal (or its stable symbolic link) as the
serial device. For a network-link and reconnection test, use `--listen 0` and
configure the printed `socket://127.0.0.1:<port>` URL. Listening is restricted
to loopback. Interactive commands include `rps`, `1bs`, `4bs`, `vld`, `d2-01`,
`a5-20-04` and `d2-05`; `quit` closes the emulator. Examples:

```text
rps 10 058F2233 30
d2-01 0 100 058F2233
a5-20-04 40 058F2233
d2-05 60 058F2233
```

The D2-05 position is the specification percentage (0 open, 100 closed).
Tests also cover the real communicator's outgoing radio request, CRC-checked
responses, lost TCP link, bounded reconnect and clean unload. The emulator
never opens physical radio hardware and proves no RF behavior.

## Release and licensing

- [CHANGELOG.md](CHANGELOG.md) is the release record.
- Each release carries one asset, `enocean_custom.zip`, from which HACS
  installs and updates the integration (`hacs.json`: `zip_release`). It is the
  content of `custom_components/enocean_custom/`, built reproducibly by
  `scripts/build_release_zip.py`; the maintainer procedure is in
  [docs/releasing.md](docs/releasing.md).
- [NOTICE](NOTICE) lists third-party attributions; the vendored EnOcean library
  retains its MIT license.
- This is an independent custom integration, not the official Home Assistant
  EnOcean integration.
