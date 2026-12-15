#!/usr/bin/env python3
"""Operation tracker: live map and telemetry feeds for MeshCore tags that send their GPS position.

    python3 tracker/server.py --sim 3                    # three roaming demo tags
    python3 tracker/server.py --sim 40 --timelapse 5     # many tags; only operation members are shown
    python3 tracker/server.py --mqtt-in localhost:1883   # real tags heard by the observer firmware
"""
import argparse
import json
import mimetypes
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import formats
import tiles
from ingest import Ingest
from registry import Registry, Rejected

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
FEEDS = {"json": "application/json", "geojson": "application/geo+json", "nmea": "text/plain; charset=utf-8",
         "gpx": "application/gpx+xml", "cot": "application/xml", "aprs": "text/plain; charset=utf-8",
         "lpp": "text/plain; charset=utf-8", "mqtt": "text/plain; charset=utf-8"}


class App:
    def __init__(self, reg, ing, cfg):
        self.reg, self.ing, self.cfg = reg, ing, cfg
        self.kinds = {}

    def default_op(self):
        open_ops = [o for o in self.reg.ops.values() if not o["closed"]]
        return (open_ops or list(self.reg.ops.values()) or [{"id": None}])[0]["id"]

    def feed(self, fmt, op, tag=None, limit=None):
        if op not in self.reg.ops:
            raise Rejected("no such operation")
        rows = self.reg.latest(op, tag)
        if fmt == "json":
            return formats.to_json(rows)
        if fmt == "geojson":
            tr = {}
            if tag or len(rows) <= 100:
                for r in rows:
                    tr[r["id"]] = (r["name"], self.reg.track(op, r["pub"], limit or 300))
            return formats.geojson(rows, tr)
        if fmt == "gpx":
            return formats.gpx({r["id"]: (r["name"], self.reg.track(op, r["pub"], limit or 1500)) for r in rows})
        if fmt == "nmea":
            return "\r\n".join("\r\n".join(formats.nmea(r)) for r in rows) + "\r\n"
        if fmt == "cot":
            return "\n".join(formats.cot(r) for r in rows)
        if fmt == "aprs":
            return "\n".join(formats.aprs(r, kind=self.kinds.get(r["pub"])) for r in rows)
        if fmt == "lpp":
            return "\n".join("%s %s" % (r["id"], formats.lpp_hex(r)) for r in rows)
        if fmt == "mqtt":
            return "\n".join("%s %s" % m for r in rows for m in formats.mqtt_messages(r))
        raise Rejected("unknown format")


