"""Run: python3 tracker/test_tracker.py"""
import json
import os
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import formats  # noqa: E402
import ingest  # noqa: E402
import lpp  # noqa: E402
import mc_decode  # noqa: E402
import sim  # noqa: E402
from registry import Registry, Rejected  # noqa: E402

K = sim.key_for(1)
PUB = sim.pub_bytes(K)
PH = PUB.hex().upper()
NOW = 1_800_000_000.0


def advert(ts, lat=-45.87, lon=170.5, key=K, tamper=False):
    pub = sim.pub_bytes(key)
    p = bytearray(mc_decode.advert_payload(pub, "Alex", 1, ts=ts, loc=(lat, lon), sign=key.sign))
    if tamper:
        p[-1] ^= 1
    return mc_decode.build(1, 4, bytes(p))


def fresh(sig="require"):
    reg = Registry(clock=lambda: NOW)
    return reg, ingest.Ingest(reg, sig)


def test_signed_advert_becomes_a_verified_position():
    reg, ing = fresh()
    r = ing.packet(advert(100), now=NOW)
    assert r["verified"] and abs(r["lat"] + 45.87) < 1e-6 and abs(r["lon"] - 170.5) < 1e-6 and r["name"] == "Alex"


def test_forged_advert_is_rejected_when_required_and_flagged_when_warning():
    reg, ing = fresh("require")
    try:
        ing.packet(advert(100, tamper=True), now=NOW)
        assert False
    except Rejected:
        pass
    assert not reg.tags
    reg, ing = fresh("warn")
    r = ing.packet(advert(100, tamper=True), now=NOW)
    assert r["verified"] is False and ing.stats["unverified"] == 1


def test_someone_elses_key_cannot_sign_for_a_tag():
    reg, ing = fresh("require")
    other = sim.key_for(2)
    p = bytearray(mc_decode.advert_payload(PUB, "Alex", 1, ts=5, loc=(-45.8, 170.5), sign=other.sign))
    try:
        ing.packet(mc_decode.build(1, 4, bytes(p)), now=NOW)
        assert False
    except Rejected:
        pass


def test_replayed_and_older_adverts_are_ignored():
    reg, ing = fresh()
    ing.packet(advert(100), now=NOW)
    for ts in (100, 99):
        try:
            ing.packet(advert(ts), now=NOW + 5)
            assert False
        except Rejected:
            pass
    assert len(reg.tags[PH]["reports"]) == 1
    assert ing.packet(advert(101, lat=-45.88), now=NOW + 5)["lat"] == -45.88


def test_bad_positions_are_refused():
    reg, ing = fresh("off")
    for lat, lon in ((0, 0), (91, 10), (10, 181), ("x", 1)):
        try:
            reg.ingest(PH, lat, lon, now=NOW)
            assert False, (lat, lon)
        except Rejected:
            pass
    try:
        reg.ingest(PH, -45, 170, now=NOW + 9999)
        assert False
    except Rejected:
        pass
    try:
        reg.ingest("12", -45, 170, now=NOW)
        assert False
    except Rejected:
        pass


def test_speed_and_course_are_derived_from_two_fixes():
    reg, _ = fresh("off")
    reg.ingest(PH, -45.0, 170.0, now=NOW)
    r = reg.ingest(PH, -45.0, 170.001, now=NOW + 60)       # ~78 m east in a minute
    assert 1.1 < r["speed_ms"] < 1.5 and 85 < r["course_deg"] < 95 and "speed_ms" in r["derived"]


def test_operations_membership_and_privacy():
    reg, ing = fresh()
    ing.packet(advert(100), now=NOW)
    op = reg.create_op("Search Otago Peninsula")
    assert op["id"] == "search-otago-peninsula"
    assert [h["pub"] for h in reg.heard(op["id"])] == [PH]          # heard, listed, no coordinates
    assert "lat" not in reg.heard(op["id"])[0]
    assert reg.latest(op["id"]) == []                                 # nothing served until added
    reg.add_member(op["id"], PH[:10], "Alex ZL4ABC")
    rows = reg.latest(op["id"])
    assert len(rows) == 1 and rows[0]["name"] == "Alex ZL4ABC"
    assert reg.heard(op["id"]) == []
    reg.remove_member(op["id"], PH[:10])
    assert reg.latest(op["id"]) == []


