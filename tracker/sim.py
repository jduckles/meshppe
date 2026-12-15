"""Roaming tags for the demo. Each simulated tag has its own Ed25519 key and sends signed adverts with a
location, exactly the packets a real tag would, plus Cayenne LPP telemetry. They go through the same
ingest code as real traffic. Routes are illustrative loops around a centre point, not real tracks.
"""
import bisect
import hashlib
import math
import random
import threading
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import lpp
import mc_decode_path  # noqa: F401  (puts ../observer on sys.path)
import mc_decode

M_PER_DEG = 111320.0
KINDS = {  # speed m/s, mean seconds between stops, stop length range
    "walker": (1.3, 120, (20, 60)), "runner": (3.0, 400, (10, 25)), "vehicle": (11.0, 150, (15, 45)), "hiker": (1.0, 200, (30, 120))}
HANDMADE = [
    ("walker", [(0, 0), (250, 150), (600, 320), (900, 700), (850, 1150), (500, 1300), (150, 1000), (-150, 600), (-250, 200)]),
    ("runner", [(-300, -100), (-700, -300), (-1100, -250), (-1300, -600), (-1000, -900), (-600, -700), (-400, -1000), (-100, -1100), (100, -800), (-100, -400)]),
    ("vehicle", [(200, -200), (1500, -400), (3200, 200), (5200, 900), (6500, 2200), (5000, 3200), (2800, 2800), (1200, 1800), (500, 500)]),
]
# (east m, north m, name, 1-byte hash)
REPEATERS = [(1800, 1500, "Repeater 1", 0xA1), (-2600, -1200, "Repeater 2", 0xB2)]
DIRECT_RANGE, REPEATER_RANGE = 1200, 4500
SHADOWS = [(700, 1000, 250)]   # radio shadow: most reports from inside are lost


class Route:
    def __init__(self, pts, samples=24):
        n, dense = len(pts), []
        for i in range(n):
            p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
            for k in range(samples):
                t = k / samples
                dense.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t * t
                                          + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t ** 3) for j in (0, 1)))
        dense.append(dense[0])
        self.pts, self.cum = dense, [0.0]
        for a, b in zip(dense, dense[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.length = self.cum[-1]

    def at(self, s):
        s %= self.length
        i = min(bisect.bisect_right(self.cum, s) - 1, len(self.pts) - 2)
        a, b = self.pts[i], self.pts[i + 1]
        seg = max(self.cum[i + 1] - self.cum[i], 1e-9)
        f = (s - self.cum[i]) / seg
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, (math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) + 360) % 360


def key_for(i):
    """Same simulated tags every run, so an operation saved to disk keeps working."""
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"meshppe-sim-tag-%d" % i).digest())


def pub_bytes(k):
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def make_route(i, rnd):
    if i < len(HANDMADE):
        return HANDMADE[i]
    kind = ["walker", "runner", "vehicle", "hiker"][i % 4]
    cx, cy = rnd.uniform(-2500, 3500), rnd.uniform(-2000, 3000)
    rad = rnd.uniform(300, 900) * (4 if kind == "vehicle" else 1)
    n = rnd.randint(6, 9)
    ph = rnd.uniform(0, 6.28)
    return kind, [(cx + rad * rnd.uniform(.7, 1.3) * math.cos(ph + 6.283 * k / n), cy + rad * rnd.uniform(.7, 1.3) * math.sin(ph + 6.283 * k / n)) for k in range(n)]


class SimTag:
    def __init__(self, i, rnd):
        self.i, self.name = i, "Tag %d" % (i + 1)
        self.kind, pts = make_route(i, rnd)
        self.route = Route(pts)
        self.key, self.pub = key_for(i), pub_bytes(key_for(i))
        v, self.pause_every, self.pause_len = KINDS[self.kind]
        self.speed = v * rnd.uniform(.9, 1.1)
        self.s = rnd.uniform(0, self.route.length)
        self.paused = 0.0
        self.phase = rnd.uniform(0, 6.28)
        self.noise = [0.0, 0.0]
        self.v = 0.0
        self.course = 0.0
        self.battery = rnd.uniform(70, 100)
        self.next_report = 0.0
        self.advert_ts = 1_700_000_000 + i * 1000

    def step(self, dt, rnd, t, lapse):
        if self.paused > 0:
            self.paused -= dt
            self.v = 0.0
        else:
            self.v = self.speed * (0.85 + 0.3 * (0.5 + 0.5 * math.sin(t / 37 + self.phase))) * lapse
            self.s += self.v * dt
            if rnd.random() < dt / self.pause_every:
                self.paused = rnd.uniform(*self.pause_len)
        self.noise = [0.9 * n + rnd.gauss(0, 1.2) for n in self.noise]
        self.battery = max(1.0, self.battery - dt * 0.0006)

    def true_pos(self):
        e, n, c = self.route.at(self.s)
        if self.v > 0:
            self.course = c
        return e, n


