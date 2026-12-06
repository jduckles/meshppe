# Custom MeshCore Firmware for Mesh Tags as PPE

**Part of:** AREC MeshCore Personnel Safety Project (meshppe)
**License:** CC0 1.0 Universal — No rights reserved.
**Status:** Design report, December 2026. Revised 6 December 2026 to add the simplest way to build the fork (section 3) and the case for funding its support and maintenance (section 11). A small proof-of-concept is in [`firmware/ppe-overlay/`](firmware/ppe-overlay/); it has been syntax-checked on a PC, not built for or run on a tag.

---

## How to read this report

This report asks what a custom MeshCore firmware would need to do so that a mesh tag can work as personal protective equipment (PPE): report where its wearer is, answer when a lead asks, raise an alarm, and do all of that over the public MeshCore mesh without being seen by, or being a burden to, everyone else on it. It then asks what the simplest way to build that is, and what it takes to keep it working as upstream MeshCore moves on.

It is grounded in the upstream MeshCore source, docs and git history as they stood on 3 December 2026 (companion firmware `v1.19.0`, repository commit `a292187`). Each statement is one of three kinds, and the text says which when it matters:

- **Read:** from the upstream code, docs or history. The section points to the file.
- **Calculated or tried:** airtime arithmetic, a replay of a patch across upstream releases, a syntax check of the proof-of-concept. Not measured on hardware.
- **Estimate or design inference:** effort figures and behaviour not yet checked against running hardware.

---

## Summary

**Recommendation.** Build the tag firmware as a **following fork**: a copy of upstream MeshCore that tracks each upstream release and adds the PPE features **in new files only, editing no upstream file**. Leave the repeaters on stock firmware. Run the lead's "base" as a stock companion radio plugged into a laptop or Raspberry Pi, with a Python base service (a grown-up version of the existing `observer/`) that keeps the roster, polls tags, flags missed check-ins and raises alarms.

**The simplest build (section 3).** Upstream `v1.19.0` already has the hooks this needs. A tag's built-in "UI" is a plug-in that the firmware calls every loop and tells about every channel datagram, and the build chooses which UI to compile from a folder name in a config file. The PPE fork is a new UI folder that **inherits the stock tag UI unchanged** and adds position reports, poll replies and alarms, plus one new build config file. The proof-of-concept is 117 lines of code and config in 4 new files and changes nothing upstream. One small upstream change, 8 lines in one header, lets the PPE UI re-map the tag's button for SOS, check-in and safe power-off; that is worth offering upstream rather than carrying.

**Why that matters for maintenance (section 11).** Upstream released companion firmware 10 times in 2026, with 2.5 to 10 weeks between minor releases. A fork that edits upstream files has to re-apply its edits every time, and hits conflicts when upstream refactors them. A fork that only adds files cannot conflict; the only thing that can break is a compile error when an upstream function it calls changes, which the build shows at once. The handful of upstream interfaces it relies on changed little over the year. That turns maintenance into a routine: bump to the new release tag, build, run the tests, bench-test two tags, field-test, ship. The report estimates **about 15 to 25 person-days a year** to keep it current once built (an estimate, not measured), and argues for funding it as an ongoing role, not a one-off build, because a safety device on an unmaintained fork slowly drifts out of step with the mesh it depends on.

**Why a fork at all.** Stock MeshCore already has most of the parts, but they sit in two different device roles that can't run together on one tag:

- The **companion** role lets the wearer pair a phone, chat on private channels, and answer a lead's telemetry request with battery and GPS. It never sends position on its own, has no SOS, and a long button press powers it off.
- The **sensor** role can push location to a subscribed lead when the tag moves, and send alerts that wait for an acknowledgement. But it has no phone link, so the wearer can't message anyone.

The PPE fork is mostly the sensor role's push-and-alert behaviour, moved into the companion, plus a few things neither role has: an SOS button, wearer check-in prompts, missed check-in timers, motion and "man-down" detection from the tag's accelerometer, and a safe power-off.

**How it stays on the public mesh.** All PPE traffic travels as ordinary MeshCore **group datagrams** (`PAYLOAD_TYPE_GRP_DATA`) on a **private channel** with a random key. Public repeaters forward these exactly like any other channel packet and can't read them. No new packet types, no changes to repeaters. Routine reports go on a direct path to the base where one is known, and floods are kept inside a **region scope** so they don't spread across the whole mesh.