def make_handler(app):
    reg, cfg = app.reg, app.cfg

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "meshppe-tracker"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj))

        def _fail(self, e, code=400):
            self._json({"error": str(e)}, code)

        def _authed(self):
            tok = cfg.get("token")
            if not tok:
                return True
            return self.headers.get("Authorization", "") == "Bearer " + tok

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 65536:
                raise Rejected("body too large")
            raw = self.rfile.read(n) if n else b""
            return json.loads(raw) if raw else {}

        def do_OPTIONS(self):
            self._send(204, b"", extra={"Access-Control-Allow-Methods": "GET,POST,DELETE", "Access-Control-Allow-Headers": "Authorization,Content-Type"})

        # ---------------- GET
        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            p = u.path
            try:
                if p == "/api/config":
                    return self._json(dict(centre=cfg["centre"], tiles=cfg.get("tiles"), linz_key=cfg.get("linz_key"), write_needs_token=bool(cfg.get("token")),
                                           infra=list(reg.infra.values()), op=app.default_op(), stale_after=reg.stale_after,
                                           signature=app.ing.signature, ingest=app.ing.stats, sim=cfg.get("sim", 0)))
                if p == "/api/ops":
                    return self._json([dict(reg.op_public(o), id=o) for o in reg.ops])
                m = re.match(r"^/api/ops/([^/]+)/(tags|heard)$", p)
                if m:
                    oid = m.group(1)
                    if oid not in reg.ops:
                        return self._fail("no such operation", 404)
                    if m.group(2) == "heard":
                        return self._json(reg.heard(oid))
                    return self._json(dict(op=reg.op_public(oid), seq=reg.seq, tags=reg.op_tags(oid)))
                m = re.match(r"^/api/ops/([^/]+)/tags/([0-9A-Fa-f]+)/track$", p)
                if m:
                    return self._json(reg.track(m.group(1), m.group(2), int(q.get("limit", 300)), int(q.get("since", 0))))
                m = re.match(r"^/api/ops/([^/]+)/stream$", p)
                if m:
                    return self._stream(m.group(1))
                m = re.match(r"^/feed/(\w+)$", p)
                if m:
                    fmt = m.group(1)
                    if fmt not in FEEDS:
                        return self._fail("formats: " + ", ".join(FEEDS), 404)
                    body = app.feed(fmt, q.get("op") or app.default_op(), q.get("tag"), int(q["limit"]) if "limit" in q else None)
                    return self._send(200, body, FEEDS[fmt])
                m = re.match(r"^/tiles/(\d+)/(\d+)/(\d+)\.png$", p)
                if m:
                    z, x, y = map(int, m.groups())
                    if z > 19 or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
                        return self._fail("bad tile", 404)
                    return self._send(200, tiles.tile_png(z, x, y), "image/png", {"Cache-Control": "max-age=3600"})
                return self._static(p)
            except Rejected as e:
                return self._fail(e, 404 if "no such" in str(e) or "not in" in str(e) else 400)
            except (ValueError, KeyError) as e:
                return self._fail(e)

        def _static(self, p):
            if p == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            p = "/index.html" if p == "/" else p
            fp = os.path.normpath(os.path.join(STATIC, p.lstrip("/")))
            if not fp.startswith(STATIC + os.sep) or not os.path.isfile(fp):
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            with open(fp, "rb") as f:
                self._send(200, f.read(), ctype, {"Cache-Control": "max-age=60" if "/vendor/" in fp else "no-store"})

        def _stream(self, oid):
            if oid not in reg.ops:
                return self._fail("no such operation", 404)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            seq = int(self.headers.get("Last-Event-ID") or 0)
            try:
                while True:
                    now = reg.wait(seq, 15)
                    if now == seq:
                        self.wfile.write(b": keepalive\n\n")
                    else:
                        out = []
                        for v in reg.op_tags(oid):
                            if v["last"] and v["last"]["seq"] > seq:
                                out.append(v["last"])
                        if out or oid not in reg.ops:
                            self.wfile.write(("id: %d\nevent: update\ndata: %s\n\n" % (now, json.dumps(out))).encode())
                        else:
                            self.wfile.write(("id: %d\nevent: members\ndata: {}\n\n" % now).encode())
                        seq = now
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        # ---------------- POST / DELETE (need the token when one is set)
        def do_POST(self):
            self._write("POST")

        def do_DELETE(self):
            self._write("DELETE")

        def _write(self, method):
            p = urlparse(self.path).path
            if not self._authed():
                return self._fail("this needs the access token (Authorization: Bearer ...)", 401)
            try:
                b = self._body()
                if method == "POST" and p == "/api/ops":
                    return self._json(reg.create_op(b.get("name")), 201)
                m = re.match(r"^/api/ops/([^/]+)/(close|reopen)$", p)
                if m and method == "POST":
                    (reg.close_op if m.group(2) == "close" else reg.reopen_op)(m.group(1))
                    return self._json(reg.op_public(m.group(1)))
                m = re.match(r"^/api/ops/([^/]+)/members$", p)
                if m and method == "POST":
                    pub = reg.add_member(m.group(1), b.get("key") or b.get("id"), b.get("label"))
                    return self._json({"added": pub}, 201)
                m = re.match(r"^/api/ops/([^/]+)/members/([0-9A-Fa-f]+)$", p)
                if m and method == "DELETE":
                    reg.remove_member(m.group(1), m.group(2))
                    return self._json({"removed": True})
                m = re.match(r"^/api/tags/([0-9A-Fa-f]+)/sos$", p)
                if m and method == "POST":
                    pub = reg.set_sos(m.group(1), bool(b.get("on", True)))
                    return self._json({"pub": pub, "sos": bool(b.get("on", True))})
                if method == "POST" and p == "/api/ingest":
                    if "raw" in b:
                        r = app.ing.packet(bytes.fromhex(b["raw"]), snr=b.get("snr"), rssi=b.get("rssi"))
                    elif "lpp" in b:
                        r = app.ing.telemetry(b.get("pub") or b.get("id"), bytes.fromhex(b["lpp"]))
                    else:
                        r = app.ing.report(b)
                    return self._json({"accepted": bool(r), "seq": r and r["seq"]}, 202)
                return self._fail("not found", 404)
            except Rejected as e:
                return self._fail(e, 404 if "no such" in str(e) else 400)
            except (ValueError, KeyError, TypeError) as e:
                return self._fail("bad request: %s" % e)

    return H