def link(e, n):
    """Who hears a tag at (e, n) metres from the observer: (path hashes, snr) or None when out of range."""
    for sx, sy, r in SHADOWS:
        if math.hypot(e - sx, n - sy) < r:
            return ("shadow",)
    d0 = math.hypot(e, n)
    if d0 <= DIRECT_RANGE:
        return [], 10 - 20 * math.log10(max(d0, 50) / 1000) / 1.6
    ranked = sorted(((math.hypot(e - rx, n - ry), h, (rx, ry)) for rx, ry, _, h in REPEATERS))
    d, h, _ = ranked[0]
    if d > REPEATER_RANGE:
        return None
    path = [h]
    if h != REPEATERS[0][3]:           # only Repeater 1 reaches the observer; others relay through it
        path = [h, REPEATERS[0][3]]
    return [("%02X" % x) for x in path], 10 - 20 * math.log10(max(d, 50) / 1000) / 1.6


class Simulator:
    def __init__(self, ingest, centre, n=3, lapse=1.0, interval=15, seed=7, clock=time.time):
        self.ing, self.centre, self.lapse, self.interval, self.clock = ingest, centre, lapse, interval, clock
        self.rnd = random.Random(seed)
        self.tags = [SimTag(i, self.rnd) for i in range(n)]
        self.t = 0.0
        self.stop = threading.Event()

    def ll(self, e, n):
        lat0, lon0 = self.centre
        return lat0 + n / M_PER_DEG, lon0 + e / (M_PER_DEG * math.cos(math.radians(lat0)))

    def announce_repeaters(self, now):
        for rx, ry, name, h in REPEATERS:
            pub = hashlib.sha256(b"meshppe-sim-rep-%d" % h).digest()[:31] + bytes([0])
            pub = bytes([h]) + pub[1:]
            lat, lon = self.ll(rx, ry)
            payload = mc_decode.advert_payload(pub, name, 2, ts=1_700_000_000, loc=(lat, lon))
            try:
                self.ing.packet(mc_decode.build(1, 4, payload), now=now)
            except Exception:
                pass

    def _emit(self, tag, now, wall_t):
        e, n = tag.true_pos()
        e, n = e + tag.noise[0], n + tag.noise[1]
        lk = link(e, n)
        if lk is None or lk == ("shadow",) and self.rnd.random() < 0.85:
            return
        path, snr = (lk if lk != ("shadow",) else ([], -9.0))
        lat, lon = self.ll(e, n)
        alt = 40 + 25 * math.sin(tag.s / 400) + 10 * math.sin(tag.s / 90)
        tag.advert_ts += 1
        payload = mc_decode.advert_payload(tag.pub, tag.name, 1, ts=tag.advert_ts, loc=(lat, lon),
                                           sign=tag.key.sign)
        raw = mc_decode.build(1, 4, payload, path)
        snr = round(snr + self.rnd.gauss(0, 1.5), 1)
        try:
            self.ing.packet(raw, snr=snr, rssi=int(-115 + (snr + 10) * 2.2), now=now)
            volts = 3.3 + 0.9 * tag.battery / 100
            temp = 12 + 4 * math.sin(wall_t / 900 + tag.phase) + self.rnd.gauss(0, .15)
            self.ing.telemetry(tag.pub.hex(), lpp.encode(voltage=volts, temp_c=temp), now=now)
            # a GPS tag also knows its own speed, course and fix quality; fold them into the report
            r = self.ing.reg.tags[tag.pub.hex().upper()]["reports"][-1]
            r.update(speed_ms=round(tag.v / self.lapse, 2), course_deg=round(tag.course, 1), alt_m=round(alt, 1),
                     hdop=round(0.9 + 0.3 * (1 + math.sin(wall_t / 150 + tag.phase)), 1), sats=int(8 + round(2 * math.sin(wall_t / 200 + tag.phase))),
                     derived=[])
        except Exception:
            pass

    def advance(self, dt, now=None, step=1.0):
        now = now if now is not None else self.clock()
        rem = dt
        while rem > 1e-9:
            d = min(step, rem)
            rem -= d
            self.t += d
            for tag in self.tags:
                tag.step(d, self.rnd, self.t, self.lapse)
                sos = self.ing.reg.tags.get(tag.pub.hex().upper(), {}).get("sos")
                if self.t >= tag.next_report:
                    tag.next_report = self.t + (5 if sos else self.interval) * self.rnd.uniform(.9, 1.1)
                    self._emit(tag, now - rem, self.t)

    def prewarm(self, seconds=900):
        now = self.clock()
        self.announce_repeaters(now - seconds)
        for tag in self.tags:
            tag.next_report = self.rnd.uniform(0, self.interval)
        t = 0.0
        saved, self.lapse = self.lapse, 1.0
        while t < seconds:
            self.advance(1.0, now=now - seconds + t)
            t += 1.0
        self.lapse = saved

    def run(self):
        last = time.monotonic()
        while not self.stop.wait(0.25):
            nowm = time.monotonic()
            self.advance(nowm - last)
            last = nowm
