"""Turn what a gateway hears into position reports.

Three ways in, all ending in Registry.ingest:
  packet()     a raw MeshCore packet (from the observer firmware or a serial log). Only adverts that carry a
               location become positions. The advert's Ed25519 signature is checked against its public key.
  telemetry()  Cayenne LPP bytes a gateway has already decrypted for one tag (battery, temperature, GPS).
  report()     a plain JSON position from any other gateway.
"""
import os
import sys
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "observer"))
import mc_decode  # noqa: E402
import lpp  # noqa: E402
from registry import Rejected  # noqa: E402


def verify_advert(pub_hex, advert_ts, sig_hex, app_hex):
    """True when the signature over key + timestamp + app data checks out. The byte order follows the field
    order in the MeshCore payload docs; it has not been tried against a real tag yet."""
    try:
        msg = bytes.fromhex(pub_hex) + int(advert_ts).to_bytes(4, "little") + bytes.fromhex(app_hex)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(sig_hex), msg)
        return True
    except (InvalidSignature, ValueError):
        return False


class Ingest:
    def __init__(self, registry, signature="warn"):
        assert signature in ("require", "warn", "off")
        self.reg, self.signature = registry, signature
        self.stats = dict(packets=0, adverts=0, positions=0, rejected=0, unverified=0, other=0)
        self.last_reject = None

    def packet(self, raw, snr=None, rssi=None, now=None):
        self.stats["packets"] += 1
        try:
            p = mc_decode.decode(raw)
        except mc_decode.BadPacket:
            self.stats["rejected"] += 1
            return None
        if p["ptype"] != 4 or "pub" not in p:
            self.stats["other"] += 1
            return None
        self.stats["adverts"] += 1
        role = p.get("role")
        if "lat" not in p:
            return None
        if role in ("repeater", "room"):
            self.reg.note_infra(p["pub"], p.get("name"), role, p["lat"], p["lon"], now)
            return None
        ok = self.signature != "off" and verify_advert(p["pub"], p["advert_time"], p["sig"], p["app"])
        if self.signature == "require" and not ok:
            return self._reject("advert signature does not match its public key")
        if self.signature != "off" and not ok:
            self.stats["unverified"] += 1
        try:
            via = [self.reg.label_for_hash(h) for h in p.get("path", [])]
            r = self.reg.ingest(p["pub"], p["lat"], p["lon"], now=now, name=p.get("name"), role=role, verified=ok,
                                source="advert", advert_ts=p["advert_time"], snr_db=snr, rssi_dbm=rssi,
                                hops=len(p.get("path", [])) if p.get("flood") else 0, via=via)
        except Rejected as e:
            return self._reject(str(e))
        self.stats["positions"] += 1
        return r

    def telemetry(self, ident, data, now=None):
        """data: Cayenne LPP bytes. Merges battery and temperature into the tag's latest report; a GPS
        reading in it becomes a new, unsigned position."""
        try:
            pub = self.reg.resolve(ident)
        except Rejected as e:
            return self._reject(str(e))
        v = lpp.decode(data)
        vals = {}
        if "voltage" in v:
            vals.update(battery_v=v["voltage"], battery_pct=lpp.battery_pct(v["voltage"]))
        if "temp_c" in v:
            vals["temp_c"] = v["temp_c"]
        if "gps" in v:
            lat, lon, alt = v["gps"]
            try:
                return self.reg.ingest(pub, lat, lon, now=now, source="telemetry", alt_m=alt, **vals)
            except Rejected as e:
                return self._reject(str(e))
        return self.reg.add_telemetry(pub, **vals)

    def report(self, d, now=None):
        """Plain JSON from another gateway: {"pub", "lat", "lon", optional "name", "alt_m", "battery_pct", ...}"""
        keep = {k: d[k] for k in ("alt_m", "speed_ms", "course_deg", "hdop", "sats", "fix", "battery_pct", "battery_v",
                                  "temp_c", "snr_db", "rssi_dbm", "hops", "via") if k in d}
        try:
            # A gateway that asked the tag itself (a telemetry request is answered under a key only the tag holds)
            # may say so with "verified": true. Only a gateway holding the write token should be able to.
            r = self.reg.ingest(d.get("pub"), d.get("lat"), d.get("lon"), now=now, name=d.get("name"), role=d.get("role"),
                                verified=d.get("verified") is True, source="telemetry" if d.get("source") == "telemetry" else "api", **keep)
        except Rejected as e:
            return self._reject(str(e))
        self.stats["positions"] += 1
        return r

    def _reject(self, why):
        self.stats["rejected"] += 1
        self.last_reject = (time.time(), why)
        raise Rejected(why)
