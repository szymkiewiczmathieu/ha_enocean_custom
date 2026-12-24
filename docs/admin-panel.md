# EnOcean admin panel

The admin-only side panel is a single dependency-free JavaScript asset. It uses
Home Assistant theme variables, inline SVG icons and the existing authenticated
WebSocket commands. It loads no remote asset and adds no radio write or service.

It answers three questions in this order: is everything fine, how do I add a
device, and what exactly is on the air. The last one is for the curious and for
support; nobody has to open it to use the first two.

## Language

The panel follows the language of Home Assistant (`hass.locale.language`, then
`hass.language`). English and French are built in; every other language gets
English. The two tables have the same keys and the same `{placeholders}`, which
the Node test checks. Backend refusals are named by code and worded by the
panel in the user's language; the English wording is byte-identical to the
message the backend returns, which a Python test checks.

## Status line

Every tab except Gateway starts with one line: **Dongle connected** or
**Dongle not responding**, the time of the last radio message, the number of
configured devices and either **all fine** or **N to check**. The count is a
button that opens the Devices tab with the **To check** filter. When the dongle
does not answer, the line says what to check instead of the counts. The Add tab
keeps only the dongle state and the last message, so the line stays short while
you are busy with a device.

When the integration is not loaded at all, the panel says so in plain words
(most often the dongle is unplugged or changed port) instead of showing an
empty dashboard.

## Devices

- The tab lists configured devices only: one card per radio module. A module
  configured with several rows lists one line per row with its own name,
  *Channel N* and state. Transmitters that are not configured are not mixed in
  any more; one line under the cards says how many were heard and links to the
  Add tab.
- Cards are grouped into *Lights*, *Switches & relays*, *Shutters*, *Climate*,
  *Sensors & contacts*, *Rockers & buttons* and *Other devices*. Inside a
  group, cards that need a look come first, then names in alphabetical order.
- Each card carries one verdict, computed in the browser from the snapshot:

  | Verdict | When | Shown as |
  | --- | --- | --- |
  | Dongle down | the gateway is unavailable or its worker stopped | red accent, note pointing to the Gateway tab |
  | Silent, critical | a self-reporting device not heard for 24 hours or more | red accent, what to check |
  | Silent, warning | a self-reporting device not heard for 6 hours or more | orange accent, what to check |
  | Weak signal | the last message arrived below -85 dBm | orange accent, how to improve it |
  | Not heard yet | no message since the integration started | neutral note, no accent |
  | Fine | everything else | nothing |

  A *self-reporting* device transmits on a timer whether or not anything
  happens: a declared `A5-…` or `D5-…` profile, a heating valve, or a legacy
  sensor row whose class is temperature, humidity or power. Everything else (a
  wall switch, a remote, a window handle, a smoke detector, a relay, a dimmer, a
  plug) transmits only when it is used or when its output changes. Its silence
  says nothing about its health, so it never raises an alarm, however long it
  lasts. For a self-reporting device that was never heard, the silence is
  counted from the moment the integration started listening
  (`gateway.listening_since` in the snapshot).
- **To check** lists exactly the cards with a red or orange accent; **Active**
  and **Silent** split at one hour as before, and a never-heard device is
  silent. The search box matches name, entity, state, EEP, platform and, once
  revealed, ID.
- Signal bars use presentation thresholds, not a link-quality guarantee: four
  bars/Excellent at -60 dBm or higher, three/Good from -61 to -72, two/Fair from
  -73 to -85, and one/Weak below that. The exact dBm value and a word for the
  quality stay visible.
- After 24 hours without a message, a state is muted and labelled `last known`.
- Device icons use only the configured platform and declared EEP, never the
  sender ID: A5-02/A5-04/A5-10 temperature, D5-00/F6-10/A5-14 contact, F6-02
  rocker, D2-05 shutter, D2-01 light/socket, and climate radiator. Other or
  undeclared combinations use a generic radio icon.
- Details is a compact ghost control with a 44-pixel target that opens the
  normal Home Assistant entity dialog.

Each device entry in the snapshot has an additive `unit` field copied from the
entity state's `unit_of_measurement` attribute, or `null` when there is no state
or unit. It is not treated as an identifier and is present in anonymized and
revealed snapshots. The panel appends it to the state only when supplied.

## Add

The Add tab is a live view of the passive inbox the integration already keeps
(at most 64 unconfigured transmitters, in memory, emptied when the integration
reloads). It starts no learning window and sends nothing by radio.