**Key tradeoffs.**

| Choice | Gain | Cost |
|---|---|---|
| Fork the companion, not the sensor | Wearer keeps phone messaging and the standard MeshCore app | Must track a fast-moving upstream |
| Add files only, edit no upstream file | No merge conflicts; each upstream release is a tag bump and a build | Limited to what upstream's plug-in points expose; one small upstream change needed for the button |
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
| **B. Tag fork (companion + PPE features)** | Tags run a following fork of the companion firmware. Repeaters and base stay stock. | Everything a wearer needs; still pairs with the standard app. | Fork to maintain; firmware to flash and manage on every tag. |
| **C. Custom base role** | A headless "base" firmware that keeps the roster and alarms on the radio itself, with an optional display or buzzer. | A solar forward-base box with no laptop. | More code on a small device; harder to bridge to SARTrack and D4H than a Python service. |

**Recommended: B for the tags, built as in section 3, with the base built as A's Python service.** Option C stays on the list for later. The base service is also where the integration layer in the project plan lives (SARTrack, D4H, APRS), so building it in Python first does double duty.

```
 Tags (fork)                 Public mesh (stock)              Base
┌─────────────┐  GRP_DATA   ┌──────────────────┐            ┌────────────────────────┐
│ PPE UI      │──private───▶│ repeaters, room  │──────────▶│ stock companion radio  │
│ (new files) │◀─channel────│ servers, other   │◀──────────│ (USB/BLE)              │
│ stock       │             │ users' traffic   │            │   ↕ meshcore python lib │
│ companion   │             └──────────────────┘            │ base service: roster,  │
│ BLE ↔ phone │                                              │ polls, timers, alarms, │
└─────────────┘                                              │ map, SARTrack/D4H out  │
                                                             └────────────────────────┘
```

---

## 3. The simplest build: a following fork that adds files and edits none

### 3.1 The plug-in points upstream already has (read)

Three things in upstream `v1.19.0` make it possible to add PPE features without touching upstream code:

1. **The tag's "UI" is a plug-in that hears the mesh.** The companion firmware's `main.cpp` does only three things with the UI: it calls `ui_task.begin(...)`, registers it with `the_mesh.setListener(&ui_task)`, and calls `ui_task.loop()` on every pass of the main loop. The UI is an `AbstractUITask`, which is a `MeshEventListener`, and that interface includes `onChannelDataRecv(...)`: the companion's `MyMesh::onChannelDataRecv` passes every channel datagram to the listener after queuing it for the phone. (`examples/companion_radio/main.cpp`; `examples/companion_radio/MyMesh.cpp`; `src/helpers/MeshEventListener.h`; `src/helpers/ui/AbstractUITask.h`.)
2. **The UI gets everything it needs to send.** `begin()` hands the UI the mesh (`BaseChatMesh*`, whose public `sendGroupData`, `sendGroupMessage` and `getChannel` functions send datagrams and channel texts on a stored channel), the sensor manager (with the current `node_lat` and `node_lon`), and the node settings (so it can force advert location off). (`src/helpers/BaseChatMesh.h`; `src/helpers/SensorManager.h`; `src/helpers/CompanionNodePrefs.h`.)
3. **The build picks the UI by folder, and picks up new build files by pattern.** Each tag's companion build includes the UI with an include path (`-I src/helpers/ui/companion-orig` for the T1000-E and WisMesh Tag) and a source filter. The root `platformio.ini` reads `extra_configs = variants/*/platformio.ini`, so a new file in a new `variants/` folder adds build targets without editing any existing file. (`platformio.ini`; `variants/t1000-e/platformio.ini`; `variants/rak_wismesh_tag/platformio.ini`.)

The UI moved into `src/helpers/ui/` and `onChannelDataRecv` was added to the listener in November 2026, released in `v1.19.0` on 3 December (read from the git history). Before that, this approach would have needed edits to upstream files. **It is practical from `v1.19.0` onwards.**

### 3.2 What the fork adds

