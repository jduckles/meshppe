"""Cayenne LPP: channel byte, type byte, value. Only the types a tag would plausibly send."""
import struct

# type -> (size, kind)
TYPES = {0x00: 1, 0x01: 1, 0x02: 2, 0x65: 2, 0x66: 1, 0x67: 2, 0x68: 1, 0x71: 6, 0x73: 2, 0x74: 2, 0x86: 6, 0x88: 9}


def _s3(v):
    return int(round(v)).to_bytes(3, "big", signed=True)


def encode(gps=None, voltage=None, temp_c=None, digital=None):
    """gps=(lat, lon, alt_m) on channel 1, voltage on channel 2, temperature on channel 3, digital input on 4."""
    out = b""
    if gps:
        lat, lon, alt = gps
        out += bytes([1, 0x88]) + _s3(lat * 1e4) + _s3(lon * 1e4) + _s3((alt or 0) * 100)
    if voltage is not None:
        out += bytes([2, 0x74]) + struct.pack(">H", int(round(voltage * 100)))
    if temp_c is not None:
        out += bytes([3, 0x67]) + struct.pack(">h", int(round(temp_c * 10)))
    if digital is not None:
        out += bytes([4, 0x00, 1 if digital else 0])
    return out


def decode(data: bytes):
    """-> dict of what was understood. Stops at the first type it does not know (it cannot know the length)."""
    out, i = {}, 0
    while i + 2 <= len(data):
        ch, ty = data[i], data[i + 1]
        n = TYPES.get(ty)
        if n is None or i + 2 + n > len(data):
            break
        v = data[i + 2:i + 2 + n]
        i += 2 + n
        if ty == 0x88:
            lat, lon, alt = (int.from_bytes(v[k:k + 3], "big", signed=True) for k in (0, 3, 6))
            out["gps"] = (lat / 1e4, lon / 1e4, alt / 100)
        elif ty == 0x74:
            out["voltage"] = struct.unpack(">H", v)[0] / 100
        elif ty == 0x02:
            out.setdefault("voltage", struct.unpack(">h", v)[0] / 100)
        elif ty == 0x67:
            out["temp_c"] = struct.unpack(">h", v)[0] / 10
        elif ty == 0x00:
            out.setdefault("digital", {})[ch] = bool(v[0])
    return out


def battery_pct(volts):
    """Rough single-cell Li-ion estimate, 3.3 V empty to 4.2 V full."""
    return max(0, min(100, round((volts - 3.3) / 0.9 * 100)))
