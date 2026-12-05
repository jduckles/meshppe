# Custom MeshCore Firmware for Mesh Tags as PPE

**Part of:** AREC MeshCore Personnel Safety Project (meshppe)
**License:** CC0 1.0 Universal — No rights reserved.
**Status:** Design report, December 2026. Nothing in here has been built or field-tested yet.

---

## How to read this report

This report asks what a custom MeshCore firmware would need to do so that a mesh tag can work as personal protective equipment (PPE): report where its wearer is, answer when a lead asks, raise an alarm, and do all of that over the public MeshCore mesh without being seen by, or being a burden to, everyone else on it.

It is grounded in the upstream MeshCore source and docs as they stood on 3 December 2026 (companion firmware `v1.19.0`, repository commit `a292187`). Where a statement comes from reading that code or those docs, the section points to the file. Where it is a design proposal or an inference that has not been checked against running hardware, it says so. Airtime figures are calculated, not measured.

---

## Summary

**Recommendation.** Fork the MeshCore **companion** firmware for the tags and add a small "PPE module" to it. Leave the repeaters on stock firmware. Run the lead's "base" as a stock companion radio plugged into a laptop or Raspberry Pi, with a Python base service (a grown-up version of the existing `observer/`) that keeps the roster, polls tags, flags missed check-ins and raises alarms. Build a custom headless base firmware only later, and only if a forward base without a laptop turns out to be a real need.

**Why a fork at all.** Stock MeshCore already has most of the parts, but they sit in two different device roles that can't run together on one tag:

- The **companion** role lets the wearer pair a phone, chat on private channels, and answer a lead's telemetry request with battery and GPS. It never sends position on its own, has no SOS, and a long button press powers it off.
- The **sensor** role can push location to a subscribed lead when the tag moves, and send alerts that wait for an acknowledgement. But it has no phone link, so the wearer can't message anyone.

The PPE fork is mostly the sensor role's push-and-alert behaviour, moved into the companion, plus a few things neither role has: an SOS button, wearer check-in prompts, missed check-in timers, motion and "man-down" detection from the tag's accelerometer, and a safe power-off.

**How it stays on the public mesh.** All PPE traffic travels as ordinary MeshCore **group datagrams** (`PAYLOAD_TYPE_GRP_DATA`) on a **private channel** with a random key. Public repeaters forward these exactly like any other channel packet and can't read them. No new packet types, no changes to repeaters. Routine reports go on a direct path to the base where one is known, and floods are kept inside a **region scope** so they don't spread across the whole mesh.

**Key tradeoffs.**

| Choice | Gain | Cost |
|---|---|---|
| Fork the companion, not the sensor | Wearer keeps phone messaging and the standard MeshCore app | Larger fork surface; must track a fast-moving upstream |
| Group datagrams on a private channel | Works through any stock repeater; no protocol change | Group packets carry no verified sender, so we add our own per-tag check |
| Base as stock radio + Python service | Fast to build; reuses `observer/`; easy to bridge to SARTrack and D4H | Needs a laptop or Pi at the base |
| Periodic and motion-triggered reports | The lead sees movement without asking | Airtime on a shared channel; battery |
| Polling by the lead | Airtime only when someone asks | No picture between polls; slow for many tags |

---

## 1. What MeshCore gives us today

### 1.1 Facts from the upstream source