| New file | What it does |
|---|---|
| `variants/ppe_tag/platformio.ini` | Two build targets, `t1000e_ppe_tag` and `RAK_WisMesh_Tag_ppe_tag`. Each extends upstream's BLE companion build for that tag, puts the PPE UI folder on the include path, and compiles it in place of the stock UI's `.cpp`. |
| `src/helpers/ui/ppe-tag/UITask.h` and `.cpp` | A `UITask` that **inherits the stock tag UI** and adds the PPE behaviour on top: it runs the stock `loop()` and then its own timers, and hears PPE datagrams through `onChannelDataRecv`. |
| `src/helpers/ui/ppe-tag/CompanionUITask.cpp` | Compiles upstream's stock UI source, unchanged, under another class name so the PPE UI can inherit from it. |
| Later: `src/helpers/ppe/…` | The PPE protocol, timers, motion detection and breadcrumb store, kept apart from the UI glue so they can be unit-tested on a PC. |

Inheriting the stock UI, rather than copying it, matters: every upstream fix to the tag's button, buzzer, GPS toggle, battery handling and shutdown flows into the PPE build automatically. A copy would be 943 lines of upstream code (`companion-orig`) to compare by hand at every release.

The proof-of-concept in [`firmware/ppe-overlay/`](firmware/ppe-overlay/) does the first slice of this: a position datagram on a timer and on request, advert location forced off, and an SOS (datagram plus a plain channel text). It is 117 lines and is a sketch, not the message format of section 4.

### 3.3 The one upstream change worth asking for

The stock UI's button handlers (`handleButtonLongPress` and the rest) are private and not virtual, so an inheriting UI can't re-map them. SOS, check-in and safe power-off all need the button. Making them `protected virtual` is an 8-line change to one header ([`firmware/ppe-overlay/upstream-pr/companion-orig-virtual-buttons.diff`](firmware/ppe-overlay/upstream-pr/companion-orig-virtual-buttons.diff)). It is generic (any headless or custom tag UI could use it), changes no behaviour, and is the kind of small change upstream's `CONTRIBUTING.md` says gets merged most often ("Changes of about 10 lines or fewer were merged 64% of the time").

Until it is merged, the fork has two choices: carry the 8 lines as its only edit to an upstream file (a tiny, predictable rebase), or ship without button features. The proof-of-concept passes its syntax check either way, switched by `PPE_UPSTREAM_BUTTON_HOOKS`.

### 3.4 What was checked, and what wasn't

- **Tried:** with the new files copied onto `companion-v1.19.0`, `git status` shows no modified upstream files. The PPE UI and the renamed stock UI pass a C++ syntax check on a PC (`g++ -fsyntax-only`) using upstream's own test mocks plus small stand-ins for Arduino, the buzzer library and the tag's `target.h`. With the button hooks switched on, the check passes with the upstream diff applied and fails cleanly without it, as it should. A first attempt at the class-renaming trick failed this check, which is what the check is for.
- **Not done:** a full firmware build for either tag. The PlatformIO package registry could not be reached from the environment this report was written in, so the nRF52 toolchain could not be installed. Building both targets is the first job in Phase 2 (section 10). Nothing has been flashed or run.

### 3.5 Alternatives considered

| Approach | Upstream files edited | Per-release work | Why not first choice |
|---|---|---|---|
| **New files only, inherit the stock UI** (recommended) | 0, or 1 header (8 lines) until upstream takes it | Bump tag, build, test | Can only do what the plug-in points allow; fine for everything in sections 4–6 |
| Small hooks in upstream files | 3 files, about 25 lines (`main.cpp`, `MyMesh.cpp`, the stock UI) | Re-apply, sometimes resolve a conflict | Replayed across four upstream releases (`v1.15` to `v1.19`): one conflict, at `v1.17`, when upstream refactored `main.cpp`. Clean re-application still needs a build and test. (Tried.) Obsolete since `v1.19` gave the plug-in points. |
| Copy the stock UI and edit the copy | 0 | Compare 943 lines against upstream's changes by hand | Upstream fixes to buttons, buzzer and shutdown stop flowing in; easy to fall behind silently |
| Deep fork of the companion (`MyMesh`, node settings) | Many | Real merge work every release | Touches upstream's busiest files: `CompanionNodePrefs.h` changed about 56 times and `BaseChatMesh.h` about 30 times in the last 12 months (read from git history) |
| Fork the sensor role instead | Several | As deep fork | Loses phone messaging (section 1.1); possible fallback if members won't carry phones (section 12, question 4) |

---

