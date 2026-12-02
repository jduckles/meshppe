#!/usr/bin/env python3
"""Checks for the packet decoder and the message grouping. Run: python3 observer/test_decode.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mc_decode as m
import observer


def test_advert_with_one_relay():
    pub = bytes.fromhex("A1") + bytes(31)
    p = m.decode(m.build(1, 4, m.advert_payload(pub, "Repeater 1", 2), ["B2"]))
    assert (p["kind"], p["hops"], p["path"], p["name"], p["role"]) == ("ADVERT", 1, ["B2"], "Repeater 1", "repeater")
    assert p["pub"].startswith("A1")


def test_channel_flood_and_direct():
    p = m.decode(m.build(1, 5, b"\x5c\x12\x34" + b"x" * 20, ["A1", "B2"]))
    assert p["kind"] == "CHANNEL" and p["channel"] == "5C" and p["hops"] == 2 and p["flood"]
    p = m.decode(m.build(2, 2, b"\x07\x09\x56\x78abc", ["07"]))
    assert not p["flood"] and p["src"] == "09" and p["dst"] == "07"


def test_two_byte_hashes_and_transport_codes():
    p = m.decode(m.build(0, 5, b"\x01\x00\x00zz", ["AABB", "CCDD"], hash_size=2))
    assert p["path"] == ["AABB", "CCDD"] and p["hash_size"] == 2
    raw = bytes([0x15, 0x45]) + bytes(10) + b"\x01\x02\x03"        # 0x45: five hops of two bytes
    assert m.decode(raw)["hops"] == 5


def test_bad_packets_are_rejected():
    for bad in (b"", b"\x15", bytes([0x15, 0xC1]) + b"\0" * 5, bytes([0x15, 0x05]) + b"\0" * 2):
        try:
            m.decode(bad)
        except m.BadPacket:
            continue
        raise AssertionError("accepted a bad packet: %r" % bad)


def test_copies_of_one_message_share_a_key():
    body = b"\x5c\x12\x34" + b"y" * 9
    keys = {m.decode(m.build(1, 5, body, via))["key"] for via in ([], ["A1"], ["A1", "B2"])}
    assert len(keys) == 1


def test_state_accepts_string_signal():
    st = observer.State({})
    st.add(m.build(1, 5, b"\x5c\x12\x34" + b"z" * 9, []), snr="7.0", rssi=-95)
    assert st.rx[-1]["snr"] == 7.0


def test_path_packet_has_src_dst():
    raw = m.build(1, 8, bytes([0x11, 0x22, 0x9a, 0xbc, 0x00, 0x02, 0, 0, 0, 0]), [])
    d = m.decode(raw)
    assert d["dst"] == "11" and d["src"] == "22", d


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