| Capability | Where it lives upstream | What it means for PPE |
|---|---|---|
| **Private channels.** Each channel is a 16-byte random secret; on air a channel is identified only by one byte of `SHA256(secret)`. AES-128 encrypt-then-MAC with a 2-byte MAC. | `docs/companion_protocol.md` (Set Channel, Channel Types); `src/Utils.cpp` | Team traffic is unreadable to anyone without the key. Builds for both tags allow up to 40 channel slots. |
| **Group sender is unverified.** "Group messages contain no sender signature, so any channel-key holder can choose any sender name." | `docs/payloads.md` (Group text message) | Anyone holding the team key could fake a message from another member. Matters for SOS. |
| **Group datagrams.** `GRP_DATA` carries a 16-bit `data_type` and up to 165 bytes of binary data. The companion can send one by flood or on an explicit path. `0xFF00–0xFFFE` is free for development; a published app should register its own ID. | `docs/payloads.md`; `docs/number_allocations.md`; `examples/companion_radio/MyMesh.cpp` (`CMD_SEND_CHANNEL_DATA`) | The natural carrier for PPE messages. Stock apps that don't know our `data_type` ignore it. |
| **Telemetry on request.** A companion answers a contact's `GET_TELEMETRY` request (`0x03`) itself, without the phone, with battery and (if allowed) GPS, in Cayenne LPP. Location is gated by a per-contact permission flag. | `examples/companion_radio/MyMesh.cpp` (`onContactRequest`); `src/helpers/SensorManager.h` | **Lead polling already works on stock firmware**, one tag at a time, if each tag grants the lead's contact location permission. |
| **Sensor push and alerts.** The sensor role keeps an access list, accepts a `SUBSCRIBE` (`0x08`) with minimum change thresholds (GPS movement included), checks every 60 s by default, and pushes telemetry to subscribers when a threshold is crossed. It can also send text alerts that retry until acknowledged. Subscriptions time out (16-bit seconds, so at most about 18 hours). | `examples/simple_sensor/SensorMesh.cpp` | A working model for "push when the wearer moves" and "alarm until someone acknowledges". Both tags have upstream sensor builds (`t1000e_sensor`, `RAK_WisMesh_Tag_sensor`). |
| **GPS handling.** GPS is off by default; a `gps_interval` setting controls how often the position is refreshed. On the companion, a quadruple press toggles GPS and a double press sends an advert. A long press after start-up powers the tag off. | `src/helpers/sensors/EnvironmentSensorManager.cpp`; `src/helpers/ui/companion-orig/UITask.cpp` | No automatic reports. An accidental long press silently takes a member off the map. |
| **Adverts carry location in clear text.** An advert is signed, not encrypted, and can include latitude and longitude. Repeaters flood adverts up to 8 hops by default. | `docs/payloads.md` (Node advertisement); `docs/cli_commands.md` (`flood.max.advert`) | **Never use adverts for PPE positions.** Anyone on the public mesh, and public maps fed by observers, would see members' locations. |
| **Region scopes.** A flood can carry a 2-byte transport code derived from a region key. Repeaters can allow or deny floods per region and cap unscoped floods (`flood.max.unscoped`). The companion has a default flood scope setting. | `docs/packet_format.md`; `docs/cli_commands.md` (Region Management, `flood.max*`); `examples/companion_radio/MyMesh.cpp` (`CMD_SET_DEFAULT_FLOOD_SCOPE`) | Lets an operation keep its floods inside its own area, with agreement from local repeater owners. |
| **Clients never repeat.** Only repeaters and room servers forward. Repeaters have `loop.detect` because "forked or custom firmware" that alters packets has caused packet storms. | `docs/faq.md` 5.2; `docs/cli_commands.md` (`loop.detect`) | The fork must never forward or rewrite packets. |
| **Accelerometers.** Both tags have one (T1000-E: 3-axis on I2C; WisMesh Tag: ST LIS2DH). Neither upstream MeshCore variant drives it. | Vendor pages; `variants/t1000-e`, `variants/rak_wismesh_tag` | Motion and man-down detection need new driver code. |

### 1.2 What stock firmware cannot do

- Send a position on a schedule or on movement while also acting as a companion.
- Raise an SOS from the tag's button.
- Prompt the wearer to check in, or notice that a check-in was missed.
- Detect a fall or no movement.
- Warn the base before the tag goes offline (power-off, low battery).
- Prove which member sent a group message.

### 1.3 What we can trial right now, with no fork (Phase 0)

1. Put all tags and the lead on a private channel with a random key. Set every tag's advert location policy to **none**.
2. On each tag, allow location telemetry only for the lead's contact (telemetry location mode "allow flags", lead flagged). The lead then polls each tag's position and battery from the companion protocol (`CMD_SEND_TELEMETRY_REQ`, or the binary request) and gets a reply even when the wearer's phone is not connected. *Whether the official MeshCore app exposes this per contact in its UI is not checked here.*
3. Flash one spare tag with the stock **sensor** firmware and have the base subscribe with a GPS movement threshold, to see push-on-move behaviour, battery life and airtime on the real mesh. The sensor only accepts subscriptions once it has a default region set.
4. Use the observer to measure how much of the channel PPE traffic takes.

This gives a baseline to compare the fork against, and it is useful on its own for training nights.

---

