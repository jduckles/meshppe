"""Run: python3 tracker/test_poller.py   (needs `pip install meshcore` for the library cross-checks; skips them if absent)"""
import asyncio
import io
import json
import os
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lpp  # noqa: E402
import poll_telemetry as pt  # noqa: E402

try:
    import meshcore
    from meshcore.parsing import lpp_parse_readings
except ImportError:
    meshcore = None

K1, K2, K3 = "a1" * 32, "b2" * 32, "a1" + "c3" * 31
CONTACTS = {K1: dict(public_key=K1, adv_name="Tag 1", out_path_len=1), K2: dict(public_key=K2, adv_name="Tag 2", out_path_len=-1),
            K3: dict(public_key=K3, adv_name="Tag 3", out_path_len=0)}
GPS = [{"channel": 1, "type": "gps", "value": {"latitude": -45.8742, "longitude": 170.5036, "altitude": 25.5}},
       {"channel": 2, "type": "voltage", "value": 3.95}, {"channel": 3, "type": "temperature", "value": 11.2}]


def test_pick_by_name_and_key_prefix():
    got, err = pt.pick(CONTACTS, ["tag 1", "b2b2b2"])
    assert [c["adv_name"] for c in got] == ["Tag 1", "Tag 2"] and not err
    got, err = pt.pick(CONTACTS, ["Nobody", "a1a1a1"])
    assert "not a contact" in err[0] and len(got) == 1 and got[0]["adv_name"] == "Tag 1"
    got, err = pt.pick(CONTACTS, ["a1"])                     # too short to be a prefix
    assert err and not got
    CONTACTS_AMBIG = {K1: CONTACTS[K1], K3: dict(CONTACTS[K3], public_key="a1a1a1" + "00" * 29)}
    got, err = pt.pick(CONTACTS_AMBIG, ["a1a1a1"])
    assert "matches 2" in err[0]


def test_summarise_and_describe():
    s = pt.summarise(GPS)
    assert s["gps"] == (-45.8742, 170.5036, 25.5) and s["voltage"] == 3.95 and s["temp_c"] == 11.2
    line = pt.describe("Tag 1", {"ok": True, "summary": s, "path_len": 1, "rtt_s": 7.3})
    assert "GPS -45.87420, 170.50360" in line and "1 hop" in line and "3.95 V" in line
    assert "no GPS" in pt.describe("T", {"ok": True, "summary": pt.summarise([GPS[1]]), "path_len": -1, "rtt_s": 1}) 
    assert "NO REPLY" in pt.describe("T", {"ok": False, "rtt_s": 30})


def test_library_decodes_our_lpp_the_same_way():
    if not meshcore:
        return
    readings, rest = lpp_parse_readings(lpp.encode(gps=(-45.8742, 170.5036, 25.5), voltage=3.95, temp_c=11.2))
    assert not rest and readings == GPS


class FakeCommands:
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    async def req_telemetry_sync(self, contact, timeout=0, min_timeout=0):
        self.calls.append(contact["adv_name"])
        r = self.replies[contact["adv_name"]]
        if isinstance(r, Exception):
            raise r
        await asyncio.sleep(0.01)
        return r


def args(**kw):
    d = dict(gap=0, timeout=0, tracker=None, token=None)
    d.update(kw)
    return SimpleNamespace(**d)


def test_one_round_with_a_reply_a_silence_and_a_radio_error():
    mc = SimpleNamespace(commands=FakeCommands({"Tag 1": GPS, "Tag 2": None, "Tag 3": RuntimeError("serial dropped")}))
    st, out = pt.Stats(), io.StringIO()
    tmp = tempfile.NamedTemporaryFile("w+", suffix=".jsonl", delete=False)
    targets, _ = pt.pick(CONTACTS, ["Tag 1", "Tag 2", "Tag 3"])
    real = sys.stdout
    sys.stdout = out
    try:
        asyncio.run(pt.cycle(mc, targets, args(), st, tmp))
    finally:
        sys.stdout = real
    tmp.close()
    text = out.getvalue()
    assert "GPS -45.87420" in text and text.count("NO REPLY") == 2 and "RuntimeError: serial dropped" in text
    rows = [json.loads(x) for x in open(tmp.name)]
    assert [r["ok"] for r in rows] == [True, False, False] and rows[0]["summary"]["voltage"] == 3.95
    assert st.rows["Tag 1"]["ok"] == 1 and st.rows["Tag 2"]["ok"] == 0
    assert "Tag 2" in st.table() and "100%" in st.table()
    assert mc.commands.calls == ["Tag 1", "Tag 2", "Tag 3"]


