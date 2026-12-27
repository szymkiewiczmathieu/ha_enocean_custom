# NodOn ASP-2-1-x0 smart plugs: pairing

This guide associates a NodOn EnOcean smart plug with Home Assistant and, for
the metering model, sets up its power and energy sensors. It is written from
radio captures of two plugs on one installation (2026-12-18). What those
captures do not cover is listed [at the end](#what-is-not-proven).

## Which plug, which output

| Plug | EEP it announces | Output to select in Home Assistant | Consumption |
| --- | --- | --- | --- |
| ASP-2-1-01, with metering | `D2-01-0B` | **Output 1 (channel 0)** | Power (W) and energy (Wh), on query only |
| ASP-2-1-00, without metering | `D2-01-0A` | **Output 2 (channel 1)** | None |

Both plugs have a single socket, but they do not report it on the same I/O
channel: the metering plug answers as channel 0, the other one as channel 1.
The output is therefore your choice in the form. Home Assistant never deduces
it from the plug's request, because both plugs put the same value there
(`0x01`, their number of channels) whatever the channel they answer on.

You also need the plug's EnOcean ID (EURID): eight hexadecimal digits printed
on its label, typed as `01:A2:B3:C4`.

## Procedure

Do the steps in this order. The order matters more than the speed.

1. **Put the plug near the dongle.** Plug it into a socket about one metre
   from the USB dongle for the association. Move it to its final place once it
   works.
2. **Reset the plug.** Hold its button about 5 seconds, until the LED turns
   orange, then release. [Why the reset comes first](#why-the-reset-comes-first)
   is explained below; do it even on a plug you believe is new.
3. **Open the association form.** **Settings → Devices & services → EnOcean
   Custom → Configure → Add a device → Associate a Ubiwizz module or a NodOn
   smart plug**. Enter a name, the EURID and the output from the table above.
4. **Arm the listener.** Tick the confirmation box and submit. Home Assistant
   now listens for this plug's request for 180 seconds. It has not transmitted
   anything.
5. **Only now, press the plug's button about 2 seconds**, until the LED turns
   red, then release. Do this **once**.
6. **Wait for the result.** Home Assistant answers the plug's request, then
   asks the selected output for its state. The device is saved as soon as the
   plug answers (within three seconds in both captures); without an answer the
   check gives up after about 30 seconds and saves nothing.

Home Assistant must be listening **before** the 2-second press. The plug
transmits its request when you press; Home Assistant only answers a request it
has just heard (less than 500 ms earlier) from the exact EURID you typed, and
never answers a request outside this armed session.

### What you get

- A `switch`. Its state is the one the plug reports itself (status telegram),
  never the command alone. A **Refresh state (channel N)** button asks the
  plug for its state on demand.
- For the metering plug only: a **Power** sensor (W) and an **Energy** sensor
  (Wh) on the same device. See [Reading the consumption](#reading-the-consumption).

A metering plug configured before 2.19, or added by hand with its profile
declared, has no such sensors: open the device on the integration page, choose
**Reconfigure** and tick **Enable consumption metering**. The switch keeps its
entity, its unique ID and its name.

If a switch already exists for this EURID and output, Home Assistant shows a
consent screen before arming the listener. A row without radio proof is
converted in place once the plug has answered; a row created by an earlier
association is retried and left as it is. Both keep the entity, its name and
its area. Reset the plug before consenting, for the reason given below.

## Why the reset comes first

The plug's request is of the "not specified" kind: the same request means
*teach-in or deletion of teach-in*, and the plug decides which one applies. A
plug that does not know the gateway learns it. A plug that already knows it
takes the very same exchange as a deletion: Home Assistant's answer is
accepted, and the plug then stops obeying.

A plug can already know the gateway without Home Assistant having a device for
it: an earlier attempt whose state check failed because the plug was too far
away, or a device that was later deleted in Home Assistant. That is what
happened to the `D2-01-0A` plug of the captured installation: its request was
answered, then it ignored every query and command. After a reset, one metre
from the dongle, the same procedure succeeded.

A reset erases every association the plug holds. The single exchange that
follows can then only be a teach-in. This is also why the 2-second press is
done once: a second successful exchange would undo the first.

## If it does not work

| Message in Home Assistant | What happened | What to do |
| --- | --- | --- |
| *No matching UTE request was received before the listening window expired* | The plug's request did not arrive, or it failed a check: EURID mistyped, press too short or done before arming, plug out of range. | Check the EURID, bring the plug closer, then start again from the reset. |
| *The UTE response was accepted, but the module did not answer the bounded D2 status checks* | The plug took the answer but stayed silent on the selected output: wrong output for this model, plug too far away, or a plug that already knew the gateway and has just been disassociated. | Check the output against the table, reset the plug, start again once. Do not repeat the press in a loop: each successful exchange toggles the association. |

With debug logging enabled for `custom_components.enocean_custom`, a request
that is not answered is logged with the name of the check it failed (sender,
flags, EEP, manufacturer, DB5, freshness) and its field values. The sender ID
is never written to the log.

After the association, a switch that stays `unknown` when you press **Refresh
state** means the plug did not answer within 300 ms: check the range (enable
the **Signal strength** diagnostic sensor of the device) and the output.

## Reading the consumption

The metering plug never sends its measurements on its own, not even when it
switches. It only answers a query. There are two ways to send one:

- **Refresh state** asks for the state, the energy and the power, once.
- **Configure → Settings → D2-01 actuators → Read the measurements of metering actuators
  every (minutes)**. `0`, the default, sends nothing. From `1` to `1440`,
  every metering plug is asked for its energy and its power at that period,
  and once about 3 seconds after each ON/OFF command Home Assistant sends to
  it. Saving the setting reloads the integration.

The read costs two short telegrams per plug (one for energy, one for power).
All queries of the integration share one queue: one at a time, at least
250 ms apart, never repeated when the plug stays silent. A missed read is
simply replaced by the next one.

Three things to know when you use the values:

- **The power read 3 seconds after switching is not settled.** The plug
  reports a running average. With a 14 W lamp the capture shows 4 W about 3
  seconds after switching on, 8 W about 3 seconds after switching off, and
  14 W from 19 seconds on. The read after a command tells you that the
  consumption changed; the next periodic read gives the settled value. Do not
  trigger an automation on the exact figure of that first read.
- **Only commands sent by Home Assistant are followed by a read.** Switching
  the plug with its own button is not; the next periodic read picks it up.
- **Between two reads the sensors keep their last value.** With a period of 5
  minutes, a load that runs for one minute between two reads shows in the
  energy counter but not in the power sensor.

If an automation of yours pressed **Refresh state** on a schedule to obtain
these values, the setting replaces it: remove the automation once the period
is set, so that the plug is not queried twice.

## Plug settings

**Configure → Settings → NodOn plug: LED, button and power cut settings**
writes the plug's local settings with one telegram (D2-01 CMD `0x2`, EEP 2.6.7
pp. 133-134). It has not been tested on a real plug yet.

- **Every setting is overwritten.** The telegram has no "keep" value. The form
  starts empty and asks for all five: status LED (day or night), state after a
  power cut, the plug's button, power failure detection, and the switches
  paired directly with the plug.
- **Nothing is sent until you tick the confirmation box and submit.** No
  start-up, automation or entity ever sends this telegram.
- **Only two settings can be checked.** After the write, Home Assistant asks
  for the plug's state once. The answer carries the button and the power
  failure detection settings, and the result screen says whether they match.
  Check the LED, the state after a power cut and the paired switches on the
  plug.

**Repeater.** A plug associated through the guided flow has a **Repeater**
select. It sends the same manufacturer telegram as for the Ubiwizz modules
(`D1 00 46 08`). Its level stays unknown until you choose one; the displayed
value is then the last one requested, not one read from the plug.

**Auto-off is not offered.** It belongs to CMD `0xB`, and the EEP capability
table does not give "Auto OFF" to `D2-01-0A` or `D2-01-0B`.

## Radio reference

Values captured on the two plugs. `<base>` is the dongle Base ID, `<plug>`
the plug EURID.

| Step | Telegram | Meaning |
| --- | --- | --- |
| Request, metering plug | `D4 A0 01 46 00 0B 01 D2 <plug>` | UTE query: bidirectional, response expected, request type "not specified"; DB5 `0x01`; manufacturer `0x046` (NodOn); EEP `D2-01-0B` |
| Request, plug without metering | `D4 A0 01 46 00 0A 01 D2 <plug>` | Same, EEP `D2-01-0A` |
| Answer | `D4 91 01 46 00 0B 01 D2 <base>` (`0A` for the other plug) | One directed UTE response, teach-in accepted |
| State query, channel 0 | `D2 03 00 <base>` → `D2 04 60 E4 <plug>` / `D2 04 60 80 <plug>` | Metering plug: on (100 %) / off |
| State query, channel 1 | `D2 03 01 <base>` → `D2 04 61 E4 <plug>` / `D2 04 61 80 <plug>` | Plug without metering: on / off |
| Command | `D2 01 00 64 <base>` / `D2 01 00 00 <base>` (`01` instead of `00` for channel 1) | Switch on / off; the plug confirms with its state telegram |
| Energy query | `D2 06 00 <base>` → `D2 07 20 00 00 00 0A <plug>` | 10 Wh |
| Power query | `D2 06 20 <base>` → `D2 07 60 00 00 00 0E <plug>` | 14 W |

The acceptance rule for the request is deliberately narrow: exact EURID,
heard less than 500 ms earlier, a teach-in or "not specified" request (never
an explicit deletion), bidirectional with a response expected, EEP `D2-01-0A`
or `D2-01-0B`, manufacturer `0x046`, and DB5 equal to the selected channel, to
`0xFF` (all channels) or to `0x01` (the channel count both plugs send).
Anything else is left unanswered.

## What is not proven

- Two plugs were captured, one of each model, on one installation. Another
  hardware revision may number its output differently; if the state check
  fails on the documented output, reset the plug and try the other one.
- The LED colours and press durations are those observed on these two plugs.
- The periodic read sends the energy and power queries without a state query
  before them. In the captures each measurement query is answered on its own,
  but always shortly after a state query; the query-only sequence has not been
  captured yet.
- In the capture the energy counter went from 10 to 17 Wh in 78 seconds,
  across four ON/OFF operations of a 14 W lamp that cannot have used more than
  0.3 Wh in that time. Whether the plug counts switching transients has not
  been investigated; treat small energy differences around switching with
  care.