## 4. The PPE messages on air

### 4.1 Carrier

- **Channel:** one private channel per operation (for example `ppe-otago-2027-03`), random 16-byte key, never a hashtag channel (hashtag keys are derived from the name and are public by design).
- **Packet type:** `GRP_DATA` with a single `data_type`. During development use a value in `0xFF00–0xFFFE`. Before the firmware is published, register a value through a pull request to upstream `docs/number_allocations.md`, as the upstream docs ask.
- **Inside the datagram:** our own small header, then the message. One byte of message type means we never need another `data_type`.

### 4.2 Message types (proposal)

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

### 4.3 Example layout: `POS`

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
| sender check | 4 | truncated HMAC-SHA256 with a per-tag key (see 4.4) |
| **total** | **26** | |

With MeshCore's own wrapping (2-byte `data_type`, 1-byte length, AES padding to 32 bytes, channel hash, MAC, header, transport code, path length) this is a **41-byte packet** when it leaves the tag, growing by 2 bytes per hop with 2-byte path hashes. At the New Zealand narrow settings that appear as the example in the upstream radio presets doc (917.375 MHz, SF7, BW 62.5 kHz, CR 4/5) and the 32-symbol preamble MeshCore uses at SF7, that is about **0.22 s on air per transmission** (calculated).

### 4.4 Knowing who really sent it

Because group packets carry no verified sender (section 1.1), every PPE message from a tag ends with a 4-byte truncated HMAC over the message, keyed with a secret shared only between that tag and the base. The base rejects messages whose check fails, and the sequence number stops simple replays. Other members' tags can't check it, which is fine: they display alarms, the base decides. Messages from the base (`ACK`, `CONFIG`, `POLL`) carry the same kind of check with a base key that every tag holds, so a channel member can't silence an SOS with a fake `ACK` or change a tag's settings.

*Alternative considered:* send base-bound traffic as MeshCore contact-to-contact requests, which already use a per-pair key and verify the sender. That is cleaner cryptographically but doubles the code paths and doesn't give the "everyone on the team hears an SOS" behaviour. A hybrid is possible: contact requests for `CONFIG` and `TRACK`, group datagrams for the rest.

### 4.5 Humans without the app still see an SOS

An `SOS` or `MANDOWN` is sent twice: once as the `GRP_DATA` message above, and once as a plain channel **text** message on the same private channel, such as `SOS Sam -45.8788,170.5028 batt 78% (tag 0x0012)`. Any team member running the standard MeshCore app sees it as an ordinary channel message. The text copy is for people, the datagram is for the base.

---

## 5. Capturing location and movement

GNSS is by far the largest power draw on a tag, so the module runs it in a few modes rather than leaving it on.

| Mode | Entered when | GNSS | Reports |
|---|---|---|---|
| **Off duty** | Not checked in to an operation | Off | None. Tracking is off (see section 8). |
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

## 6. Polling and check-ins

### 6.1 Lead polls the team

- The base sends one `POLL` (scoped flood) naming all tags or a list.
- Each tag answers with a `POS` after a random delay spread over a reply window, so six to twenty tags don't all transmit at once. A window of about one second per expected reply is a reasonable start.
- When the `POLL` arrives, its path field lists the repeaters it came through. The tag can reverse that list to send its reply **direct** to the base instead of flooding. *This is a design inference: the firmware hands the received packet to the channel-data handler, so the path should be available, but it has not been tried.* If the direct reply isn't heard, the tag floods on retry, the same way MeshCore direct messages fall back.
- Single-tag polls use the same message with one id.

### 6.2 Missed check-ins

Two timers, one on each side, so a failure on either side is caught:

- **Tag side.** Every N minutes (set per operation, for example 30) the tag buzzes. One press sends `CHECKIN`. No press within 2 minutes sets the "overdue" flag in every later `POS` and buzzes again.
- **Base side.** The base keeps a "last heard" time for every tag. Not heard for two report intervals: amber. Overdue flag set, or not heard for three intervals: red, with an audible alarm at the base. The base service's job is to make "we haven't heard from Sam for 25 minutes" impossible to miss.

Not hearing from a tag often just means it is out of coverage, so the SOPs need to say what a lead does with an amber or red: try a poll, try the Tait radio, then follow the overdue-person procedure.

### 6.3 SOS and man-down