- When the tab opens, the panel remembers how many messages each transmitter
  had sent. Whatever sends a message after that appears under **Heard just
  now**, with the number of messages received since the tab was opened. A card
  keeps its place once shown, so nothing moves under a finger; several
  transmitters that turn up in the same read are ordered with the ones that can
  be added first, then by signal strength.
- While the tab is open the panel reads the snapshot every two seconds instead
  of every thirty. The fast pace stops after ten minutes without any action in
  the tab, when the tab is left, and while the browser tab is hidden. A read is
  only a read: the screen is redrawn only when the snapshot changed, and a
  redraw waits for a press in progress to be released.
- Each card says what kind of transmitter it is in plain words. The hint comes
  from the telegram type alone (RPS, 1BS, 4BS, VLD): it is neither a product
  nor an EEP guess, and the form that follows still asks what the device is.
- **Add this device** sends the transmitter's opaque reference to the
  admin-only `enocean_custom/adopt` websocket command and opens the integration
  page: the **+ Add device** form (and **Configure → Add a device → Enter its
  ID or scan its QR code**) is then pre-filled with that transmitter for ten
  minutes. Nothing is saved until the form is submitted.
- A transmitter that is already configured shows *Already added* and its name,
  with no button. A transmitter that sent a UTE pairing request is pointed to
  the pairing flows. A transmitter below -85 dBm is marked as far away,
  possibly a neighbour's, and its button is not the primary one.
- **Start over** forgets what was heard in the tab and counts again from now.
- Transmitters heard before the tab was opened and not configured are folded
  under *N other transmitters heard earlier*, strongest signal first.
- **Other ways to add** explains the two cases the live view cannot cover: an
  actuator that has to be paired, and a device whose ID or QR code you already
  have. **Open the integration page** is navigation only.

### Adding without revealing IDs

Every row of `nearby` in the snapshot carries a `ref`: the first 16 hex digits
of an HMAC-SHA256 of the sender ID under a random key created with the inbox.
The key is never stored or sent; a reference therefore means nothing outside
the running integration, changes at every restart, and cannot be turned back
into an ID. `enocean_custom/adopt` accepts exactly one of:

- `ref`: 16 lowercase hex digits, resolved only against the transmitters
  currently in the inbox;
- `sender`: an exact `AA:BB:CC:DD` ID, as before.

Either way the command accepts only a transmitter that is currently in the
passive inbox and not yet configured; it sends no radio, persists nothing and
never opens a learn window. The panel prefers the reference, so it works while
IDs are masked. Rows also carry `configured` and, for a configured
transmitter, the `name` the user gave it.

## Telegrams and Gateway

- The telegram stream is off until Start is clicked. It holds at most 100
  in-memory lines and offers outlined Stop and neutral Clear controls. RPS,
  1BS, 4BS and VLD have separate non-status hues; SIMULATED uses a unique
  magenta dashed marker with an icon. RSSI appears only once per row.
- The Gateway tab keeps the detailed view: availability, worker health and
  relative last-packet time with four icon KPI tiles (radio entries, recently
  active devices, received packets, average RSSI), the activity chart,
  versions, repeater state and counters. Recently active means observed less
  than one hour ago. When the dongle is down the tab starts with what to check.

## Privacy

Sender IDs and the Base ID are masked by default. Masked placeholder rows are
not rendered; full identifiers appear only after **Show IDs** is selected.
Revealing them affects only the current panel instance and is not persisted.
The stream uses the same privacy mode. No partial identifier is shown.

## Packet activity chart

The Gateway tab includes 30 inline SVG bars estimating packets per minute for
the last 30 minutes. This is computed only in browser memory from the existing
`received_radio_packets` counter, sampled at most once every 25 seconds whatever
the tab reads for its own needs; there is no new backend field and no
persistence. Fewer than three samples displays `collecting…`.

The chart is an estimate, not a radio history database. A sleeping or closed
panel misses counter transitions, and packets between two samples are spread
uniformly over that interval. A decreasing counter (for example after a gateway
restart) is treated as a reset rather than a negative rate. The standalone demo
seeds a fictional 30-minute series so the chart can be reviewed immediately.

## Mobile and accessibility

Home Assistant tells the panel when the layout is narrow. The header then shows
a menu button that opens the Home Assistant sidebar (it fires
`hass-toggle-menu` and does nothing else), and the privacy control becomes an
icon with an accessible name.

