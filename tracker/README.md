# Operation tracker

Live map and telemetry feeds for MeshCore tags that send their GPS position. A tag is identified by its
**public key**, so any number of tags can be heard, and any valid tag (yours, an amateur's, a SAR volunteer's)
can be **added to an operation**. Nothing is plotted or served until a tag is a member of an operation.

    pip install cryptography numpy pillow           # paho-mqtt only for the MQTT options
    python3 tracker/server.py --sim 3               # three roaming demo tags, then open http://localhost:8780
    python3 tracker/server.py --sim 300 --timelapse 5   # scale check: 300 heard, 3 in the demo operation
    python3 tracker/server.py --mqtt-in localhost:1883  # real tags, heard by the observer firmware
    python3 tracker/test_tracker.py

## Operations

An operation is a named group of tags (`Search Otago Peninsula`, `Night exercise`). The page lists tags heard
with a GPS position but not yet in the operation (names and ages only, no coordinates) with an **Add** button.
A tag that has not been heard yet is added by pasting its full 64-character public key. Members get a label
(`Alex ZL4ABC`) that overrides the name in its advert. Operations are saved to `operations.json`, and can be
closed, which stops serving them.

    POST   /api/ops                          {"name": "..."}
    POST   /api/ops/<op>/members             {"key": "<64 hex, or 8+ hex of a heard tag>", "label": "..."}
    DELETE /api/ops/<op>/members/<key>
    POST   /api/ops/<op>/close | /reopen
    GET    /api/ops   /api/ops/<op>/tags   /api/ops/<op>/heard   /api/ops/<op>/tags/<id>/track
    GET    /api/ops/<op>/stream              server-sent events, one `update` per new report

## Feeds

Each is for one operation (`?op=`, default the first open one) and optionally one tag (`?tag=<id>`).

| URL | Format | Notes |
|-----|--------|-------|
| `/feed/json` | JSON | latest report per tag: position, speed, course, hdop, sats, battery, temperature, snr, hops, via, sos, verified |
| `/feed/geojson` | GeoJSON | points plus track lines, for QGIS, Leaflet, kepler.gl |
| `/feed/gpx` | GPX 1.1 | full tracks, for Garmin and mapping apps |
| `/feed/nmea` | NMEA 0183 | `$GPGGA` and `$GPRMC` per tag |
| `/feed/cot` | Cursor on Target | one `<event>` per line, as a TAK stream carries them |
| `/feed/aprs` | APRS | uncompressed position packets; the callsigns are placeholders |
| `/feed/lpp` | Cayenne LPP | hex per tag: GPS, voltage, temperature, SOS input |
| `/feed/mqtt` | MQTT | topic and payload lines; `--mqtt-out host:port` publishes them live to `meshppe/tags/<id>/position` and `/state` |

## How positions get in

- **Adverts** (`--mqtt-in`, or `POST /api/ingest {"raw": "<hex packet>"}`): a tag that shares its location puts it in
  its advert. The Ed25519 signature is checked against the tag's public key, so nobody can post a position for a key
  they do not hold. `--signature require|warn|off`: `warn` (default) accepts but shows UNVERIFIED, `require` drops.
  Older or repeated adverts are ignored, as a replay would be.
- **Telemetry** (`POST /api/ingest {"pub": "...", "lpp": "<hex>"}`): Cayenne LPP a gateway has already decrypted;
  fills in battery and temperature, and a GPS reading in it becomes an (unsigned) position.
- **Any gateway** (`POST /api/ingest {"pub", "lat", "lon", ...}`): plain JSON, always shown as unverified.

Speed and course are worked out from consecutive fixes when the tag does not send them.

## Map tiles

The page uses **NZ Topo50** from the LINZ Data Service (layer 50767, Web Mercator, CC BY 4.0) once it has a key:
`--linz-key KEY` or `LINZ_KEY`, or paste the key in the box on the map (kept in your browser). Without one it
shows labelled placeholder tiles so the demo still works. `--tiles 'https://.../{z}/{x}/{y}.png'` points it at any
raster source, such as a local tile cache for use without internet.

## Safe to run

It listens on this computer only. `--host 0.0.0.0` is refused unless `--token` is set; with a token, changing
operations and posting data needs `Authorization: Bearer <token>`, while reading feeds does not. Feeds and the map
carry only operation members, but anyone who can reach the server can read those. Add someone's personal tag only
with their agreement, and close the operation when it ends.

## Not yet checked

- Against a real tag: the advert signature byte order follows the field order in the MeshCore docs (key, timestamp,
  app data) and the position fields were read from the same page. Try `--signature warn` first and look for UNVERIFIED.
- Real tags advertise far less often than the simulator reports (and only if sharing location), so expect STALE
  between adverts.
- The LPP channel and type choices (GPS on 1, voltage on 2, temperature on 3) are this demo's convention.
- `--mqtt-in` and `--mqtt-out` have not been run against a broker here; the observer's MQTT reader is the same pattern.
- NZ Topo50 tiles were not loaded here (no key, and the sandbox cannot reach LINZ). Zoom limits come from LINZ's example.
- SOS is a flag an operator sets (button or `POST /api/tags/<id>/sos`); MeshCore has no SOS packet that this reads.
