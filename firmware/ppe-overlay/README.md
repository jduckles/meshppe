# PPE overlay sketch for MeshCore companion firmware

A proof-of-concept for the "following fork" described in
[`custom-firmware.md`](../../custom-firmware.md), section 3. It is a sketch to show
the shape of the approach, not firmware to put on anyone's tag.

**Status:** syntax-checked on a PC against upstream MeshCore `companion-v1.19.0`
with upstream's own test mocks. Not yet built for a tag, flashed or run.

## What it is

New files only. Copied onto a checkout of upstream MeshCore at `companion-v1.19.0`,
they add two PlatformIO environments and edit no upstream file:

| File | What it does |
|---|---|
| `variants/ppe_tag/platformio.ini` | Adds `t1000e_ppe_tag` and `RAK_WisMesh_Tag_ppe_tag`. Each extends upstream's BLE companion build for that tag and swaps in the PPE UI folder. Picked up by upstream's existing `extra_configs = variants/*/platformio.ini` line. |
| `src/helpers/ui/ppe-tag/UITask.h` | A `UITask` that inherits upstream's tag UI (`companion-orig`) unchanged and adds PPE behaviour. |
| `src/helpers/ui/ppe-tag/CompanionUITask.cpp` | Compiles upstream's `companion-orig/UITask.cpp`, unchanged, under the name `CompanionUITask`. |
| `src/helpers/ui/ppe-tag/UITask.cpp` | The PPE behaviour: position report on a timer and on request, location kept out of adverts, and an SOS. |
| `upstream-pr/companion-orig-virtual-buttons.diff` | The one small upstream change that lets the PPE UI re-map the button (for SOS, check-in and safe power-off). Until it is merged upstream, leave `PPE_UPSTREAM_BUTTON_HOOKS` undefined and the button keeps its stock behaviour. |

What the sketch does today:

- Sends a 12-byte position datagram (`GRP_DATA`, development `data_type` `0xFF01`) on
  the private channel in slot `PPE_CHANNEL_IDX` every `PPE_POS_INTERVAL_SECS`.
- Sends one straight away when it hears a `0xFF02` poll on that channel.
- Forces the advert location policy to "none".
- With `PPE_UPSTREAM_BUTTON_HOOKS` and the upstream diff applied: a long press sends
  an SOS datagram plus a plain channel text, in place of powering off.

It does not yet use the message format in section 4 of the report, check who sent a
poll, spread replies over time, or handle check-ins, man-down or safe power-off.

## Try it

```sh
git clone https://github.com/meshcore-dev/MeshCore && cd MeshCore
git checkout companion-v1.19.0
cp -r /path/to/meshppe/firmware/ppe-overlay/src /path/to/meshppe/firmware/ppe-overlay/variants .
pio run -e t1000e_ppe_tag
```

`git status` should then show only untracked files: that is the point.