- **SOS.** Press and hold the button for 3 s. The tag buzzes a distinctive pattern to confirm, switches to Alert mode, and sends `SOS` (datagram and text) by flood, repeating with back-off until it hears an authenticated `ACK`. The `ACK` plays a different pattern so the wearer knows someone has it. Five quick presses send `CANCEL`.
- **Man-down.** If the accelerometer sees no movement for a set time while checked in (for example 10 minutes), or an impact followed by stillness, the tag buzzes a 30-second pre-alarm. Any press cancels it. Otherwise it sends `MANDOWN`, handled like `SOS`. Thresholds need tuning against real wear: a tag in a pack lid behaves differently from one on a shoulder strap.
- **Safe power-off.** Upstream, a long press after start-up powers the tag off. In the fork, power-off needs a deliberate action (for example hold for 8 s through a buzzer countdown) and sends `GOING_OFFLINE` first, so the base sees "Sam switched off" rather than "Sam vanished".

Button gestures need to stay simple enough to use with gloves and under stress. The upstream companion already uses double press (advert) and quadruple press (GPS toggle); the fork should re-map these rather than add more. Re-mapping needs the small upstream change in section 3.3.

---

## 7. Being a good citizen on the public mesh

### 7.1 Rules the fork follows

1. **Never repeat, never rewrite.** Tags are clients. The fork does not forward packets or change anything about MeshCore packets it handles.
2. **No new packet types.** Everything is a standard `GRP_DATA` or channel text on a private channel, so every stock repeater handles it and nobody needs to upgrade.
3. **No location in adverts.** Advert location policy is forced to none on PPE tags.
4. **Direct before flood** for routine traffic, once a path to the base is known.
5. **Scope floods to the operation's region** and agree that region with the owners of the repeaters it uses. Bring portable repeaters for the operation where possible, which the project plan already includes.
6. **Rate limits in the firmware**, not just in settings: a minimum gap between reports, and a cap on SOS repeats.

### 7.2 Airtime budget

Every flooded report is sent once by the tag and once by each repeater that hears and forwards it. The table uses the 0.22 s `POS` packet from 4.3. These are upper bounds that assume every transmission lands in one shared radio area; spread-out meshes do better.

| Scenario | Channel time used (calculated) |
|---|---|
| 6 tags parked, report every 10 min, 4 repeaters forward | about 1% |
| 6 tags moving, report every 2 min, 4 repeaters forward | about 6% |
| 6 tags, report every 1 min, 4 repeaters forward | about 12% |
| 20 tags, report every 2 min, 6 repeaters forward | about 28% |
| 20 tags, report every 1 min, 6 repeaters forward | about 56% (unworkable) |
| 6 tags moving, every 2 min, sent direct over 2 hops | about 3%, and only along that path |

The lesson: six tags on a mixed schedule sit comfortably on a shared mesh. A large operation with frequent flooded reports would crowd out everyone else's traffic, and its own SOS messages. Motion-based reporting, direct paths and region scopes are what keep a big deployment workable.

### 7.3 New Zealand radio rules

- The PPE system runs under the **Short Range Devices General User Radio Licence** (Radiocommunications Regulations (General User Radio Licence for Short Range Devices) Notice 2022). For 915–928 MHz the notice allows up to **0 dBW (1 W) EIRP**; 920–928 MHz allows up to 6 dBW (4 W) EIRP with frequency hopping or digital modulation. Special Condition 23 limits unwanted emissions just outside the band. The notice sets **no duty-cycle limit** for these rows (duty-cycle limits in the notice apply to other bands).
- The New Zealand narrow channel (917.375 MHz) sits in the 1 W row. A tag at 22 dBm with a small antenna is well under that; a base or repeater with a high-gain antenna needs its EIRP checked.
- MeshCore repeaters default to a 50% duty-cycle limit (`set dutycycle`), which is a courtesy setting here, not a legal one.
- **Don't lean on amateur privileges for this traffic.** The PPE channel is encrypted, and amateur operation generally may not use codes or ciphers to hide the meaning of messages. Keep PPE on the GURL settings. *This is general guidance, not a ruling; confirm with NZART or RSM if amateur use is ever considered.*

---

## 8. Privacy, consent and safety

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

## 9. Hardware candidates

