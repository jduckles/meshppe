#!/usr/bin/env python3
"""The observer: shows the traffic on the mesh on a big screen.

    python3 observer/observer.py --sim                      practise with made-up traffic
    python3 observer/observer.py --mqtt localhost:1883      observer firmware -> local Mosquitto broker
    python3 observer/observer.py --serial /dev/ttyUSB0      a USB companion radio's RF log

then open http://localhost:8765 on the laptop (or project it). The observer only listens.

It decodes each packet header itself (mc_decode.py), so it needs no internet. Channel text is
encrypted, so the screen shows THAT someone spoke on a channel and how far it travelled, never
the words. Name a repeater the screen has not heard an advert from with --name A1=Repeater 1.

Input adapters other than --sim are written from the docs and NOT tested against a radio.
"""
import argparse
import asyncio
import json
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import mc_decode

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP = 400


class State:
    def __init__(self, names):
        self.lock = threading.Lock()
        self.seq = 0
        self.rx = []                  # every reception, newest last
        self.nodes = {}               # pubkey hex -> dict(name, role, last, snr, count)
        self.names = names            # hash prefix -> label given on the command line
        self.start = time.time()

    def label(self, h):
        if h in self.names:
            return self.names[h]
        for pub, n in self.nodes.items():
            if pub.startswith(h) and n.get("name"):
                return n["name"]
        return h

    def role_of(self, h):
        for pub, n in self.nodes.items():
            if pub.startswith(h):
                return n.get("role")
        return None

    def add(self, raw: bytes, snr=None, rssi=None, now=None):
        try:
            p = mc_decode.decode(raw)
        except mc_decode.BadPacket as e:
            return None
        now = now or time.time()
        snr = _num(snr)
        rssi = _num(rssi)
        with self.lock:
            if p["ptype"] == 4 and "pub" in p:
                n = self.nodes.setdefault(p["pub"], dict(count=0))
                n.update(name=p.get("name") or n.get("name"), role=p.get("role"), last=now, snr=snr)
                n["count"] += 1
            self.seq += 1
            p.update(seq=self.seq, t=now, snr=snr, rssi=rssi)
            p["path_names"] = [self.label(h) for h in p["path"]]
            if "src" in p:
                p["src_name"], p["dst_name"] = self.label(p["src"]), self.label(p["dst"])
            if "pub" in p:
                p["from_name"] = p.get("name") or p["pub"][:2]
            self.rx.append(p)
            del self.rx[:-KEEP]
        return p

    def snapshot(self, since):
        with self.lock:
            new = [r for r in self.rx if r["seq"] > since]
            nodes = [dict(pub=k, hash=k[:2], **{x: v.get(x) for x in ("name", "role", "last", "snr", "count")})
                     for k, v in self.nodes.items()]
            for n in nodes:
                n["name"] = n["name"] or self.names.get(n["hash"]) or n["hash"]
            for h, nm in self.names.items():
                if not any(n["hash"] == h for n in nodes):
                    nodes.append(dict(pub=h, hash=h, name=nm, role=None, last=None, snr=None, count=0))
            return dict(seq=self.seq, now=time.time(), up=time.time() - self.start, rx=new, nodes=nodes)


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def serve(state, port):
    page = open(os.path.join(HERE, "dashboard.html"), "rb").read()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/api/state":
                since = int(parse_qs(u.query).get("since", ["0"])[0])
                body, ctype = json.dumps(state.snapshot(since)).encode(), "application/json"
            elif u.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            elif u.path in ("/", "/index.html"):
                body, ctype = page, "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("screen: http://localhost:%d" % port, flush=True)
    return srv


# ----------------------------------------------------------------------------- input adapters

