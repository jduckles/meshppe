"""Tags, operations and position reports.

A tag is identified by its MeshCore public key, so any number of tags can be heard, and any of them
can be added to an operation. Nothing is plotted or served until a tag is a member of an operation.
"""
import json
import math
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone

HEX = re.compile(r"^[0-9a-fA-F]+$")


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def haversine_m(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742000 * math.asin(math.sqrt(h))


def bearing_deg(a_lat, a_lon, b_lat, b_lon):
    p1, p2, dl = math.radians(a_lat), math.radians(b_lat), math.radians(b_lon - a_lon)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class Rejected(Exception):
    pass


class Registry:
    def __init__(self, path=None, keep=1500, stale_after=180, clock=time.time):
        self.cond = threading.Condition(threading.RLock())
        self.tags = {}          # PUB (64 hex, upper) -> tag
        self.ops = {}           # op id -> op
        self.infra = {}         # PUB -> repeater / room server with a location
        self.seq = 0
        self.keep = keep
        self.stale_after = stale_after
        self.clock = clock
        self.path = path
        self.listeners = []
        if path and os.path.exists(path):
            with open(path) as f:
                self.ops = json.load(f).get("ops", {})

    # ---------- persistence
    def _save(self):
        if not self.path:
            return
        d = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump({"ops": self.ops}, f, indent=2)
        os.replace(tmp, self.path)

    # ---------- reports
    def ingest(self, pub, lat, lon, now=None, name=None, role=None, verified=False, source="api",
               advert_ts=None, **extra):
        """Add one position report. Raises Rejected with a reason when it is not acceptable."""
        pub = str(pub).upper()
        if len(pub) != 64 or not HEX.match(pub):
            raise Rejected("public key must be 64 hex characters")
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            raise Rejected("lat/lon must be numbers")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or math.isnan(lat) or math.isnan(lon):
            raise Rejected("position out of range")
        if lat == 0 and lon == 0:
            raise Rejected("0,0 means no fix")
        now = now if now is not None else self.clock()
        if now > self.clock() + 300:
            raise Rejected("timestamp in the future")
        with self.cond:
            t = self.tags.setdefault(pub, dict(pub=pub, id=pub[:12], name=None, role=None, first=now,
                                               reports=[], last_advert_ts=None, sos=False, missed=0))
            if advert_ts is not None:
                if t["last_advert_ts"] is not None and advert_ts <= t["last_advert_ts"]:
                    raise Rejected("repeat or replay of an older advert")
            if t["reports"] and now < t["reports"][-1]["ts"]:
                raise Rejected("older than the latest report")
            if advert_ts is not None:
                t["last_advert_ts"] = advert_ts
            if name:
                t["name"] = name
            if role:
                t["role"] = role
            derived = []
            prev = t["reports"][-1] if t["reports"] else None
            speed, course = extra.pop("speed_ms", None), extra.pop("course_deg", None)
            if prev and (speed is None or course is None):
                dt = now - prev["ts"]
                d = haversine_m(prev["lat"], prev["lon"], lat, lon)
                if 1 <= dt <= 900 and d / dt < 80:
                    if speed is None:
                        speed = d / dt
                        derived.append("speed_ms")
                    if course is None and d > 3:
                        course = bearing_deg(prev["lat"], prev["lon"], lat, lon)
                        derived.append("course_deg")
            self.seq += 1
            r = dict(seq=self.seq, id=pub[:12], pub=pub, name=t["name"] or pub[:8], role=t["role"],
                     ts=now, time=iso(now), lat=round(lat, 6), lon=round(lon, 6), alt_m=extra.get("alt_m"),
                     speed_ms=None if speed is None else round(speed, 2),
                     course_deg=None if course is None else round(course, 1),
                     hdop=extra.get("hdop"), sats=extra.get("sats"), fix=extra.get("fix", 3),
                     battery_pct=extra.get("battery_pct"), battery_v=extra.get("battery_v"),
                     temp_c=extra.get("temp_c"), snr_db=extra.get("snr_db"), rssi_dbm=extra.get("rssi_dbm"),
                     hops=extra.get("hops"), via=extra.get("via") or [], sos=t["sos"],
                     verified=bool(verified), source=source, derived=derived)
            t["reports"].append(r)
            del t["reports"][:-self.keep]
            self.cond.notify_all()
        for fn in list(self.listeners):
            try:
                fn(r)
            except Exception:
                pass
        return r

    def add_telemetry(self, pub, now=None, **vals):
        """Merge battery, temperature etc. into the latest report of a tag (no new position)."""
        with self.cond:
            t = self.tags.get(str(pub).upper())
            if not t or not t["reports"]:
                return None
            r = t["reports"][-1]
            for k, v in vals.items():
                if v is not None:
                    r[k] = v
            self.seq += 1
            r["seq"] = self.seq
            self.cond.notify_all()
            return r

    def note_infra(self, pub, name, role, lat, lon, now=None):
        with self.cond:
            self.infra[str(pub).upper()] = dict(pub=str(pub).upper(), id=str(pub)[:12].upper(), name=name or str(pub)[:8],
                                                role=role, lat=lat, lon=lon, ts=now or self.clock())

    def label_for_hash(self, h):
        """Best name for a 1-byte (or longer) path hash, from repeaters and tags heard so far."""
        h = str(h).upper()
        with self.cond:
            for pub, n in self.infra.items():
                if pub.startswith(h):
                    return n["name"]
            for pub, t in self.tags.items():
                if pub.startswith(h) and t["name"]:
                    return t["name"]
        return h

    def set_sos(self, ident, on):
        pub = self.resolve(ident)
        with self.cond:
            self.tags.setdefault(pub, dict(pub=pub, id=pub[:12], name=None, role=None, first=self.clock(),
                                           reports=[], last_advert_ts=None, sos=False, missed=0))["sos"] = bool(on)
            t = self.tags[pub]
            if t["reports"]:
                self.seq += 1
                t["reports"][-1]["sos"] = bool(on)
                t["reports"][-1]["seq"] = self.seq
            self.cond.notify_all()
        return pub

    # ---------- finding tags
    def resolve(self, ident):
        """Full 64-hex key, or a unique prefix (8+ hex) of a tag that has been heard."""
        ident = str(ident).strip().upper()
        if not HEX.match(ident or "x"):
            raise Rejected("not a hex key")
        if len(ident) == 64:
            return ident
        if len(ident) < 8:
            raise Rejected("give at least 8 hex characters of the key")
        with self.cond:
            m = [p for p in self.tags if p.startswith(ident)]
        if not m:
            raise Rejected("no tag heard with that key; use the full 64-character key to add one that has not been heard yet")
        if len(m) > 1:
            raise Rejected("that prefix matches more than one tag")
        return m[0]

    # ---------- operations
    def create_op(self, name):
        name = (name or "").strip()
        if not name:
            raise Rejected("an operation needs a name")
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "op"
        oid, n = base, 2
        with self.cond:
            while oid in self.ops:
                oid, n = "%s-%d" % (base, n), n + 1
            self.ops[oid] = dict(id=oid, name=name, created=iso(self.clock()), closed=None, members={})
            self._save()
            return self.ops[oid]

    def _op(self, oid):
        if oid not in self.ops:
            raise Rejected("no such operation")
        return self.ops[oid]

    def add_member(self, oid, ident, label=None):
        pub = self.resolve(ident)
        with self.cond:
            op = self._op(oid)
            if op["closed"]:
                raise Rejected("that operation is closed")
            op["members"][pub] = dict(label=(label or "").strip() or None, added=iso(self.clock()))
            self._save()
            self.cond.notify_all()
        return pub

    def remove_member(self, oid, ident):
        pub = self.resolve(ident)
        with self.cond:
            self._op(oid)["members"].pop(pub, None)
            self._save()
            self.cond.notify_all()

    def close_op(self, oid):
        with self.cond:
            self._op(oid)["closed"] = iso(self.clock())
            self._save()

    def reopen_op(self, oid):
        with self.cond:
            self._op(oid)["closed"] = None
            self._save()

    # ---------- views
    def _view(self, t, member):
        last = t["reports"][-1] if t and t["reports"] else None
        age = None if not last else max(0.0, self.clock() - last["ts"])
        return dict(id=member["pub"][:12], pub=member["pub"], name=member.get("label") or (t and t["name"]) or member["pub"][:8],
                    advert_name=t and t["name"], role=t and t["role"], last=last, age_s=None if age is None else round(age, 1),
                    stale=None if age is None else age > self.stale_after, sos=bool(t and t["sos"]),
                    verified=bool(last and last["verified"]), source=last and last["source"], heard=bool(last))

    def op_tags(self, oid):
        with self.cond:
            op = self._op(oid)
            out = []
            for pub, m in op["members"].items():
                t = self.tags.get(pub)
                v = self._view(t, dict(m, pub=pub))
                if v["last"]:
                    v["last"] = dict(v["last"], name=v["name"])
                out.append(v)
            return out

    def latest(self, oid, tag=None):
        rows = [v["last"] for v in self.op_tags(oid) if v["last"] and (not tag or v["id"].upper().startswith(tag.upper()))]
        return rows

    def track(self, oid, ident, limit=300, since=0):
        pub = self.resolve(ident)
        with self.cond:
            if pub not in self._op(oid)["members"]:
                raise Rejected("that tag is not in this operation")
            name = self.op_tags(oid)
            label = next((v["name"] for v in name if v["pub"] == pub), pub[:8])
            t = self.tags.get(pub)
            return [dict(r, name=label) for r in (t["reports"] if t else []) if r["seq"] > since][-limit:]

    def heard(self, oid=None):
        """Tags heard with a position but not in the operation. No coordinates are included."""
        with self.cond:
            members = set(self.ops[oid]["members"]) if oid in self.ops else set()
            out = []
            for pub, t in self.tags.items():
                if pub in members or not t["reports"]:
                    continue
                r = t["reports"][-1]
                out.append(dict(id=pub[:12], pub=pub, name=t["name"] or pub[:8], role=t["role"], verified=r["verified"],
                                source=r["source"], age_s=round(self.clock() - r["ts"], 1), reports=len(t["reports"])))
            return sorted(out, key=lambda x: x["age_s"])

    def op_public(self, oid):
        with self.cond:
            op = self._op(oid)
            return dict(id=op["id"], name=op["name"], created=op["created"], closed=op["closed"], members=len(op["members"]))

    def wait(self, after_seq, timeout=15):
        with self.cond:
            if self.seq <= after_seq:
                self.cond.wait(timeout)
            return self.seq
