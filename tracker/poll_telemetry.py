#!/usr/bin/env python3
"""Ask a few MeshCore nodes for their telemetry (including GPS) through a USB companion radio, and watch the replies.

    pip install meshcore
    python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --list                      # who does this radio know?
    python3 tracker/poll_telemetry.py --port /dev/ttyUSB0 --nodes "Tag 1" "Tag 2" 3fa9c2  # poll them every 60 s

Each node must have this radio as a contact and allow telemetry (Base+GPS to get a position). See POLLING.md.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lpp  # noqa: E402

MIN_EVERY, MIN_GAP = 20, 3


def stamp():
    return datetime.now().strftime("%H:%M:%S")


def pick(contacts, wanted):
    """Match names (exact, any case) or key prefixes (6+ hex) against the radio's contacts."""
    out, errors = [], []
    for w in wanted:
        lw = w.lower()
        hits = [c for c in contacts.values() if c.get("adv_name", "").lower() == lw]
        if not hits and len(lw) >= 6 and all(ch in "0123456789abcdef" for ch in lw):
            hits = [c for c in contacts.values() if c.get("public_key", "").lower().startswith(lw)]
        if not hits:
            errors.append("'%s' is not a contact of this radio (try --list)" % w)
        elif len(hits) > 1:
            errors.append("'%s' matches %d contacts; use a longer key prefix" % (w, len(hits)))
        else:
            out.append(hits[0])
    return out, errors


def summarise(readings):
    """MeshCore's decoded Cayenne LPP readings -> the few things we care about."""
    s = {"gps": None, "voltage": None, "temp_c": None, "other": []}
    for r in readings or []:
        t, v = r.get("type"), r.get("value")
        if t == "gps" and isinstance(v, dict):
            s["gps"] = (v.get("latitude"), v.get("longitude"), v.get("altitude"))
        elif t == "voltage":
            s["voltage"] = v
        elif t == "temperature":
            s["temp_c"] = v
        else:
            s["other"].append("%s=%s" % (t, v))
    return s


def describe(name, res):
    if not res["ok"]:
        return "%s  %-14s NO REPLY after %.0fs%s" % (stamp(), name, res["rtt_s"], "  (" + res["error"] + ")" if res.get("error") else "")
    s, bits = res["summary"], []
    if s["gps"] and s["gps"][0] is not None:
        bits.append("GPS %.5f, %.5f%s" % (s["gps"][0], s["gps"][1], "" if s["gps"][2] is None else "  alt %.0f m" % s["gps"][2]))
    else:
        bits.append("no GPS in reply (tag has no fix, or telemetry permission is Base only)")
    if s["voltage"] is not None:
        bits.append("%.2f V (%d%%)" % (s["voltage"], lpp.battery_pct(s["voltage"])))
    if s["temp_c"] is not None:
        bits.append("%.1f C" % s["temp_c"])
    bits += s["other"]
    plen = res.get("path_len")
    path = "path unknown (flood)" if plen is None or plen < 0 else ("direct" if plen == 0 else "%d hop%s" % (plen, "" if plen == 1 else "s"))
    return "%s  %-14s %s | %s | %.1fs" % (stamp(), name, "; ".join(bits), path, res["rtt_s"])


async def poll_one(mc, contact, timeout):
    t0 = time.monotonic()
    name = contact.get("adv_name") or contact["public_key"][:8]
    res = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "name": name, "pub": contact["public_key"].upper(),
           "path_len": contact.get("out_path_len"), "ok": False}
    try:
        readings = await asyncio.wait_for(mc.commands.req_telemetry_sync(contact, timeout=timeout), timeout=max(timeout, 0) + 90 if timeout else 120)
        res["rtt_s"] = time.monotonic() - t0
        if readings:
            res.update(ok=True, readings=readings, summary=summarise(readings))
    except asyncio.TimeoutError:
        res["error"] = "gave up waiting"
    except Exception as e:                                        # a radio hiccup should not stop the watch
        res["error"] = "%s: %s" % (type(e).__name__, e)
    res.setdefault("rtt_s", time.monotonic() - t0)
    return res