def start_mqtt_in(ing, hostport):
    import paho.mqtt.client as mqtt          # pip install paho-mqtt
    host, port = hostport.rsplit(":", 1)

    def on_message(c, u, msg):
        if not msg.topic.endswith("/packets"):
            return
        try:
            j = json.loads(msg.payload)
            raw = bytes.fromhex(str(j.get("raw", "")).strip())
            ing.packet(raw, snr=j.get("SNR"), rssi=j.get("RSSI"))
        except (ValueError, Rejected):
            pass

    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        c = mqtt.Client()
    c.on_message = on_message
    c.connect(host, int(port))
    c.subscribe("meshcore/#")
    c.loop_start()
    print("reading tag positions from meshcore/# on", hostport, flush=True)


def start_mqtt_out(reg, hostport, prefix):
    import paho.mqtt.client as mqtt
    host, port = hostport.rsplit(":", 1)
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        c = mqtt.Client()
    c.connect(host, int(port))
    c.loop_start()

    def pub(r):
        if any(r["pub"] in o["members"] and not o["closed"] for o in reg.ops.values()):
            for topic, payload in formats.mqtt_messages(r, prefix):
                c.publish(topic, payload)
    reg.listeners.append(pub)
    print("publishing members' positions to %s under %s/" % (hostport, prefix), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to share on the LAN (needs --token)")
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--centre", default="-45.8742,170.5036", help="lat,lon: map start and the simulator's origin (default Dunedin)")
    ap.add_argument("--sim", type=int, default=0, metavar="N", help="simulate N roaming tags")
    ap.add_argument("--demo-members", type=int, default=3, help="how many simulated tags start in the demo operation")
    ap.add_argument("--timelapse", type=float, default=1.0, help="simulated tags move this many times faster")
    ap.add_argument("--interval", type=float, default=15, help="seconds between simulated reports")
    ap.add_argument("--ops", default="operations.json", help="where operations are saved")
    ap.add_argument("--stale", type=float, default=180, help="seconds without a report before a tag shows as stale")
    ap.add_argument("--signature", choices=["require", "warn", "off"], default="warn", help="what to do with adverts whose signature does not check out")
    ap.add_argument("--mqtt-in", metavar="HOST:PORT", help="read tag adverts from the observer firmware's MQTT topics")
    ap.add_argument("--mqtt-out", metavar="HOST:PORT", help="publish operation members' positions to an MQTT broker")
    ap.add_argument("--mqtt-prefix", default="meshppe")
    ap.add_argument("--linz-key", default=os.environ.get("LINZ_KEY"), help="LINZ Data Service API key for NZ Topo50 tiles")
    ap.add_argument("--tiles", help="your own raster tile URL template, {z}/{x}/{y}")
    ap.add_argument("--token", default=os.environ.get("TRACKER_TOKEN"), help="needed to change operations or post data")
    a = ap.parse_args()

    if a.host not in ("127.0.0.1", "localhost", "::1") and not a.token:
        raise SystemExit("sharing beyond this computer needs --token (or TRACKER_TOKEN), so only you can change operations")
    lat, lon = (float(x) for x in a.centre.split(","))
    reg = Registry(a.ops, stale_after=a.stale)
    ing = Ingest(reg, a.signature)
    app = App(reg, ing, dict(centre=[lat, lon], tiles=a.tiles, linz_key=a.linz_key, token=a.token, sim=a.sim))
    if a.mqtt_in:
        start_mqtt_in(ing, a.mqtt_in)
    if a.mqtt_out:
        start_mqtt_out(reg, a.mqtt_out, a.mqtt_prefix)
    if a.sim:
        import sim
        s = sim.Simulator(ing, (lat, lon), a.sim, a.timelapse, a.interval)
        for t in s.tags:
            app.kinds[t.pub.hex().upper()] = t.kind
        s.prewarm(900)
        if "demo" not in reg.ops and not reg.ops:
            op = reg.create_op("Demo operation")
            for t in s.tags[:a.demo_members]:
                reg.add_member(op["id"], t.pub.hex(), t.name)
        threading.Thread(target=s.run, daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    print("tracker on http://%s:%d  (%s)" % (a.host, a.port, "simulating %d tags" % a.sim if a.sim else "waiting for tags"), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