| Device | Radio | GNSS | Accelerometer | Battery | Other | Upstream MeshCore builds |
|---|---|---|---|---|---|---|
| **Seeed SenseCAP T1000-E** (in `equipment.md`) | Semtech LR1110 on nRF52840 | MediaTek AG3335 | 3-axis, I2C (unused upstream) | 700 mAh | Buzzer, one button, LED, light and temperature sensors, IP65, 85 × 55 × 6.5 mm, 32 g | companion (USB, BLE), sensor, repeater, room server |
| **RAK WisMesh Tag** (in the project plan) | Semtech SX1262 on nRF52840 | AT6558R | ST LIS2DH | 1000 mAh | User button; buzzer pin defined in the MeshCore build | companion (USB, BLE), sensor, repeater, room server |
| **SenseCAP Solar Node P1 Pro** (repeater kit in `equipment.md`) | — | — | — | Solar | Stays on stock repeater firmware | repeater |
| **Base radio** | Any companion radio over USB, for example a spare tag or a RAK4631 WisBlock | Not needed | — | Mains or power bank | Plugged into a laptop or Raspberry Pi running the base service | companion |

Both tags use the same Nordic nRF52840 chip, which helps: one PPE module, two board files. The T1000-E's card shape suits a lanyard or chest pocket; the WisMesh Tag's larger battery suits longer operations. Neither upstream variant drives the accelerometer, so the first fork milestone that needs it should start with one board.

---

## 10. Phased build plan

| Phase | Work | Done when |
|---|---|---|
| **0. Stock baseline** (now) | Private channel; lead polls tags by telemetry request; one tag on stock sensor firmware with a movement subscription; observer measures airtime. | Baseline numbers for battery, coverage and airtime on the local mesh. |
| **1. Base service** | Extend `observer/` into a base service using the `meshcore` Python library: roster, `POLL`, last-heard timers, amber and red states, audible alarm, map, CSV and GPX export. First bridge out (SARTrack or an APRS-style feed) as a stretch. | A lead can run a training night from a laptop. |
| **2. Tag fork v0** | Create the fork from upstream `companion-v1.19.0` and add the files from section 3. Build both tag targets in CI. Offer the button-hooks change upstream (section 3.3). PPE features: `POS` on a timer, `POLL` replies, `CHECKIN`, `SOS` with `ACK`, safe power-off, adverts without location. Development `data_type`. Host unit tests for the message code. | Both targets build; six tags report to the base on a training night; SOS round-trips. |
| **3. Motion and resilience** | Accelerometer driver; Parked, Moving and Alert modes; man-down; breadcrumbs and `TRACK`; direct-path replies; per-tag HMAC; WisMesh Tag tested on hardware. | Battery life over a full operational day; man-down false alarm rate measured. |
| **4. Field trials and release** | Operational trials and case studies; SOPs; register a `data_type` upstream; offer accelerometer drivers upstream; ask upstream whether a tracker UI like this one belongs alongside its other UI options; publish builds and docs under open licences. | Findings written into the project report; maintenance routine (section 11) running. |
| **Later, if needed** | Headless base firmware for a solar forward-base box (option C). | — |

MeshCore is MIT licensed, so the fork can be shared freely; keep the MIT notice.

**Prior art worth reading before writing code.** FieldMesh (MIT, based on MeshCore v1.18.0) adds GPS sharing and an SOS channel with a buzzer to trackers including the T1000-E; it shares position through adverts, which this design avoids for privacy. TapTap firmware is a headless T1000-E and WisMesh Tag build with canned messages and buzzer alerts. Meshcore SAR is a team-coordination app with live location. All are listed in the community `awesome-meshcore` index.

---

## 11. The case for funding support and maintenance

### 11.1 Why maintenance is the real cost

Writing the PPE features is a one-off. Keeping them on current MeshCore is not, and for safety equipment it can't be left to whoever has a free weekend.

**Upstream moves fast (read from the git history).**

| | |
|---|---|
| Companion releases in 2026 | 10: `v1.12.0` (29 Jan), `v1.13.0`, `v1.14.0`, `v1.14.1`, `v1.15.0`, `v1.16.0`, `v1.17.0`, `v1.17.1`, `v1.18.0`, `v1.19.0` (3 Dec) |
| Gap between minor releases | 2.5 to 10 weeks; the last four were 7 to 10 weeks apart |
| Activity, last 12 months | About 1,100 commits (merges aside) from 187 authors |
| Releases in 2026 that reshaped code a PPE fork depends on | 2: `v1.17` (multiple serial interfaces, `main.cpp`) and `v1.19` (UI moved to `src/helpers/ui`, channel datagrams added to the listener) |