def post_to_tracker(url, token, res):
    s = res["summary"]
    if not (s["gps"] and s["gps"][0] is not None):
        return
    body = {"pub": res["pub"], "name": res["name"], "lat": s["gps"][0], "lon": s["gps"][1], "alt_m": s["gps"][2],
            "source": "telemetry", "verified": True}
    if s["voltage"] is not None:
        body.update(battery_v=s["voltage"], battery_pct=lpp.battery_pct(s["voltage"]))
    if s["temp_c"] is not None:
        body["temp_c"] = s["temp_c"]
    rq = urllib.request.Request(url.rstrip("/") + "/api/ingest", data=json.dumps(body).encode(), method="POST",
                                headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(rq, timeout=5) as r:
        r.read()


class Stats:
    def __init__(self):
        self.rows = {}

    def add(self, res):
        r = self.rows.setdefault(res["name"], {"sent": 0, "ok": 0, "rtt": [], "last": None, "path": None})
        r["sent"] += 1
        if res["ok"]:
            r["ok"] += 1
            r["rtt"].append(res["rtt_s"])
            r["last"] = res["summary"]
        r["path"] = res.get("path_len")

    def table(self):
        out = ["", "%-14s %5s %5s %6s %8s %8s" % ("node", "sent", "got", "lost", "median s", "max s")]
        for n, r in self.rows.items():
            out.append("%-14s %5d %5d %5.0f%% %8s %8s" % (n, r["sent"], r["ok"], 100 * (r["sent"] - r["ok"]) / max(r["sent"], 1),
                       "%.1f" % statistics.median(r["rtt"]) if r["rtt"] else "-", "%.1f" % max(r["rtt"]) if r["rtt"] else "-"))
        return "\n".join(out)


async def cycle(mc, targets, args, stats, jsonl):
    for i, c in enumerate(targets):
        if i:
            await asyncio.sleep(args.gap)
        res = await poll_one(mc, c, args.timeout)
        stats.add(res)
        print(describe(res["name"], res), flush=True)
        if jsonl:
            jsonl.write(json.dumps(res) + "\n")
            jsonl.flush()
        if args.tracker and res["ok"]:
            try:
                post_to_tracker(args.tracker, args.token, res)
            except Exception as e:
                print("%s  (could not send to the tracker: %s)" % (stamp(), e), flush=True)


def raw_from(d):
    for k in ("payload", "raw", "raw_hex", "data"):
        v = d.get(k)
        if isinstance(v, (bytes, bytearray)):
            return bytes(v)
        if isinstance(v, str):
            try:
                return bytes.fromhex(v.strip())
            except ValueError:
                pass
    return None


def rx_line(ev_payload):
    """One line for a packet the radio heard, using the observer's decoder."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "observer"))
    import mc_decode
    d = ev_payload if isinstance(ev_payload, dict) else {}
    raw = raw_from(d)
    if raw is None:
        return None
    try:
        p = mc_decode.decode(raw)
    except mc_decode.BadPacket:
        return None
    via = ">".join(p["path"]) or "-"
    return "%s    heard %-8s %s  hops=%s path=%s snr=%s" % (stamp(), p["kind"], ("%s>%s" % (p.get("src", "?"), p.get("dst", "?"))) if "dst" in p else "", p["hops"], via, d.get("snr"))


async def amain(args):
    from meshcore import MeshCore, EventType            # pip install meshcore
    mc = await MeshCore.create_serial(args.port, args.baud)
    if mc is None:
        raise SystemExit("could not reach a MeshCore companion radio on %s (is the port right, and is the app or another program using it?)" % args.port)
    stats, jsonl = Stats(), None
    try:
        await mc.ensure_contacts()
        me = getattr(mc, "self_info", None) or {}
        print("%s  connected to %s on %s; %d contacts" % (stamp(), me.get("name", "radio"), args.port, len(mc.contacts)), flush=True)
        if args.list:
            for c in sorted(mc.contacts.values(), key=lambda c: c.get("adv_name", "")):
                plen = c.get("out_path_len", -1)
                print("%-18s type %-2s key %s  path %s  advert %s" % (c.get("adv_name", "?"), c.get("type"), c["public_key"][:12],
                      "flood" if plen is None or plen < 0 else "%d hops" % plen,
                      datetime.fromtimestamp(c.get("last_advert", 0)).strftime("%d %b %H:%M") if c.get("last_advert") else "never"))
            return
        targets, errors = pick(mc.contacts, args.nodes)
        if errors:
            raise SystemExit("\n".join(errors))
        if not targets:
            raise SystemExit("give --nodes (names or key prefixes), or use --list to see contacts")
        if args.every < MIN_EVERY or args.gap < MIN_GAP:
            raise SystemExit("keep --every >= %d s and --gap >= %d s: every request and reply uses shared airtime" % (MIN_EVERY, MIN_GAP))
        if len(targets) * args.gap > args.every:
            print("note: %d nodes x %d s gap is longer than --every %d s, so cycles will run back to back" % (len(targets), args.gap, args.every))
        mc.subscribe(EventType.PUSHED_TELEMETRY, lambda ev: print("%s  pushed telemetry from %s: %s" % (stamp(), (ev.payload or {}).get("pubkey_pre"), (ev.payload or {}).get("lpp")), flush=True))
        if args.rxlog:
            def on_rx(ev):
                line = rx_line(ev.payload)
                if line:
                    print(line, flush=True)
            mc.subscribe(EventType.RX_LOG_DATA, on_rx)
        if args.jsonl:
            jsonl = open(args.jsonl, "a")
        print("%s  polling %s every %d s (Ctrl-C to stop and see the summary)" % (stamp(), ", ".join(c.get("adv_name", "?") for c in targets), args.every), flush=True)
        n = 0
        while True:
            t0 = time.monotonic()
            await cycle(mc, targets, args, stats, jsonl)
            n += 1
            if args.once or (args.count and n >= args.count):
                break
            await asyncio.sleep(max(0, args.every - (time.monotonic() - t0)))
    finally:
        if stats.rows:
            print(stats.table(), flush=True)
        if jsonl:
            jsonl.close()
        try:
            await mc.disconnect()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="serial port of the companion radio, e.g. /dev/ttyUSB0 or COM5")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--list", action="store_true", help="list this radio's contacts and exit")
    ap.add_argument("--nodes", nargs="+", default=[], help="contacts to poll: names, or 6+ hex characters of a public key")
    ap.add_argument("--every", type=float, default=60, help="seconds between the start of each round (default 60, min %d)" % MIN_EVERY)
    ap.add_argument("--gap", type=float, default=10, help="seconds between one node and the next (default 10, min %d)" % MIN_GAP)
    ap.add_argument("--timeout", type=float, default=0, help="seconds to wait for each reply; 0 lets the radio suggest one")
    ap.add_argument("--once", action="store_true", help="one round, then the summary")
    ap.add_argument("--count", type=int, default=0, help="stop after this many rounds")
    ap.add_argument("--rxlog", action="store_true", help="also print every packet this radio hears, with its hops")
    ap.add_argument("--jsonl", metavar="FILE", help="append each result to this file as one JSON line")
    ap.add_argument("--tracker", metavar="URL", help="send each GPS reply to a running tracker/server.py, e.g. http://localhost:8780")
    ap.add_argument("--token", default=os.environ.get("TRACKER_TOKEN"), help="the tracker's write token")
    args = ap.parse_args()
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
