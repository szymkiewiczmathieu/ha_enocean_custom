# Ubiwizz EnOcean installation profile

This guide covers the documented Ubiwizz UBID1507C two-channel micromodule,
HOPPE/Ubiwizz handles, D5-00-01 contacts, and existing NodOn SmartPlugs. It is
an integration and diagnostics guide, not hardware certification or a claim
that a radio ID identifies a product.

## Scope and source boundary

| Equipment                      | Explicit profile or configuration                      | Integration behavior                                                 |
| ------------------------------ | ------------------------------------------------------ | -------------------------------------------------------------------- |
| Ubiwizz UBID1507C              | `ubiwizz_ubid1507c`, `D2-01-12`, channels `0` and `1`  | Two default `switch` entities with channel-specific D2 feedback.     |
| HOPPE/Ubiwizz connected handle | `F6-10-00`, `sensor` with `device_class: windowhandle` | Reports `closed`, `open`, `tilt`, or `unknown`.                      |
| Magnetic/contact transmitter   | `D5-00-01`, `sensor` with `device_class: contact`      | Reports `open` or `closed`; 1BS teach-in values do not change state. |
| NodOn ASP SmartPlug            | `D2-01-0A` on channel `1`, `D2-01-0B` on channel `0`   | Since 2.19.0 the same UTE flow associates both plugs; see [nodon-asp-pairing.md](nodon-asp-pairing.md). |

The UBID1507C profile must be selected explicitly. It is **not** inferred from
a D2 telegram, EURID, QR label, or the `D2-01-12` EEP. The official material
documents two 5 A outputs and `D2-01-12`, but an EEP alone is not a product
identity.

- [Official UBID1507C manual][ubiwizz-manual]
- [Official UBID1507C product page][ubiwizz-product]

## UBID1507C outputs and feedback

Configure one default switch for each output. The explicit profile accepts only
channels `0` and `1`; an unprofiled generic `D2-01-12` switch retains the
integration's generic channel range.

```yaml
switch:
  - platform: enocean_custom
    name: Ubiwizz kitchen output 1
    id: [0x01, 0x02, 0x03, 0x04] # Replace with this module's EURID
    eep: D2-01-12
    actuator_profile: ubiwizz_ubid1507c
    channel: 0

  - platform: enocean_custom
    name: Ubiwizz kitchen output 2
    id: [0x01, 0x02, 0x03, 0x04] # Same module EURID, different channel
    eep: D2-01-12
    actuator_profile: ubiwizz_ubid1507c
    channel: 1
```

A D2-01 `CMD 0x4` Actuator Status Response updates only the matching channel.
Output value `0` is off; any value above `0` is on. `d2_channel`,
`d2_output_value`, power-failure fields, and `last_status` are feedback
attributes.

ESP3 `OK` acknowledges delivery to the USB dongle only. It does not prove that
the module switched its output, retained a configuration change, or belongs to
the configured profile. The entity state remains unknown until matching D2
status is received.

### UTE association from the module's request

The UBID1507C manual describes the local physical sequence. For **output 1**,
make exactly three short `PRESS` presses. For **output 2**, make three short
presses, wait for the red LED to flash, then make one additional short press.
Never make four rapid presses, and never hold `PRESS` for eight seconds: that is
the factory-reset procedure. Verify the actual module revision and LED behavior
in the manual.

For Home Assistant association, select **Associate a Ubiwizz module from its
UTE request**, enter the module EURID from its label (a typed `AA:BB:CC:DD` ID
or supported 30S/1P label), and choose **Output 1** or **Output 2** (the default
is Output 1). The internal channel values remain `0` and `1`. The output choice
selects the stored row only; it is never written into a UTE telegram. The first
form only prepares the association and sends no radio. Confirm the second form
to arm a listener bounded to 180 seconds, then start the local PRESS sequence.

**A successful UTE association toggles this module's association with the
gateway.** If it is already associated with this gateway, another successful
association disassociates it. Run only one armed cycle and one PRESS sequence
per output, then let the application verification finish. Do not immediately
repeat PRESS because the module is temporarily silent while it remains in its
local association mode.

The module transmits its UTE teach-in request (RORG `D4`, CMD0). Home
Assistant answers only when every check passes:

| Check         | Accepted                                                                              |
| ------------- | ------------------------------------------------------------------------------------- |
| Sender        | exactly the entered EURID                                                             |
| Request       | teach-in or not-specific (never delete), bidirectional, response expected                 |
| Profile       | `D2-01-08` or `D2-01-12`, manufacturer `0x046`                                        |
| DB5 (compatibility) | the selected output, `0xFF` (all channels), or observed `0x02` meaning **two channels**, not output 2 |
| Freshness     | parsed less than 500 ms before the check                                              |
| Base ID       | resolved on the dongle                                                                |
| Identity      | no matching row, one unproven switch row, or one exact UTE switch row eligible for consented retry; no YAML sender |

If the selected `(EURID, output)` already exists as one UI switch row with no
`radio_metadata`, with manual evidence, or with `profile_unknown`, the flow
offers an in-place conversion instead of a collision. The confirmation names
that row and must be accepted **before** the listener is armed. An existing
default switch with `exact`, `radio_declared` Ubiwizz manufacturer/EEP metadata
is instead offered a **separate retry consent** naming that row and repeating
the toggle warning. Assisted rows, product-proven rows, exact rows not matching
that UTE origin, multiple matching rows, another platform at that identity, or
a sender still declared in YAML remain refused.

After the full UTE exchange **and matching application feedback**, an unproven
row is replaced rather than deleted and recreated: its name, entity ID, unique
ID, registry device, area and config subentry are preserved, and no `_2` entity
is created. On a two-output module only the selected output's row changes.
`switch_type` becomes `default`, so subsequent commands are directed D2 frames
sent from the gateway Base ID. The old actuator profile and other legacy
row-specific fields are not retained: UTE proves the module-declared EEP, not
the product identity. The entered replacement name is ignored in favour of the
existing name. An exact-row retry writes the original options back unchanged.
A timeout, refused request, cancellation, transport error, or missing D2 status
leaves every existing option unchanged.

**The conversion is not reversible from the interface.** Take a Home Assistant
backup before association; restoring that backup is the rollback path. Do not
delete the row to recreate it.

Any other telegram is ignored silently; the received DB5 value is logged at
debug level. A matching request that is already too old aborts the flow with
"deadline missed" and is deliberately not answered.

The single response is a directed standard UTE telegram whose data bytes
DB5..DB0 are copied from the request, sent from the resolved dongle Base ID to
the module EURID:

```text
D4 91 [DB5 from request] 46 00 [12 or 08] 01 D2 [dongle Base ID] 00
optional: 03 [module EURID] FF 00
```

The listener closes before the response is queued, so one session answers at
most one request. The dongle must report the physical serial write of that exact
packet and ESP3 `OK` within 30 seconds. This is only transport evidence. The
flow then displays a verification phase and sends read-only D2-01 CMD3 status
queries to the selected sender/output: immediately, then every 10 seconds, for
at most four attempts (nominally 0, 10, 20 and 30 seconds). Each attempt uses
the EEP's 300 ms CMD4 response window after its physical write (plus the bounded
ESP3 transport wait). The spacing covers the observed roughly 30-second
association period without an unbounded loop; no status query is sent before
the accepted UTE response, and no relay command is sent by this flow.

Only a matching CMD4 status response from that sender and output completes the
proof. The row is then created, converted, or confirmed for retry with EEP and
manufacturer taken from the module's request (`radio_declared`, `exact`). If no
response arrives, the flow explains that the module did not confirm, may have
toggled out of association, and should be retried only once; no options are
written and an existing row remains strictly unchanged. An unavailable Base ID,
queue refusal, missing write confirmation, rejected ESP3 result, or collision
found during verification likewise ends the flow without saving a device.

Normal directed D2 feedback and safe `turn_on`/`turn_off` control remain the
final field validation. ESP3 `OK` on that control path is also only transport
evidence.

#### Troubleshooting: converted row but silent module

A row marked `exact` by an older release after only ESP3 `OK` is not proof of
current control. If that UTE-created default switch no longer answers, **do not
delete or recreate it**. Start the same UTE flow for that EURID and output,
review the dedicated retry warning, and run one armed cycle plus one PRESS
sequence. A successful retry associates the module again and preserves the raw
row and all registry identities. If verification fails, the row stays exactly
as it was and the other output is untouched. Repeating the sequence without
waiting can simply toggle the association off again.

### Passive radio test

**Passively test a module radio signal** arms the same bounded listener for an
entered EURID and reports whether one complete UTE or non-UTE telegram from
that module reached the dongle. It never transmits, never creates a device, and
never changes options. Use it to tell a module that is not heard at all from a
module that speaks an unexpected protocol before retrying the association.

## Repeater boundary

The options-flow **Ubiwizz repeater diagnostic** remains intentionally
no-radio. It accepts only documented candidate labels and levels for an
operator note; it reads no repeater state, creates no entity, persists no
request, and transmits no ERP1 or ESP3 packet. `CO_WR_REPEATER` configures the
USB gateway, not a Ubiwizz module.