**A fork that stops following goes stale within a quarter.** It misses radio and routing fixes, falls out of step with features the rest of the mesh starts using (region scopes, path-hash sizes, new repeater settings), and can't take security fixes quickly. Upstream added `loop.detect` to repeaters because "forked or custom firmware" that mishandled packets caused storms (`docs/cli_commands.md`); a neglected PPE fork is how a safety project becomes a nuisance on a shared community network.

### 11.2 Why this design keeps maintenance small and predictable

Because the fork only adds files (section 3), an upstream release **cannot cause a merge conflict**. The only way it can break the fork is by changing something the PPE files call, and that shows up as a compile error in CI, not as a subtle runtime fault. The pieces the fork relies on changed little over the year (read from git history, last 12 months):

| Upstream piece the fork relies on | Changes in 12 months | Effect on the fork |
|---|---|---|
| `MeshEventListener` (`onChannelDataRecv`) | 1 (the change that added it) | None so far |
| `BaseChatMesh::sendGroupData`, `sendGroupMessage`, `getChannel` | Signatures unchanged from `v1.15` to `v1.19` | None so far |
| The stock tag UI it inherits (`companion-orig`) | Changes flow in automatically | Breaks only if `begin()` changes its arguments |
| `AbstractUITask.h` | 12, including the move to `src/helpers/ui` | Mostly absorbed by inheriting the stock UI |
| `SensorManager.h` | 9 | Fork reads two fields (`node_lat`, `node_lon`) |
| `CompanionNodePrefs.h` | about 56 | Fork sets one field (`advert_loc_policy`); the deep-fork alternative would live here |
| Build target names (`t1000e_companion_radio_ble`, `RAK_WisMesh_Tag_companion_radio_ble`) | Not renamed in the period checked | A rename breaks the build config loudly; one-line fix |

For comparison, the older "small hooks in upstream files" approach hit one real conflict in four releases (section 3.5), and a deep fork would sit in the busiest files in the tree.

### 11.3 The maintenance routine

For each upstream companion release:

1. **Canary (continuous).** CI also builds the PPE targets nightly against upstream's `dev` branch, so a break is seen weeks before the release. (Tried once: the proof-of-concept files pass the same syntax check against `dev` as of 6 December, and the 8-line button change still applies cleanly.)
2. **Bump.** Move the fork to the new release tag. Re-apply the 8-line button change if upstream hasn't taken it.
3. **Build and unit-test.** CI builds both tag images and runs the PPE message tests on a PC (upstream already has a GoogleTest setup in `test/` that the fork can reuse).
4. **Bench test.** Two tags and a base, scripted checklist: position heard, poll answered, SOS and `ACK` round trip, check-in, safe power-off message, and an advert checked with the observer to confirm it carries no location.
5. **Field smoke test.** On a training night, before any operational tag is updated.
6. **Release.** Tag as `ppe-<upstream>-<n>` (for example `ppe-1.19.0-1`), publish images and release notes, update the tag inventory.

**Policy (proposal):** operational tags move to a new upstream release only after steps 3–5 pass and the release is about two weeks old; skipping a release is fine, falling more than two behind is not; an upstream security or radio fix gets a fast path.

### 11.4 Who does it

| Role | Does | Notes |
|---|---|---|
| **Firmware maintainer** (funded) | Owns the fork, CI, releases and upstream pull requests | Needs C++ on microcontrollers and PlatformIO |
| **Second builder** | Can build, test and release if the maintainer is away | Avoids a single point of failure |
| **Test and release steward** (AREC volunteer) | Runs the bench and field checklists, keeps the tag inventory | Already happens on training nights |
| **Safety owner** (AREC operational lead) | Decides when a release goes onto operational tags; owns the SOPs | The fork never updates itself |

### 11.5 What it costs (estimates)

These are planning estimates for someone already comfortable with embedded C++, not measured figures. Multiply by the relevant hourly or day rate.

