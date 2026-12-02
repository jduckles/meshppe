# Observer

A listen-only view of the local mesh for the fun night. It decodes MeshCore packet headers itself
(`mc_decode.py`), groups the several copies of one message, and serves a big-screen page showing who
spoke, what kind of message it was, which repeaters it crossed, and how strong the signal was.
It cannot read channel or direct message text, which is encrypted.

Each message row shows every route its copies took as a chain (`someone → Repeater 1 → Repeater 2 → Observer`,
with arrival offsets). The map draws the links that traffic has revealed, thicker with use, and animates a dot
hopping along each chain. "Busiest routes" ranks the repeater chains seen. Direct packets show the route
still to go, as a dashed "planned" chain.

    python3 observer/observer.py --sim                       # practise with made-up traffic
    python3 observer/observer.py --mqtt localhost:1883       # observer firmware -> local Mosquitto (pip install paho-mqtt)
    python3 observer/observer.py --serial /dev/ttyUSB0       # USB companion radio RF log (pip install meshcore)
    python3 observer/observer.py --sim --name A1="Repeater 1"   # label a repeater it has not heard say hello

Then open http://localhost:8765. Tests: `python3 observer/test_decode.py`.

## Local MQTT broker

`mosquitto.conf`:

    listener 1883
    allow_anonymous true

`docker-compose.yml`:

    services:
      mosquitto:
        image: eclipse-mosquitto:2
        user: "1000:1000"
        restart: unless-stopped
        ports: ["1883:1883"]
        volumes: ["./mosquitto.conf:/mosquitto/config/mosquitto.conf:ro"]

This is open access, so keep it on a private network. Point the observer firmware at the laptop's LAN
address, not `localhost`.

## Status

The simulator, packet decoder and the live `--mqtt` input (against a real Mosquitto) have run;
`--serial` has only been tried against a mock. Packet layouts follow docs.meshcore.io/packet_format and
may differ between firmware versions.