### Evidence and exact command

Four independent implementation inputs now document a separate, explicit
module-repeater write:

1. The official Decelect/Ubiwizz [UBID1507C technical
   sheet][ubiwizz-repeater-sheet] states: **« Ce module répond à la fonction
   répéteur de signal. »**
2. The [Jeedom community repeater thread][jeedom-repeater-thread] reports that
   Jeedom and DolphinView can configure D2-01 NodOn/Avidsen actuators by radio
   after association. It distinguishes persistent radio configuration from
   volatile local-button configuration, while also reporting firmware-dependent
   results. Treat persistence and even support as **unproven for each installed
   UBID1507C firmware until the field test below passes**.
3. The open-source `repeater()` implementation in Jeedom's openenocean lineage
   ([available NextDom source][openenocean-repeater-source]) defines the D2-01
   variant used here: RORG `0xD1` (MSC, Manufacturer Specific Command), header
   `00 46 08`, then mode and level. The complete ERP1 data is:

   ```text
   D1 00 46 08 mode level <gateway Base ID, 4 bytes> 00
   off:     mode=00 level=00
   level 1: mode=01 level=01
   level 2: mode=01 level=02
   optional data: 03 <module EURID, 4 bytes> FF 00
   ```

   This is a directed `RADIO_ERP1` telegram to the module. The source also has a
   `D1 46 00 08` variant for other profiles; this integration deliberately uses
   only the `D1 00 46 08` variant specified for the Ubiwizz D2-01 case.
4. `device_catalog.py` fixes `manufacturer_id=0x046` for
   `UBIWIZZ_LIGHT_D2_01_08`, based on the operator-supplied DolphinView capture.
   The `0x46` in the open-source frame therefore exactly matches the Ubiwizz
   manufacturer ID; it is not a guessed value.

### Device-page select and explicit Home Assistant action

Every eligible switch row exposes a **Repeater** configuration select on the
same device page: an explicit UBID1507C profile, or a UTE row captured with
manufacturer `0x046` and a `D2-01-xx` EEP. A bare D2 EEP is not accepted as
product proof. Choose **Off**, **Level 1** or **Level 2**; this is the normal
interface for the one-module field procedure below.

Each choice sends exactly one MSC command, serialized with the other D2-01
commands. Nothing is sent while entities are set up, at start-up, by the options
flow, or by an integration-created automation. There is no module-state
read-back. ESP3 `OK` only proves that the dongle accepted the serial command;
it does not prove radio reception, activation, or persistence. The select
therefore starts **unknown** after every restart and is never restored. After
an accepted write, its option is only the **last level requested in this Home
Assistant session**, not a proven state of the module. It changes no switch
state.

The entity action `enocean_custom.ubiwizz_set_repeater` remains available for
scripts and automation. It accepts an explicit UBID1507C profile or a UTE row
captured with manufacturer `0x046` and EEP `D2-01-08` or `D2-01-12` (including
the production modules converted as `D2-01-12`), or EEP `D2-01-0A` or
`D2-01-0B` (NodOn plugs). Replace the example entity
with the actual module entity, then call:

```yaml
action: enocean_custom.ubiwizz_set_repeater
target:
  entity_id: switch.degagement_etage_central
data:
  level: 1
```

Levels are `0` (off), `1` and `2`. The action uses the same transport and
translated failures as the select. It is scriptable so an operator may later
choose to reapply a level after an outage, but **do not add such an automation
before power-cycle persistence has been measured**.

### One-module field validation

1. Use only the central **Dégagement étage** module first. Keep the dongle's own
   repeater off so it cannot confound the result, and record the current
   **Repeater hops / Sauts de répéteur** and RSSI history for **Sol en Verre**
   (baseline about `-91 dBm`), **Chambre Manon** (`-91 dBm`) and **Escalier**
   (`-86 dBm`).
2. Choose **Level 1** in that module's **Repeater** select once. Do not press
   PRESS and do not repeat the command merely because ESP3 returned `OK`.
3. Generate fresh telegrams from the three weak devices. Success requires their
   hop diagnostics to become `1` and their new packets to arrive through the
   module; compare RSSI with the baseline rather than treating one improved
   sample as proof. If hops stay `0`, record the firmware as unconfirmed and do
   not deploy the action elsewhere.
4. Test `level: 0` once and verify that new weak-device telegrams return to hop
   `0`. This is the rollback. Level `2` should be tried only after level `1` and
   rollback are understood, because it adds radio traffic.