def test_add_by_prefix_needs_a_heard_tag_but_full_key_does_not():
    reg, _ = fresh()
    op = reg.create_op("x")["id"]
    for bad in ("zz", "ABCD", "A" * 12):
        try:
            reg.add_member(op, bad)
            assert False, bad
        except Rejected:
            pass
    assert reg.add_member(op, "AB" * 32, "later") == "AB" * 32
    assert reg.op_tags(op)[0]["heard"] is False


def test_operations_survive_a_restart(tmp=None):
    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "ops.json")
    r1 = Registry(path)
    o = r1.create_op("Night exercise")["id"]
    r1.add_member(o, "CD" * 32, "Sam")
    r2 = Registry(path)
    assert r2.ops[o]["members"]["CD" * 32]["label"] == "Sam"


def test_many_tags():
    reg, ing = fresh("require")
    for i in range(500):
        k = sim.key_for(i)
        ing.packet(advert(100, lat=-45.8 - i / 10000, key=k), now=NOW)
    assert len(reg.tags) == 500 and len(reg.heard()) == 500


def test_cayenne_lpp_roundtrip_and_merge():
    d = lpp.decode(lpp.encode(gps=(-45.8742, 170.5036, 25.5), voltage=3.95, temp_c=-3.4, digital=True))
    assert d["gps"] == (-45.8742, 170.5036, 25.5) and d["voltage"] == 3.95 and d["temp_c"] == -3.4 and d["digital"][4] is True
    assert lpp.decode(b"\x01\xff\x00") == {}                          # unknown type stops cleanly
    reg, ing = fresh()
    ing.packet(advert(100), now=NOW)
    r = ing.telemetry(PH[:12], lpp.encode(voltage=4.2, temp_c=9.0), now=NOW)
    assert r["battery_pct"] == 100 and r["temp_c"] == 9.0
    r2 = ing.telemetry(PH, lpp.encode(gps=(-45.9, 170.6, 10)), now=NOW + 30)
    assert r2["source"] == "telemetry" and r2["verified"] is False


REPORT = dict(id="ABCDEF123456", pub="AB" * 32, name="Tag <1> & co", ts=1765800000.0, time="2025-12-15T12:00:00Z", lat=-45.8742, lon=170.5036,
              alt_m=25.0, speed_ms=1.4, course_deg=90.0, hdop=1.0, sats=9, fix=3, battery_pct=80, battery_v=4.02, temp_c=14.2,
              snr_db=8.5, rssi_dbm=-80, hops=1, via=["Repeater 1"], sos=False, verified=True)


def test_nmea_checksum_and_fields():
    assert formats.nmea_checksum("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,") == "47"
    gga, rmc = formats.nmea(REPORT)
    for s in (gga, rmc):
        body, cs = s[1:].split("*")
        assert formats.nmea_checksum(body) == cs
    f = rmc.split(",")
    assert f[2] == "A" and f[3] == "4552.4520" and f[4] == "S" and f[5] == "17030.2160" and f[6] == "E" and f[9] == "151225"


def test_gpx_cot_geojson_parse():
    g = ET.fromstring(formats.gpx({"a": ("Tag <1> & co", [REPORT, dict(REPORT, time="2025-12-15T12:00:15Z")])}))
    ns = "{http://www.topografix.com/GPX/1/1}"
    pts = g.findall(".//%strkpt" % ns)
    assert len(pts) == 2 and pts[0].get("lat") == "-45.874200"
    e = ET.fromstring(formats.cot(REPORT))
    assert e.get("version") == "2.0" and e.find("point").get("lon") == "170.503600" and e.find("detail/contact").get("callsign") == "Tag <1> & co"
    gj = json.loads(formats.geojson([REPORT], {"ABCDEF123456": ("x", [REPORT, REPORT])}))
    assert gj["features"][0]["geometry"]["coordinates"] == [170.5036, -45.8742, 25.0] and gj["features"][1]["geometry"]["type"] == "LineString"


def test_aprs_and_mqtt_and_lpp():
    a = formats.aprs(REPORT, callsign="MESHP1-7")
    assert a.startswith("MESHP1-7>APMESH,TCPIP*:!4552.45S/17030.22E[090/003/A=000082 ")
    topics = dict(formats.mqtt_messages(REPORT))
    assert set(topics) == {"meshppe/tags/ABCDEF123456/position", "meshppe/tags/ABCDEF123456/state"}
    assert json.loads(topics["meshppe/tags/ABCDEF123456/position"])["lat"] == -45.8742
    d = lpp.decode(bytes.fromhex(formats.lpp_hex(REPORT)))
    assert d["gps"][:2] == (-45.8742, 170.5036) and d["voltage"] == 4.02


