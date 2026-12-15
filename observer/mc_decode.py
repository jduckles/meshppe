"""Decode MeshCore packets heard over the air (v1 wire format, docs.meshcore.io/packet_format).

    [header][transport codes, 4 bytes, only for route types 0 and 3][path_length][path][payload]
    header      bits 0-1 route type, bits 2-5 payload type, bits 6-7 version
    path_length bits 0-5 hop count, bits 6-7 hash size minus one (1 to 3 bytes per hop)

For a FLOOD packet the path lists the repeaters that have already forwarded it, so its length
is the number of hops it has travelled. For a DIRECT packet the path is the route still to go.
Channel (GRP_TXT) text is encrypted: an observer sees that it happened and which channel
(a one-byte hash of the channel key), never the words, unless it is given the key.
"""
import hashlib

ROUTES = {0: "transport-flood", 1: "flood", 2: "direct", 3: "transport-direct"}
TYPES = {0: "request", 1: "response", 2: "direct text", 3: "ack", 4: "advert", 5: "channel text",
         6: "channel data", 7: "anon request", 8: "path", 9: "trace", 10: "multipart",
         11: "control", 15: "raw"}
# plain names the room will see; keys are the payload types
SHORT = {0: "REQ", 1: "RESP", 2: "DM", 3: "ACK", 4: "ADVERT", 5: "CHANNEL", 6: "CHAN-DATA",
         7: "ANON", 8: "PATH", 9: "TRACE", 10: "MULTI", 11: "CTRL", 15: "RAW"}
ROLES = {1: "companion", 2: "repeater", 3: "room", 4: "sensor"}


class BadPacket(ValueError):
    pass


def decode(raw: bytes) -> dict:
    if len(raw) < 2:
        raise BadPacket("too short")
    h = raw[0]
    route, ptype, ver = h & 3, (h >> 2) & 15, h >> 6
    i = 1
    if route in (0, 3):
        i = 5
    if len(raw) <= i:
        raise BadPacket("no path byte")
    pl = raw[i]
    i += 1
    hops, hs = pl & 63, (pl >> 6) + 1
    if hs > 3:
        raise BadPacket("bad hash size")
    n = hops * hs
    if i + n > len(raw):
        raise BadPacket("path runs past the end")
    path = [raw[i + k * hs: i + (k + 1) * hs].hex().upper() for k in range(hops)]
    payload = raw[i + n:]
    pkt = dict(route=ROUTES[route], flood=route in (0, 1), ptype=ptype, kind=SHORT.get(ptype, "TYPE%d" % ptype),
               version=ver, hops=hops, hash_size=hs, path=path, size=len(raw),
               key=hashlib.sha256(bytes([ptype]) + payload).hexdigest()[:16])
    try:
        pkt.update(_payload(ptype, payload))
    except (IndexError, ValueError):
        pkt["note"] = "payload not understood"
    return pkt


def _payload(ptype, p: bytes) -> dict:
    if ptype == 4 and len(p) >= 101:                      # advert: key 32, time 4, signature 64, app data
        pub, ts, app = p[:32], int.from_bytes(p[32:36], "little"), p[100:]
        out = dict(pub=pub.hex().upper(), advert_time=ts, sig=p[36:100].hex(), app=app.hex())
        if app:
            flags = app[0]
            out["role"] = ROLES.get(flags & 15, "unknown")
            j = 1
            if flags & 0x10 and len(app) >= 9:
                out["lat"] = int.from_bytes(app[1:5], "little", signed=True) / 1e6
                out["lon"] = int.from_bytes(app[5:9], "little", signed=True) / 1e6
            if flags & 0x10:
                j += 8
            if flags & 0x20:
                j += 2
            if flags & 0x40:
                j += 2
            if flags & 0x80:
                out["name"] = app[j:].decode("utf-8", "replace").strip("\x00")
        return out
    if ptype in (5, 6) and len(p) >= 3:                   # channel: 1-byte channel hash, 2-byte MAC, cipher
        return dict(channel=p[0:1].hex().upper(), cipher_len=len(p) - 3)
    if ptype in (0, 1, 2, 7, 8) and len(p) >= 4:             # to/from hashes, MAC, cipher
        return dict(dst=p[0:1].hex().upper(), src=p[1:2].hex().upper(), cipher_len=len(p) - 4)
    if ptype == 3 and len(p) >= 4:
        return dict(ack=p[:4].hex().upper())
    return {}


def build(route, ptype, payload=b"", path=(), hash_size=1, version=0):
    """Make a packet. Used by the simulator and the tests."""
    hdr = (version << 6) | (ptype << 2) | route
    pb = b"".join(bytes.fromhex(x) for x in path)
    out = bytes([hdr])
    if route in (0, 3):
        out += b"\x00\x00\x00\x00"
    return out + bytes([((hash_size - 1) << 6) | len(path)]) + pb + payload


def advert_payload(pub: bytes, name: str, role: int, ts=1700000000, loc=None, sign=None):
    """Advert payload. loc=(lat, lon) adds the location field; sign=callable(message)->64 bytes signs it."""
    flags = role | 0x80 | (0x10 if loc else 0)
    app = bytes([flags])
    if loc:
        app += int(round(loc[0] * 1e6)).to_bytes(4, "little", signed=True) + int(round(loc[1] * 1e6)).to_bytes(4, "little", signed=True)
    app += name.encode()
    tsb = ts.to_bytes(4, "little")
    sig = sign(pub + tsb + app) if sign else bytes(64)
    return pub + tsb + sig + app