## 2. Architecture options

| Option | What changes | Good for | Weak at |
|---|---|---|---|
| **A. App or bridge only** | No firmware change. A base service polls tags with telemetry requests and watches the channel. | Cheapest; works today. | No SOS button, no movement push, no missed check-in on the tag; polling many tags is slow and uses airtime per tag. |
| **B. Tag fork (companion + PPE module)** | Tags run a fork of the companion firmware. Repeaters and base stay stock. | Everything a wearer needs; still pairs with the standard app. | Fork to maintain; firmware to flash and manage on every tag. |
| **C. Custom base role** | A headless "base" firmware that keeps the roster and alarms on the radio itself, with an optional display or buzzer. | A solar forward-base box with no laptop. | More code on a small device; harder to bridge to SARTrack and D4H than a Python service. |

**Recommended: B for the tags, with the base built as A's Python service.** Option C stays on the list for later. The base service is also where the integration layer in the project plan lives (SARTrack, D4H, APRS), so building it in Python first does double duty.

```
 Tags (fork)                 Public mesh (stock)              Base
┌─────────────┐  GRP_DATA   ┌──────────────────┐            ┌────────────────────────┐
│ PPE module  │──private───▶│ repeaters, room  │──────────▶│ stock companion radio  │
│ companion   │◀─channel────│ servers, other   │◀──────────│ (USB/BLE)              │
│ BLE ↔ phone │             │ users' traffic   │            │   ↕ meshcore python lib │
└─────────────┘             └──────────────────┘            │ base service: roster,  │
                                                             │ polls, timers, alarms, │
                                                             │ map, SARTrack/D4H out  │
                                                             └────────────────────────┘
```

---

## 3. The PPE messages on air

### 3.1 Carrier

- **Channel:** one private channel per operation (for example `ppe-otago-2027-03`), random 16-byte key, never a hashtag channel (hashtag keys are derived from the name and are public by design).
- **Packet type:** `GRP_DATA` with a single `data_type`. During development use a value in `0xFF00–0xFFFE`. Before the firmware is published, register a value through a pull request to upstream `docs/number_allocations.md`, as the upstream docs ask.
- **Inside the datagram:** our own small header, then the message. One byte of message type means we never need another `data_type`.

### 3.2 Message types (proposal)

| Type | Name | Sent by | Route | Purpose |
|---|---|---|---|---|
| `0x01` | `POS` | tag | direct to base if path known, else scoped flood | Routine position and status |
| `0x02` | `CHECKIN` | tag | as `POS` | Wearer pressed "I'm OK" |
| `0x03` | `POLL` | base | scoped flood | Ask all tags, or a list of tags, to report now |
| `0x04` | `SOS` | tag | scoped flood, repeated until acknowledged | Wearer raised the alarm |
| `0x05` | `MANDOWN` | tag | as `SOS` | No movement or a fall, not cancelled by the wearer |
| `0x06` | `ACK` | base | flood back to the tag | Acknowledges `SOS`, `MANDOWN` or `GOING_OFFLINE` |
| `0x07` | `CANCEL` | tag | as `SOS` | Wearer cancels a false alarm |
| `0x08` | `GOING_OFFLINE` | tag | as `POS` | Power-off chosen, or battery critical |
| `0x09` | `CONFIG` | base | direct | Change report interval or mode for one tag (authenticated) |
| `0x0A` | `TRACK` | tag | direct, on request | Backfill stored positions after a coverage gap |

### 3.3 Example layout: `POS`

| Field | Bytes | Notes |
|---|---|---|
| message type | 1 | `0x01` |
| sequence | 1 | Wraps; lets the base see gaps and drop duplicates |
| tag id | 2 | Short id given at provisioning |
| timestamp | 4 | Unix time from GNSS |
| latitude | 4 | degrees × 1,000,000, as in MeshCore adverts |
| longitude | 4 | degrees × 1,000,000 |
| altitude | 2 | metres, signed |
| fix age | 1 | seconds since the fix, capped at 255; tells the base if the position is stale |
| accuracy | 1 | coarse HDOP or metres bucket |
| battery | 1 | percent |
| state flags | 1 | moving, GPS on, check-in overdue, SOS active, low battery |
| sender check | 4 | truncated HMAC-SHA256 with a per-tag key (see 3.4) |
| **total** | **26** | |