5. Only after activation and rollback pass, perform a controlled power cut of
   the same module and repeat the hop/RSSI observations. This establishes whether
   that firmware retains the radio-written setting. Only then consider an
   explicit reactivation automation; never describe the setting as read back.

## Incoming devices

### HOPPE/Ubiwizz handles: F6-10-00

Create a sensor with `device_class: windowhandle` only after explicitly
selecting or declaring `F6-10-00`. Ordinary RPS telegrams do not declare their
EEP and are not silently classified as handles.

```yaml
sensor:
  - platform: enocean_custom
    name: Bedroom handle
    id: [0x05, 0x06, 0x07, 0x08] # Replace with the handle EURID
    device_class: windowhandle
```

| DB0 high nibble                          | Handle state |
| ---------------------------------------- | ------------ |
| `0xC` or `0xE`                           | `open`       |
| `0xD`                                    | `tilt`       |
| `0xF`                                    | `closed`     |
| Other values or a truncated RPS telegram | `unknown`    |

The decoder follows the F6-10-00 high nibble and ignores its documented
don't-care low nibble.

### D5-00-01 contacts

Use `device_class: contact` for a 1BS contact. The historical
`shuttercontact` class remains an alias for existing configurations and entity
identities.

```yaml
sensor:
  - platform: enocean_custom
    name: Pantry contact
    id: [0x09, 0x0A, 0x0B, 0x0C] # Replace with the contact EURID
    device_class: contact
```

| D5 DB0           | Contact state                                  |
| ---------------- | ---------------------------------------------- |
| `0x08`           | `open`                                         |
| `0x09`           | `closed`                                       |
| `0x00` or `0x01` | Ignored 1BS teach-in; prior state is retained. |

## Safe validation checklist

1. Record each EURID, room, module, output channel, and intended load before
   configuring entities. Never reuse the example IDs.
2. For a UBID1507C, configure both explicit profile rows and verify that status
   on one channel does not affect the other.
3. Confirm closed, open, and tilt telegrams for every handle before relying on
   an automation. Unsupported values intentionally report `unknown`.
4. Associate a NodOn ASP plug with its own procedure
   ([nodon-asp-pairing.md](nodon-asp-pairing.md)): the `D2-01-0A` plug answers
   on channel `1`, the metering `D2-01-0B` plug on channel `0`, and the plug is
   reset before its single association press.
5. For relay control, treat ESP3 `OK` as dongle transport evidence only. Validate
   the physical result and power-cycle behavior separately on safe hardware.
6. Keep local association and mains work outside routine Home Assistant
   deployment. Use the Ubiwizz repeater action only through the explicit
   one-module procedure above; the diagnostic itself stays radio-silent.

## References

- [Ubiwizz UBID1507C manual][ubiwizz-manual]
- [Ubiwizz UBID1507C product page][ubiwizz-product]
- [Official Decelect UBID1507C technical sheet: signal-repeater capability][ubiwizz-repeater-sheet]
- [Jeedom community: actuator repeater configuration and firmware reports][jeedom-repeater-thread]
- [Open-source openenocean `repeater()` frame construction][openenocean-repeater-source]
- [EnOcean Serial Protocol 3 specification][esp3-spec], ERP1 framing and optional data
- [EnOcean Equipment Profiles specification][eep-spec], F6-10-00, D5-00-01, and D2-01
- [Home Assistant EnOcean documentation][ha-enocean]

[ubiwizz-manual]: https://ubiwizz.com/index.php?controller=attachment&id_attachment=927
[ubiwizz-product]: https://ubiwizz.com/l-offre-produits-ubiwizz/11905-micromodule-radio-enocean-2-canaux-2x5a.html
[ubiwizz-repeater-sheet]: https://media.adeo.com/marketplace/MKP/84684574/7a62424d1dc3e96133afe243d5b17104.pdf
[jeedom-repeater-thread]: https://community.jeedom.com/t/mode-repeater-enocean/25158
[openenocean-repeater-source]: https://github.com/NextDom/plugin-enocean/blob/master/resources/openenoceand/enocean/learn.py
[esp3-spec]: https://www.enocean.com/wp-content/uploads/Knowledge-Base/EnOceanSerialProtocol3-1.pdf
[eep-spec]: https://www.enocean-alliance.org/wp-content/uploads/2017/05/EnOcean_Equipment_Profiles_EEP_v2.6.7_public.pdf
[ha-enocean]: https://www.home-assistant.io/integrations/enocean/