| Work | Estimate |
|---|---|
| Phase 2 (tag fork v0, CI, tests, first upstream PR) | 10–20 person-days |
| Phase 3 (accelerometer, modes, man-down, breadcrumbs, HMAC) | 20–40 person-days |
| Routine release follow-up, 6–8 releases a year at 1–2 days each | 6–16 person-days a year |
| Releases that reshape what the fork relies on, about 2 a year at 2–4 days each | 4–8 person-days a year |
| Field fixes, key-rotation tooling, docs | 3–5 person-days a year |
| **Ongoing total** | **about 15–25 person-days a year** (overlapping ranges, not a simple sum) |
| Volunteer testing | About half a day per release, mostly on existing training nights |

### 11.6 What upstreaming saves

Each piece accepted upstream stops being AREC's to maintain and starts being tested by upstream's contributors.

| Offer upstream | Size | Saves |
|---|---|---|
| Button handlers `protected virtual` (section 3.3) | 8 lines, 1 file | The fork's only edit to an upstream file; afterwards every release is a pure tag bump |
| A registered `data_type` in `docs/number_allocations.md` | Docs only | Avoids a clash with other apps using the development range |
| Accelerometer drivers for the T1000-E and the WisMesh Tag's LIS2DH | Small, generic | Board-specific code that would otherwise break when upstream changes those boards; useful to the sensor role too |
| The PPE tracker UI itself, as one more UI option | The whole fork | If upstream wanted it, there would be no fork. Acceptance is uncertain (inference) |

Upstream's `CONTRIBUTING.md` asks for one change per pull request, small changes, and a human who has read every line and tested on hardware. Small, separate pull requests from a named maintainer with a track record are what it says get merged.

### 11.7 Risks and the exit plan

| Risk | Mitigation |
|---|---|
| Upstream reshapes or removes the plug-in points | Canary builds give warning; fall back to small hooks (section 3.5) |
| Upstream changes the packet or channel format | Affects every MeshCore user; follow upstream's migration, re-run the bench checklist |
| The maintainer leaves | Second builder; the routine is written down; the fork is small enough to hand over |
| Funding stops | **Exit plan:** reflash tags with stock companion firmware. Phase 0 polling (section 1.3) and the base service keep working; SOS, check-ins and man-down stop, so SOPs fall back to Tait radio and overdue procedures. Anything already upstream keeps working. |

### 11.8 The argument in short

- PPE firmware is only as trustworthy as its last test, so it needs a routine, a named owner and a budget, not goodwill.
- The fork has been designed so that following upstream is cheap: new files only, no merge conflicts, breakage caught at compile time.
- The ongoing cost is small and predictable (estimated 15–25 person-days a year) next to the cost of a stale fork on safety kit or on a shared community mesh.
- Money spent upstreaming the generic pieces reduces the ongoing cost and benefits other search and rescue groups using MeshCore.

---

## 12. Open questions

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
11. **Who holds the funded maintainer role**, and who is the second builder?
12. **Where the fork lives** (an AREC or project GitHub organisation) and **its licence**: this repository is CC0; MIT for the firmware files would match upstream and make upstreaming straightforward.

---

## Sources

Upstream MeshCore (read 5–6 December 2026, commit `a292187`, companion `v1.19.0`): <https://github.com/meshcore-dev/MeshCore>

- `docs/packet_format.md`, `docs/payloads.md`, `docs/number_allocations.md`, `docs/companion_protocol.md`, `docs/cli_commands.md`, `docs/faq.md`, `docs/radio_presets.md`, `CONTRIBUTING.md`
- `examples/companion_radio/main.cpp`, `examples/companion_radio/MyMesh.cpp`, `examples/simple_sensor/SensorMesh.cpp`
- `src/helpers/MeshEventListener.h`, `src/helpers/ui/AbstractUITask.h`, `src/helpers/ui/companion-orig/UITask.h` and `.cpp`, `src/helpers/BaseChatMesh.h`, `src/helpers/SensorManager.h`, `src/helpers/CompanionNodePrefs.h`, `src/helpers/sensors/EnvironmentSensorManager.cpp`, `src/helpers/radiolib/RadioLibWrappers.h`
- `platformio.ini`, `variants/t1000-e/`, `variants/rak_wismesh_tag/`, `test/`
- Git history and release tags `companion-v1.12.0` to `companion-v1.19.0`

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