def test_replies_reach_a_running_tracker():
    import test_tracker as tt
    reg, ing, srv, base = tt._server()
    try:
        oid = reg.create_op("poll")["id"]
        reg.add_member(oid, K1, "Tag 1")
        res = {"ok": True, "pub": K1.upper(), "name": "Tag 1", "summary": pt.summarise(GPS)}
        try:
            pt.post_to_tracker(base, None, res)
            assert False, "tracker was started with a token, so this should be refused"
        except Exception as e:
            assert "401" in str(e)
        pt.post_to_tracker(base, "s3cret", res)
        r = reg.latest(oid)[0]
        assert r["lat"] == -45.8742 and r["battery_v"] == 3.95 and r["temp_c"] == 11.2 and r["verified"] and r["source"] == "telemetry"
        pt.post_to_tracker(base, "s3cret", dict(res, summary=pt.summarise([GPS[1]])))   # no GPS: nothing sent
        assert len(reg.tags[K1.upper()]["reports"]) == 1
    finally:
        srv.shutdown()


def test_main_loop_with_a_fake_radio():
    if not meshcore:
        return
    from meshcore import MeshCore, EventType
    subs = []

    class FakeMC:
        contacts = CONTACTS
        self_info = {"name": "USB node"}
        commands = FakeCommands({"Tag 1": GPS, "Tag 2": None, "Tag 3": GPS})

        def subscribe(self, ev, cb):
            subs.append(ev)

        async def ensure_contacts(self):
            return True

        async def disconnect(self):
            pass

    async def fake_create(port, baud=115200, **kw):
        return FakeMC()
    orig, MeshCore.create_serial = MeshCore.create_serial, staticmethod(fake_create)
    out, real = io.StringIO(), sys.stdout
    sys.stdout = out
    try:
        a = SimpleNamespace(port="x", baud=115200, list=False, nodes=["Tag 1", "Tag 2"], every=20, gap=3, timeout=0, once=True, count=0,
                            rxlog=True, jsonl=None, tracker=None, token=None)
        t0 = time.time()
        asyncio.run(pt.amain(a))
        a.list, a.nodes = True, []
        asyncio.run(pt.amain(a))
    finally:
        sys.stdout = real
        MeshCore.create_serial = orig
    text = out.getvalue()
    assert "polling Tag 1, Tag 2" in text and "GPS -45.87420" in text and "NO REPLY" in text and "median s" in text
    assert "Tag 3" in text and "type" in text                       # --list shows every contact
    assert EventType.RX_LOG_DATA in subs and EventType.PUSHED_TELEMETRY in subs
    assert time.time() - t0 > 3                                      # the 3 s gap between nodes was honoured


def test_refuses_to_hammer_the_air():
    if not meshcore:
        return
    from meshcore import MeshCore

    class M:
        contacts = CONTACTS
        self_info = {}

        def subscribe(self, *a):
            pass

        async def ensure_contacts(self):
            pass

        async def disconnect(self):
            pass

    async def fake_create(port, baud=115200, **kw):
        return M()
    orig, MeshCore.create_serial = MeshCore.create_serial, staticmethod(fake_create)
    try:
        a = SimpleNamespace(port="x", baud=1, list=False, nodes=["Tag 1"], every=5, gap=1, timeout=0, once=True, count=0, rxlog=False, jsonl=None, tracker=None, token=None)
        try:
            asyncio.run(pt.amain(a))
            assert False
        except SystemExit as e:
            assert "airtime" in str(e)
    finally:
        MeshCore.create_serial = orig


def test_rx_line_decodes_a_heard_packet():
    sys.path.insert(0, os.path.join(HERE, "..", "observer"))
    import mc_decode
    raw = mc_decode.build(1, 1, bytes([0x11, 0x22, 0x9A, 0xBC]) + b"\0" * 8, ["A1"])
    line = pt.rx_line({"payload": raw.hex(), "snr": 7.5})
    assert line and "hops=1" in line and "A1" in line and "snr=7.5" in line
    assert pt.rx_line({"payload": "zz"}) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