def feed_sim(state, speed=1.0, down=None):
    """Made-up traffic: two repeaters, six tags, adverts and channel chatter, with realistic copies.
    The observer hears each message straight from the sender AND as relayed by the repeaters."""
    rnd = random.Random(7)
    rep = [("A1", "Repeater 1"), ("B2", "Repeater 2")]
    pubs = {}
    for h, name in rep:
        pubs[name] = (bytes.fromhex(h) + bytes(rnd.randrange(256) for _ in range(31)), 2)
    tags = ["Tag %d" % i for i in range(1, 7)]
    for i, name in enumerate(tags):
        first = rnd.choice([x for x in range(1, 256) if x not in (0xA1, 0xB2)])
        pubs[name] = (bytes([first]) + bytes(rnd.randrange(256) for _ in range(31)), 1)
    chan = bytes([0x5C])
    down = down if down is not None else set()

    def send(raw, snr):
        state.add(raw, snr=round(snr, 1), rssi=int(-110 + snr * 3))

    def heard_via(origin_near):
        # which repeaters relay: each tag is near one repeater; repeaters hear each other
        a, b = ("A1", "B2") if origin_near == 0 else ("B2", "A1")
        return [[], [a], [a, b]]

    def burst(make, near, direct_ok=True):
        for k, via in enumerate(heard_via(near)):
            if any(v in down for v in via):
                continue
            if k == 0 and not direct_ok:
                continue
            send(make(via), rnd.uniform(-8, 11) - 3 * k)
            time.sleep(rnd.uniform(0.15, 0.5) / speed)

    # opening: every device says hello; a repeater is heard directly and via the other repeater
    for h, name in rep:
        pub, role = pubs[name]
        other = "B2" if h == "A1" else "A1"
        for via in ([], [other]):
            send(mc_decode.build(1, 4, mc_decode.advert_payload(pub, name, role), via), rnd.uniform(0, 9))
            time.sleep(0.3 / speed)
    for name in tags:
        pub, role = pubs[name]
        burst(lambda via, pub=pub, name=name, role=role: mc_decode.build(1, 4, mc_decode.advert_payload(pub, name, role), via),
              tags.index(name) % 2)
    while True:
        time.sleep(rnd.uniform(2.0, 6.0) / speed)
        who = rnd.choice(tags)
        near = tags.index(who) % 2
        r = rnd.random()
        if r < 0.5:
            cipher = bytes(rnd.randrange(256) for _ in range(rnd.randrange(12, 60)))
            burst(lambda via: mc_decode.build(1, 5, chan + b"\x12\x34" + cipher, via), near)
        elif r < 0.75:
            other = rnd.choice([t for t in tags if t != who])
            cipher = bytes(rnd.randrange(256) for _ in range(rnd.randrange(12, 40)))
            body = pubs[other][0][:1] + pubs[who][0][:1] + b"\x56\x78" + cipher
            burst(lambda via: mc_decode.build(1, 2, body, via), near)
            time.sleep(0.4 / speed)
            send(mc_decode.build(1, 8, pubs[who][0][:1] + pubs[other][0][:1] + b"\x9a\xbc\x00\x02" + b"\x00" * 4), 6.0)
            send(mc_decode.build(2, 3, rnd.randbytes(4), [pubs[other][0][:1].hex()]), 5.0)
        elif r < 0.9:
            pub, role = pubs[who]
            burst(lambda via: mc_decode.build(1, 4, mc_decode.advert_payload(pub, who, role), via), near)
        else:
            cipher = bytes(rnd.randrange(256) for _ in range(rnd.randrange(12, 30)))
            burst(lambda via: mc_decode.build(1, 5, chan + b"\x12\x34" + cipher, via), near)


def _bytes_from(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, str):
        try:
            return bytes.fromhex(v.strip())
        except ValueError:
            return None
    return None


def feed_mqtt(state, hostport):
    import paho.mqtt.client as mqtt          # pip install paho-mqtt
    host, port = hostport.rsplit(":", 1)

    def on_message(c, u, msg):
        if not msg.topic.endswith("/packets"):
            return
        try:
            j = json.loads(msg.payload)
        except ValueError:
            return
        raw = _bytes_from(j.get("raw"))
        if raw:
            state.add(raw, snr=j.get("SNR"), rssi=j.get("RSSI"))

    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        c = mqtt.Client()
    c.on_message = on_message
    c.connect(host, int(port))
    c.subscribe("meshcore/#")
    print("listening to meshcore/# on", hostport, flush=True)
    c.loop_forever()


def feed_serial(state, port):
    from meshcore import MeshCore, EventType     # pip install meshcore

    async def run():
        mc = await MeshCore.create_serial(port)
        if mc is None:
            raise SystemExit("could not reach the radio on %s" % port)
        warned = []

        def on_rx(ev):
            d = ev.payload if isinstance(ev.payload, dict) else {}
            raw = next((_bytes_from(d[k]) for k in ("payload", "raw", "raw_hex", "data") if k in d), None)
            if raw is None or state.add(raw, snr=d.get("snr"), rssi=d.get("rssi")) is None:
                if not warned:
                    warned.append(1)
                    print("could not decode an RF log event; keys seen:", sorted(d), flush=True)

        mc.subscribe(EventType.RX_LOG_DATA, on_rx)
        print("listening to the RF log on", port, flush=True)
        while True:
            await asyncio.sleep(3600)

    asyncio.run(run())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sim", action="store_true")
    g.add_argument("--mqtt", metavar="HOST:PORT")
    g.add_argument("--serial", metavar="PORT")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--speed", type=float, default=1.0, help="simulator speed-up")
    ap.add_argument("--name", action="append", default=[], metavar="HASH=LABEL")
    a = ap.parse_args()
    names = dict(x.split("=", 1) for x in a.name)
    state = State({k.upper(): v for k, v in names.items()})
    serve(state, a.port)
    if a.sim:
        feed_sim(state, a.speed)
    elif a.mqtt:
        feed_mqtt(state, a.mqtt)
    else:
        feed_serial(state, a.serial)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