With MeshCore's own wrapping (2-byte `data_type`, 1-byte length, AES padding to 32 bytes, channel hash, MAC, header, transport code, path length) this is a **41-byte packet** when it leaves the tag, growing by 2 bytes per hop with 2-byte path hashes. At the New Zealand narrow settings that appear as the example in the upstream radio presets doc (917.375 MHz, SF7, BW 62.5 kHz, CR 4/5) and the 32-symbol preamble MeshCore uses at SF7, that is about **0.22 s on air per transmission** (calculated).

### 3.4 Knowing who really sent it

Because group packets carry no verified sender (section 1.1), every PPE message from a tag ends with a 4-byte truncated HMAC over the message, keyed with a secret shared only between that tag and the base. The base rejects messages whose check fails, and the sequence number stops simple replays. Other members' tags can't check it, which is fine: they display alarms, the base decides. Messages from the base (`ACK`, `CONFIG`, `POLL`) carry the same kind of check with a base key that every tag holds, so a channel member can't silence an SOS with a fake `ACK` or change a tag's settings.

*Alternative considered:* send base-bound traffic as MeshCore contact-to-contact requests, which already use a per-pair key and verify the sender. That is cleaner cryptographically but doubles the code paths and doesn't give the "everyone on the team hears an SOS" behaviour. A hybrid is possible: contact requests for `CONFIG` and `TRACK`, group datagrams for the rest.

### 3.5 Humans without the app still see an SOS

An `SOS` or `MANDOWN` is sent twice: once as the `GRP_DATA` message above, and once as a plain channel **text** message on the same private channel, such as `SOS Sam -45.8788,170.5028 batt 78% (tag 0x0012)`. Any team member running the standard MeshCore app sees it as an ordinary channel message. The text copy is for people, the datagram is for the base.

---

## 4. Capturing location and movement

GNSS is by far the largest power draw on a tag, so the module runs it in a few modes rather than leaving it on.

| Mode | Entered when | GNSS | Reports |
|---|---|---|---|
| **Off duty** | Not checked in to an operation | Off | None. Tracking is off (see section 7). |
| **Parked** | Checked in, accelerometer says still | Fix every 10–15 min | Heartbeat `POS` every 10–15 min |
| **Moving** | Accelerometer says moving | Fix every 1–2 min | `POS` when moved more than 100–200 m or every 5 min, whichever comes first |
| **Alert** | SOS, man-down, or base asks | Continuous | `POS` every 30–60 s for 10 min, then back to Moving |

Starting values only; the field trials should set the real ones. FieldMesh, a community fork, uses similar numbers (fix every 2 min, report on 100 m of movement, 10-minute heartbeat), which suggests they are workable.

Other behaviour:

- **Stale fixes are labelled, not hidden.** If there is no fresh fix, the tag still reports, with the last position and its age.
- **Breadcrumbs.** The tag stores recent fixes in flash (a few hundred fit easily on the nRF52840's file system). After a coverage gap the base can ask for `TRACK` to fill in where the person went.
- **Indoor or under canopy.** The T1000-E's LR1110 radio can also scan Wi-Fi access points, which could give a rough indoor position. Out of scope for the first version.
- **Battery.** Every `POS` carries battery percent. Below a threshold the tag sends `GOING_OFFLINE` with its last fix before the battery gives out.

---

## 5. Polling and check-ins

### 5.1 Lead polls the team

- The base sends one `POLL` (scoped flood) naming all tags or a list.
- Each tag answers with a `POS` after a random delay spread over a reply window, so six to twenty tags don't all transmit at once. A window of about one second per expected reply is a reasonable start.
- When the `POLL` arrives, its path field lists the repeaters it came through. The tag can reverse that list to send its reply **direct** to the base instead of flooding. *This is a design inference: the firmware hands the received packet to the channel-data handler, so the path should be available, but it has not been tried.* If the direct reply isn't heard, the tag floods on retry, the same way MeshCore direct messages fall back.
- Single-tag polls use the same message with one id.

### 5.2 Missed check-ins

Two timers, one on each side, so a failure on either side is caught:

- **Tag side.** Every N minutes (set per operation, for example 30) the tag buzzes. One press sends `CHECKIN`. No press within 2 minutes sets the "overdue" flag in every later `POS` and buzzes again.
- **Base side.** The base keeps a "last heard" time for every tag. Not heard for two report intervals: amber. Overdue flag set, or not heard for three intervals: red, with an audible alarm at the base. The base service's job is to make "we haven't heard from Sam for 25 minutes" impossible to miss.

Not hearing from a tag often just means it is out of coverage, so the SOPs need to say what a lead does with an amber or red: try a poll, try the Tait radio, then follow the overdue-person procedure.

### 5.3 SOS and man-down

- **SOS.** Press and hold the button for 3 s. The tag buzzes a distinctive pattern to confirm, switches to Alert mode, and sends `SOS` (datagram and text) by flood, repeating with back-off until it hears an authenticated `ACK`. The `ACK` plays a different pattern so the wearer knows someone has it. Five quick presses send `CANCEL`.
- **Man-down.** If the accelerometer sees no movement for a set time while checked in (for example 10 minutes), or an impact followed by stillness, the tag buzzes a 30-second pre-alarm. Any press cancels it. Otherwise it sends `MANDOWN`, handled like `SOS`. Thresholds need tuning against real wear: a tag in a pack lid behaves differently from one on a shoulder strap.
- **Safe power-off.** Upstream, a long press after start-up powers the tag off. In the fork, power-off needs a deliberate action (for example hold for 8 s through a buzzer countdown) and sends `GOING_OFFLINE` first, so the base sees "Sam switched off" rather than "Sam vanished".

Button gestures need to stay simple enough to use with gloves and under stress. The upstream companion already uses double press (advert) and quadruple press (GPS toggle); the fork should re-map these rather than add more.

---

## 6. Being a good citizen on the public mesh

### 6.1 Rules the fork follows

1. **Never repeat, never rewrite.** Tags are clients. The fork does not forward packets or change anything about MeshCore packets it handles.
2. **No new packet types.** Everything is a standard `GRP_DATA` or channel text on a private channel, so every stock repeater handles it and nobody needs to upgrade.
3. **No location in adverts.** Advert location policy is forced to none on PPE tags.
4. **Direct before flood** for routine traffic, once a path to the base is known.
5. **Scope floods to the operation's region** and agree that region with the owners of the repeaters it uses. Bring portable repeaters for the operation where possible, which the project plan already includes.
6. **Rate limits in the firmware**, not just in settings: a minimum gap between reports, and a cap on SOS repeats.

### 6.2 Airtime budget

Every flooded report is sent once by the tag and once by each repeater that hears and forwards it. The table uses the 0.22 s `POS` packet from 3.3. These are upper bounds that assume every transmission lands in one shared radio area; spread-out meshes do better.

| Scenario | Channel time used (calculated) |
|---|---|
| 6 tags parked, report every 10 min, 4 repeaters forward | about 1% |
| 6 tags moving, report every 2 min, 4 repeaters forward | about 6% |
| 6 tags, report every 1 min, 4 repeaters forward | about 12% |
| 20 tags, report every 2 min, 6 repeaters forward | about 28% |
| 20 tags, report every 1 min, 6 repeaters forward | about 56% (unworkable) |
| 6 tags moving, every 2 min, sent direct over 2 hops | about 3%, and only along that path |

The lesson: six tags on a mixed schedule sit comfortably on a shared mesh. A large operation with frequent flooded reports would crowd out everyone else's traffic, and its own SOS messages. Motion-based reporting, direct paths and region scopes are what keep a big deployment workable.

### 6.3 New Zealand radio rules

- The PPE system runs under the **Short Range Devices General User Radio Licence** (Radiocommunications Regulations (General User Radio Licence for Short Range Devices) Notice 2022). For 915–928 MHz the notice allows up to **0 dBW (1 W) EIRP**; 920–928 MHz allows up to 6 dBW (4 W) EIRP with frequency hopping or digital modulation. Special Condition 23 limits unwanted emissions just outside the band. The notice sets **no duty-cycle limit** for these rows (duty-cycle limits in the notice apply to other bands).
- The New Zealand narrow channel (917.375 MHz) sits in the 1 W row. A tag at 22 dBm with a small antenna is well under that; a base or repeater with a high-gain antenna needs its EIRP checked.
- MeshCore repeaters default to a 50% duty-cycle limit (`set dutycycle`), which is a courtesy setting here, not a legal one.
- **Don't lean on amateur privileges for this traffic.** The PPE channel is encrypted, and amateur operation generally may not use codes or ciphers to hide the meaning of messages. Keep PPE on the GURL settings. *This is general guidance, not a ruling; confirm with NZART or RSM if amateur use is ever considered.*

---

## 7. Privacy, consent and safety

Tracking people is the point of this project, so it needs to be done in a way members agree to and can trust.

**Consent and purpose**

- Members opt in, in writing, and are told what is collected (position, battery, check-ins, alarms), who sees it, how long it is kept and why. The NZ Privacy Act 2020 principles on purpose, collection, storage, retention, access and correction apply.
- **Tracking only while on duty.** The tag is "off duty" (no reports) until the member checks in to an operation, and goes off duty at check-out. The tag shows its state (LED pattern, buzz on change) so the wearer always knows.
- Use is limited to safety and coordination for the operation, not performance monitoring.

**Who can see what**

| Who | Sees |
|---|---|
| Anyone on the public mesh, and public maps fed by observers | That a packet was sent on some channel, its one-byte channel hash, its size, and which repeaters carried it. That can hint at a rough area. Not the content. |
| Anyone holding the team channel key | Every PPE message, including positions. Hence: one key per operation, rotated afterwards, and re-keyed at once if a tag is lost. Keys on a lost tag should be treated as exposed. |
| The base service | Everything, stored on the base machine. Keep it encrypted at rest, delete raw tracks after a set period (for example 90 days unless kept for an incident review), and log who exported what. |

**Safety limits**

- This is an extra layer of awareness, not certified safety equipment. It does not replace a personal locator beacon, the Tait radio or the team's overdue procedures.
- Silence is ambiguous: out of coverage, flat battery and injured all look the same from the base. The SOPs must cover this.
- False alarms will happen (man-down especially). Tune thresholds in training before relying on them in an operation, and make cancel easy.
- The firmware should be tested for failure: what happens on a reboot mid-SOS, on a full flash, on GNSS loss, on a corrupted setting.

---

## 8. Hardware candidates

| Device | Radio | GNSS | Accelerometer | Battery | Other | Upstream MeshCore builds |
|---|---|---|---|---|---|---|
| **Seeed SenseCAP T1000-E** (in `equipment.md`) | Semtech LR1110 on nRF52840 | MediaTek AG3335 | 3-axis, I2C (unused upstream) | 700 mAh | Buzzer, one button, LED, light and temperature sensors, IP65, 85 × 55 × 6.5 mm, 32 g | companion (USB, BLE), sensor, repeater, room server |
| **RAK WisMesh Tag** (in the project plan) | Semtech SX1262 on nRF52840 | AT6558R | ST LIS2DH | 1000 mAh | User button; buzzer pin defined in the MeshCore build | companion (USB, BLE), sensor, repeater, room server |
| **SenseCAP Solar Node P1 Pro** (repeater kit in `equipment.md`) | — | — | — | Solar | Stays on stock repeater firmware | repeater |
| **Base radio** | Any companion radio over USB, for example a spare tag or a RAK4631 WisBlock | Not needed | — | Mains or power bank | Plugged into a laptop or Raspberry Pi running the base service | companion |

Both tags use the same Nordic nRF52840 chip, which helps: one PPE module, two board files. The T1000-E's card shape suits a lanyard or chest pocket; the WisMesh Tag's larger battery suits longer operations. Neither upstream variant drives the accelerometer, so the first fork milestone that needs it should start with one board.

---

## 9. Phased build plan

| Phase | Work | Done when |
|---|---|---|
| **0. Stock baseline** (now) | Private channel; lead polls tags by telemetry request; one tag on stock sensor firmware with a movement subscription; observer measures airtime. | Baseline numbers for battery, coverage and airtime on the local mesh. |
| **1. Base service** | Extend `observer/` into a base service using the `meshcore` Python library: roster, `POLL`, last-heard timers, amber and red states, audible alarm, map, CSV and GPX export. First bridge out (SARTrack or an APRS-style feed) as a stretch. | A lead can run a training night from a laptop. |
| **2. Tag fork v0** | Fork the companion firmware at a release tag. PPE module with `POS` on a timer, `POLL` replies, `CHECKIN`, `SOS` with `ACK`, safe power-off, adverts without location. Development `data_type`. Build for T1000-E first. | Six tags report to the base on a training night; SOS round-trips. |
| **3. Motion and resilience** | Accelerometer driver; Parked, Moving and Alert modes; man-down; breadcrumbs and `TRACK`; direct-path replies; per-tag HMAC; WisMesh Tag build. | Battery life over a full operational day; man-down false alarm rate measured. |
| **4. Field trials and release** | Operational trials and case studies; SOPs; register a `data_type` upstream; offer generic pieces (accelerometer drivers, button and alarm hooks) back to upstream; publish builds and docs under open licences. | Findings written into the project report. |
| **Later, if needed** | Headless base firmware for a solar forward-base box (option C). | — |

**Keeping the fork thin.** Upstream moves quickly (v1.19.0 at the time of writing). Put the PPE code in its own folder with as few hooks into upstream files as possible, pin to upstream release tags, rebase on each release, and have CI build the T1000-E and WisMesh Tag images on every change. MeshCore is MIT licensed, so a fork can be shared freely; keep the MIT notice.

**Prior art worth reading before writing code.** FieldMesh (MIT, based on MeshCore v1.18.0) adds GPS sharing and an SOS channel with a buzzer to trackers including the T1000-E; it shares position through adverts, which this design avoids for privacy. TapTap firmware is a headless T1000-E and WisMesh Tag build with canned messages and buzzer alerts. Meshcore SAR is a team-coordination app with live location. All are listed in the community `awesome-meshcore` index.

---

## 10. Open questions

1. **Who is the base in practice?** One lead with a laptop, the incident management team at a forward base, or both? This decides whether option C is ever needed.
2. **Region scope.** Will the owners of the Otago and Southland repeaters agree to a region for AREC operations, and to `flood.max.unscoped` settings that suit it?
3. **Report intervals** that balance battery, airtime and how stale a position the lead can accept. Phase 0 should answer this.
4. **Phone or no phone?** If most members won't carry a paired phone, a sensor-role fork (simpler, no BLE) might be enough, and the companion fork could be kept for leads.
5. **Key management.** Who generates, loads and rotates channel and per-tag keys, and how a lost tag is handled on the night.
6. **Data retention and access** for tracks, agreed with AREC national before any operational use.
7. **Integration target.** Is SARTrack's input format (APRS-style feeds) the first bridge, or D4H's API?
8. **Registering a `data_type`** with upstream: under AREC's name or the project's?
9. **Man-down thresholds** for how members actually carry tags.
10. **Does the official MeshCore app's telemetry request** work well enough for Phase 0 polling, or does the base service need to do it from day one?

---

## Sources

Upstream MeshCore (read 5 December 2026, commit `a292187`, companion `v1.19.0`): <https://github.com/meshcore-dev/MeshCore>

- `docs/packet_format.md`, `docs/payloads.md`, `docs/number_allocations.md`, `docs/companion_protocol.md`, `docs/cli_commands.md`, `docs/faq.md`, `docs/radio_presets.md`
- `examples/companion_radio/MyMesh.cpp`, `examples/simple_sensor/SensorMesh.cpp`, `src/helpers/sensors/EnvironmentSensorManager.cpp`, `src/helpers/ui/companion-orig/UITask.cpp`, `src/helpers/radiolib/RadioLibWrappers.h`, `variants/t1000-e/`, `variants/rak_wismesh_tag/`

Hardware:

- Seeed T1000-E introduction: <https://wiki.seeedstudio.com/t1000_e_intro/>
- RAK WisMesh Tag overview: <https://docs.rakwireless.com/product-categories/meshtastic/wismesh-tag/overview>

Regulation:

- RSM, Short range devices GURL: <https://www.rsm.govt.nz/licensing/frequencies-for-anyone/short-range-devices-gurl>
- Radiocommunications Regulations (General User Radio Licence for Short Range Devices) Notice 2022: <https://gazette.govt.nz/notice/id/2022-go3100>

Community projects:

- awesome-meshcore index: <https://github.com/samuk/awesome-meshcore>
- FieldMesh: <https://github.com/TogeriX-hub/FieldMesh>
- TapTap firmware: <https://github.com/mtoolstec/TapTapFW>
- Meshcore SAR: <https://github.com/dz0ny/meshcore-sar>

---

*This document is released under CC0 1.0 Universal. You may copy, modify, and distribute this work without permission.*
