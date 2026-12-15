# Polling nodes for their location

A proof of concept: one MeshCore radio on USB, driven from the command line, asks 2 or 3 other nodes for their
telemetry (GPS position, battery, temperature) on a timer and prints what comes back.

    laptop ──USB── companion radio ))) mesh ((( Tag 1, Tag 2, Tag 3
    poll_telemetry.py   sends a telemetry request to one node at a time, waits for its reply

The request is addressed to one node and answered by that node only. Nothing is plotted or stored unless you
ask for it (`--jsonl`, `--tracker`).

## What you need

- **The polling radio**: any MeshCore board flashed with the **USB companion** firmware (not the repeater or room
  server firmware). Plug it into the laptop. Close any app that has it open; only one program can use the port.
- **2 or 3 nodes to poll**, with GPS if you want a position back.
- **Each of them must know this radio as a contact, and this radio must know them.** Let them hear each other's adverts
  (or add the contacts by hand), then check with `--list`.
- **Each of them must allow telemetry for contacts.** The setting is on the node's own app or screen, usually called
  Telemetry or Permissions, with choices along the lines of *Deny*, *Base* and *Base+GPS*. Choose **Base+GPS** to get a
  position. With *Base* you get battery and sensors but no location; with *Deny* you get nothing.

```
pip install meshcore
```

## Run it

Find the port (`ls /dev/ttyUSB* /dev/ttyACM*` on Linux, `/dev/cu.usb*` on macOS, Device Manager on Windows; on Linux
you may need to be in the `dialout` group).

```
# 1. who does this radio know?
python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --list

# 2. ask each node once and stop (names are matched exactly; or give 6+ hex characters of a public key)
python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --nodes "Tag 1" "Tag 2" "Tag 3" --once

# 3. keep watching: a round every 60 s, see every packet the radio hears, keep a log
python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --nodes "Tag 1" "Tag 2" "Tag 3" --rxlog --jsonl poll.jsonl

# 4. also feed the live map (run tracker/server.py first, and add the tags to an operation)
python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --nodes "Tag 1" "Tag 2" --tracker http://localhost:8780 --token "$TRACKER_TOKEN"
```

Ctrl-C stops it and prints a summary per node.

## What you should see

An illustration of the shape of the output (these numbers are made up):

```
14:02:11  connected to USB node on /dev/ttyUSB0; 5 contacts
14:02:11  polling Tag 1, Tag 2, Tag 3 every 60 s (Ctrl-C to stop and see the summary)
14:02:14  Tag 1          GPS -45.87420, 170.50360  alt 25 m; 3.95 V (72%); 11.2 C | 1 hop | 2.9s
14:02:34  Tag 2          NO REPLY after 31s
14:02:47  Tag 3          no GPS in reply (tag has no fix, or telemetry permission is Base only); 4.01 V (79%) | direct | 1.6s

node            sent   got   lost median s    max s
Tag 1              5     5     0%      2.8      3.4
Tag 2              5     2    60%     14.1     22.0
```

With `--rxlog`, lines starting `heard` show each packet the radio picks up, with its hops and signal, so you can watch the
request go out and the reply come back (and everyone else's traffic).

## What to measure in a first trial

For each node, at a few distances and with and without a repeater between: how often it replies, how long a reply takes,
how many hops the path shows, and whether the GPS reading is present and plausible. Walk one node away until it stops
answering, and note where. That tells you the real update rate and reach, which decide whether polling is usable for tracking.

## If a node does not answer

- It does not have this radio as a contact, or the permission is *Deny* (or *Base* when you want GPS).
- It is out of range, asleep, or its battery is low. Try with it beside the polling radio first.
- The first request to a node with no known path may be flooded and take longer; later ones follow the learned path.
- A reply without GPS usually means the tag has no fix yet. Take it outside.
- `could not reach a MeshCore companion radio`: wrong port, another program holds it, or the radio is not running the
  USB companion firmware.

## Airtime

Every request and every reply uses time on the shared channel, and everyone nearby waits for it. The script refuses
`--every` under 20 s or `--gap` under 3 s. Poll only the nodes you need, and use your own frequency settings or a private
mesh for anything bigger than a trial.

## Not yet checked

- Not run against a real radio. The tests use a fake one. The calls follow the `meshcore` Python library (2.3.25), read
  from its source: `MeshCore.create_serial`, `ensure_contacts`, `commands.req_telemetry_sync`, and the
  `RX_LOG_DATA` and `PUSHED_TELEMETRY` events. That library decodes telemetry replies as Cayenne LPP, and it reads
  the encoding this project uses for GPS, voltage and temperature the same way (a test checks it).
- The `--rxlog` field names (`payload`, `snr`) are guessed from the observer's serial adapter. If no `heard` lines
  appear, the printed keys are the thing to look at.
- The permission names above come from user guides for other MeshCore devices and may be worded differently in the phone app.
- It polls; it does not use telemetry subscriptions (the library supports them, so a tag could push updates instead of being asked).
- Whether a reply's GPS is the node's own live fix or its last advertised position is not something this checks.