At 600 pixels and below, four labelled SVG tabs stay at the bottom, filters
form one horizontally scrollable row inside their container, and the header
shortcut to the Add tab is hidden because the tab bar already offers it.
Content bottom padding includes the fixed tab height and
`env(safe-area-inset-bottom)`. Every device and Add grid uses
`repeat(auto-fill, minmax(260px, 1fr))`.

New transmitters in the Add tab are announced through a persistent
`aria-live` region. Relative times ("2 min ago") are updated in place, without
redrawing the panel.

The preview viewport meta tag includes `viewport-fit=cover` so safe-area CSS can
be exercised in device emulation. The production asset is a Home Assistant
custom element, not a document: Home Assistant owns the real page viewport and
this preview setting is deliberately not injected into it.

## Standalone preview

Open `scripts/panel_preview.html` from a browser. It loads the production asset
from `../custom_components/enocean_custom/www/enocean-custom-panel.js` and uses
only generic fictional devices and identifiers. No Home Assistant instance or
network service is needed.

URL parameters select the demonstration:

- `tab=devices`, `tab=nearby` (the Add tab), `tab=telegrams` or `tab=gateway`
- `theme=light` or `theme=dark`
- `lang=fr` shows the French panel; anything else shows English
- `narrow=1` passes the narrow flag Home Assistant sets on a phone
- `filter=all`, `filter=attention`, `filter=active` or `filter=silent`
- `search=attic` demonstrates client-side search
- `reveal=1` demonstrates the session-only identifier reveal
- `stream=1` clicks Start and emits five demo telegrams, including one simulated
- `press=2` on the Add tab simulates two presses on a new wall switch, one on a
  switch that is already configured and some traffic from a faint neighbour
- `older=1` unfolds the transmitters heard before the tab was opened
- `scenario=empty` (no device yet), `scenario=offline` (dongle not responding)
  or `scenario=unloaded` (integration not loaded)

The demo A5-02-05 telegram uses DB1 `0x76`, decoded by the vendored profile as
`tmp=21.49`; its summary is exactly that decoder output. The separate stale
device-state example is `21.4 °C`. The D2-01 telegram uses output byte `0x64`
and decodes as channel 0, output 100%. Python tests extract and decode these
exact preview bytes.

For a desktop capture, run from the repository root:

```sh
chromium-browser --headless --no-sandbox --disable-gpu --hide-scrollbars \
  --virtual-time-budget=5000 --window-size=1280,900 \
  --screenshot=/tmp/panel-devices.png \
  'file:///absolute/path/to/repo/scripts/panel_preview.html?tab=devices&theme=light'
```

Some Chromium builds enforce a 500-pixel minimum CLI window width. The shipped
390×844 mobile capture therefore uses exact CDP device emulation, not cropping.
`window.panelAudit()` reports document width, clipped or overflowing containers,
44-pixel touch targets, telegram row heights, fixed-tab clearance, activity
bars, the number of fully visible device cards, the cards of the Add tab, and
every websocket read, adoption request, navigation and service call the page
made. The required mobile gates are
`document.documentElement.scrollWidth <= viewport width` and at least two fully
visible cards at 390×844.

The preview is a test harness, not a substitute for checking the panel inside
the real Home Assistant frontend.

## Checks

```sh
node --check custom_components/enocean_custom/www/enocean-custom-panel.js
node tests/panel_logic_test.cjs
python -m unittest tests.test_panel tests.test_panel_js -v
```

The Node-backed unittest runs only when `node` is available. Without a DOM
library or a build step it checks signal quality and formatting, Unicode minus
signs, freshness, units and last-known state, declared-EEP icon selection,
repeater singular/plural labels, RORG names, activity sampling/buckets and
filters; the health verdict of every kind of device, sorting, the Add tab
bookkeeping (baseline, stable order, evicted transmitters), both language
tables and their parity; and, against the real click handler, that adding by
reference works while IDs are masked, that the panel names a transmitter
exactly once, that opening the Add tab only reads the snapshot, that shortcuts
and the menu button stay inside the panel, and that a periodic read redraws
only when something changed.

Preview images:

- [Devices, light desktop](images/panel-devices.png)
- [Telegrams, dark desktop](images/panel-telegrams-dark.png)
- [Add, dark desktop](images/panel-add-dark.png)
- [Add, 390×844 mobile](images/panel-add-mobile.png)
- [Devices, 390×844 mobile](images/panel-mobile.png)
