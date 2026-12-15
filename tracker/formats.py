"""One position report in many telemetry formats. A report is the dict Registry.ingest returns."""
import json
import math
from xml.sax.saxutils import escape, quoteattr

import lpp
from registry import iso

SYMBOLS = {"vehicle": ">", "default": "["}


def _dm(value, deg_width, decimals):
    """Degrees + decimal minutes as NMEA and APRS write them: (digits, hemisphere-agnostic)."""
    v = abs(value)
    unit = 10 ** decimals
    total = int(round(v * 60 * unit))
    deg, rem = divmod(total, 60 * unit)
    mins = rem / unit
    return "%0*d%0*.*f" % (deg_width, deg, 3 + decimals, decimals, mins)


# ---------- JSON, GeoJSON, MQTT
def to_json(reports):
    return json.dumps({"tags": reports}, indent=1)


def geojson(reports, tracks=None):
    feats = []
    for r in reports:
        props = {k: v for k, v in r.items() if k not in ("lat", "lon")}
        feats.append({"type": "Feature", "id": r["id"], "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]] + ([r["alt_m"]] if r.get("alt_m") is not None else [])},
                      "properties": props})
    for tid, (name, pts) in (tracks or {}).items():
        if len(pts) > 1:
            feats.append({"type": "Feature", "id": tid + "-track", "geometry": {"type": "LineString", "coordinates": [[p["lon"], p["lat"]] for p in pts]},
                          "properties": {"id": tid, "name": name, "kind": "track", "from": pts[0]["time"], "to": pts[-1]["time"]}})
    return json.dumps({"type": "FeatureCollection", "features": feats}, indent=1)


def mqtt_messages(r, prefix="meshppe"):
    """[(topic, payload)]: one topic for where the tag is, one for how it is."""
    pos = {k: r[k] for k in ("time", "lat", "lon", "alt_m", "speed_ms", "course_deg", "hdop", "sats") if r.get(k) is not None}
    state = {k: r[k] for k in ("time", "battery_pct", "battery_v", "temp_c", "snr_db", "rssi_dbm", "hops", "via", "sos", "verified") if r.get(k) is not None}
    base = "%s/tags/%s" % (prefix, r["id"])
    return [(base + "/position", json.dumps(pos)), (base + "/state", json.dumps(state))]


# ---------- NMEA 0183
def nmea_checksum(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return "%02X" % c


def _sentence(body):
    return "$%s*%s" % (body, nmea_checksum(body))


def nmea(r):
    t = r["ts"]
    hhmmss = iso(t)[11:19].replace(":", "") + ".00"
    ddmmyy = iso(t)[8:10] + iso(t)[5:7] + iso(t)[2:4]
    lat = _dm(r["lat"], 2, 4) + "," + ("N" if r["lat"] >= 0 else "S")
    lon = _dm(r["lon"], 3, 4) + "," + ("E" if r["lon"] >= 0 else "W")
    valid = r.get("fix", 3) not in (0, None)
    gga = _sentence("GPGGA,%s,%s,%s,%d,%02d,%s,%s,M,,M,," % (
        hhmmss, lat, lon, 1 if valid else 0, r.get("sats") or 0,
        "" if r.get("hdop") is None else "%.1f" % r["hdop"], "" if r.get("alt_m") is None else "%.1f" % r["alt_m"]))
    rmc = _sentence("GPRMC,%s,%s,%s,%s,%.1f,%.1f,%s,,,A" % (
        hhmmss, "A" if valid else "V", lat, lon, (r.get("speed_ms") or 0) * 1.943844, r.get("course_deg") or 0, ddmmyy))
    return [gga, rmc]


# ---------- GPX 1.1
def gpx(tracks):
    """tracks: {id: (name, [reports])}"""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="meshppe tracker" xmlns="http://www.topografix.com/GPX/1/1">']
    for tid, (name, pts) in tracks.items():
        out.append("<trk><name>%s</name><trkseg>" % escape(name))
        for p in pts:
            out.append('<trkpt lat="%.6f" lon="%.6f">%s<time>%s</time></trkpt>' % (
                p["lat"], p["lon"], "" if p.get("alt_m") is None else "<ele>%.1f</ele>" % p["alt_m"], p["time"]))
        out.append("</trkseg></trk>")
    out.append("</gpx>")
    return "\n".join(out)


# ---------- Cursor on Target (TAK)
def cot(r, stale_s=120):
    detail = ['<contact callsign=%s/>' % quoteattr(r["name"])]
    if r.get("speed_ms") is not None or r.get("course_deg") is not None:
        detail.append('<track speed="%.1f" course="%.1f"/>' % (r.get("speed_ms") or 0, r.get("course_deg") or 0))
    if r.get("battery_pct") is not None:
        detail.append('<status battery="%d"/>' % r["battery_pct"])
    remarks = ["via " + " > ".join(r["via"]) if r.get("via") else "", "SOS" if r.get("sos") else "", "" if r.get("verified") else "unverified"]
    remarks = ", ".join(x for x in remarks if x)
    if remarks:
        detail.append("<remarks>%s</remarks>" % escape(remarks))
    t, st = r["time"], iso(r["ts"] + stale_s)
    return ('<event version="2.0" uid="meshppe-%s" type="a-f-G-U-C" how="m-g" time="%s" start="%s" stale="%s">'
            '<point lat="%.6f" lon="%.6f" hae="%.1f" ce="%.0f" le="9999999"/><detail>%s</detail></event>') % (
        r["id"], t, t, st, r["lat"], r["lon"], r.get("alt_m") or 0, (r.get("hdop") or 5) * 4, "".join(detail))


# ---------- APRS (uncompressed position, no timestamp)
def aprs(r, callsign=None, kind=None):
    call = callsign or ("MESH" + r["id"][:2])[:6] + "-7"
    sym = SYMBOLS.get(kind, SYMBOLS["default"])
    lat = _dm(r["lat"], 2, 2) + ("N" if r["lat"] >= 0 else "S")
    lon = _dm(r["lon"], 3, 2) + ("E" if r["lon"] >= 0 else "W")
    cs = ""
    if r.get("speed_ms") is not None and r.get("course_deg") is not None:
        cs = "%03d/%03d" % (int(round(r["course_deg"])) % 360 or 360 if r["course_deg"] else 0, min(999, round(r["speed_ms"] * 1.943844)))
    alt = "/A=%06d" % max(0, round((r.get("alt_m") or 0) * 3.28084)) if r.get("alt_m") is not None else ""
    return "%s>APMESH,TCPIP*:!%s/%s%s%s%s %s" % (call, lat, lon, sym, cs, alt, r["name"])


# ---------- Cayenne LPP
def lpp_hex(r):
    return lpp.encode(gps=(r["lat"], r["lon"], r.get("alt_m") or 0), voltage=r.get("battery_v"), temp_c=r.get("temp_c"),
                      digital=r.get("sos")).hex()