def test_simulated_tags_run_through_the_real_pipeline():
    reg = Registry()
    ing = ingest.Ingest(reg, "require")
    s = sim.Simulator(ing, (-45.8742, 170.5036), n=12)
    s.prewarm(600)
    assert len(reg.tags) == 12 and len(reg.infra) == 2 and ing.stats["unverified"] == 0
    assert any(r["hops"] == 1 for t in reg.tags.values() for r in t["reports"])
    assert all(r["verified"] for t in reg.tags.values() for r in t["reports"])


def _server():
    import server
    reg = Registry()
    ing = ingest.Ingest(reg, "require")
    app = server.App(reg, ing, dict(centre=[-45.87, 170.5], token="s3cret"))
    srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return reg, ing, srv, "http://127.0.0.1:%d" % srv.server_address[1]


def _req(url, method="GET", body=None, token=None):
    rq = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                headers=dict({"Content-Type": "application/json"}, **({"Authorization": "Bearer " + token} if token else {})))
    try:
        with urllib.request.urlopen(rq, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_http_api_token_and_feeds():
    reg, ing, srv, base = _server()
    try:
        ing.packet(advert(100, lat=-45.86), now=time.time() - 30)
        ing.packet(advert(101, lat=-45.87), now=time.time() - 10)
        c, b, _ = _req(base + "/api/ops", "POST", {"name": "Drill"})
        assert c == 401                                               # writes need the token
        c, b, _ = _req(base + "/api/ops", "POST", {"name": "Drill"}, "s3cret")
        assert c == 201
        oid = json.loads(b)["id"]
        c, b, _ = _req(base + "/feed/json?op=" + oid)
        assert json.loads(b)["tags"] == []                            # nothing served before a tag is added
        c, b, _ = _req(base + "/api/ops/%s/members" % oid, "POST", {"key": PH[:12], "label": "Alex"}, "s3cret")
        assert c == 201
        for fmt, ctype in (("json", "application/json"), ("geojson", "application/geo+json"), ("nmea", "text/plain"), ("gpx", "application/gpx+xml"),
                           ("cot", "application/xml"), ("aprs", "text/plain"), ("lpp", "text/plain"), ("mqtt", "text/plain")):
            c, b, h = _req(base + "/feed/%s?op=%s" % (fmt, oid))
            assert c == 200 and h["Content-Type"].startswith(ctype) and b.strip(), fmt
            if fmt in ("json", "geojson", "gpx", "cot", "aprs"):
                assert "Alex" in b, fmt                                 # the operation's label, not the tag's own name
        c, b, _ = _req(base + "/api/ops/%s/tags/%s/track" % (oid, PH[:12]))
        assert len(json.loads(b)) == 2
        c, b, _ = _req(base + "/api/ingest", "POST", {"pub": "CD" * 32, "lat": -45.9, "lon": 170.4, "name": "Gateway tag"}, "s3cret")
        assert c == 202 and json.loads(b)["accepted"]
        c, b, _ = _req(base + "/api/ingest", "POST", {"pub": "CD" * 32, "lat": 0, "lon": 0}, "s3cret")
        assert c == 400
        c, b, _ = _req(base + "/api/ops/nope/tags")
        assert c == 404
        c, b, h = _req(base + "/tiles/12/3990/2470.png")
        assert c == 200 and b[:1] != "{"
        c, b, _ = _req(base + "/../server.py")
        assert c == 404
    finally:
        srv.shutdown()


def test_sse_streams_updates():
    reg, ing, srv, base = _server()
    try:
        oid = reg.create_op("s")["id"]
        reg.add_member(oid, PH, "A")
        got = []

        def listen():
            with urllib.request.urlopen(base + "/api/ops/%s/stream" % oid, timeout=8) as r:
                for line in r:
                    if line.startswith(b"data:") and b"lat" in line:
                        got.append(line)
                        return
        t = threading.Thread(target=listen)
        t.start()
        time.sleep(0.5)
        ing.packet(advert(100), now=time.time())
        t.join(6)
        assert got and json.loads(got[0][5:])[0]["name"] == "A"
    finally:
        srv.shutdown()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
