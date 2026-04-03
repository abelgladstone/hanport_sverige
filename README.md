# DSMR P1 → MQTT Bridge

Reads Dutch smart meter (DSMR 2.2 / 4.x / 5.x) telegrams from a P1 port via an FTDI USB adapter, parses them into JSON, and publishes to an MQTT broker. Optionally fires Home Assistant MQTT Discovery payloads so all sensors appear automatically as a single HA device.

---

## Architecture

```
Serial / log file
      │
      ▼
  reader.py          yields raw telegram strings
      │
      ▼
  parser.py          parses OBIS codes → typed dict (CRC-16 validated)
      │
      ▼
  publisher.py       publishes JSON to MQTT
  ├── MqttPublisher          plain transport
  └── HaMqttPublisher        + HA discovery on connect
```

Each layer is independent and tested separately. `main.py` is only glue.

---

## Requirements

- Python 3.11+
- FTDI USB–serial adapter wired to the P1 port (RTS pulled high)
- MQTT broker (Mosquitto, or the HA add-on)

```bash
pip install -r requirements.txt
```

---

## Quick start

```bash
# Replay a saved log file (no hardware needed)
python main.py --file telegrams.log --dry-run

# Live from serial port, publish to MQTT with HA discovery
python main.py --serial /dev/ttyUSB0

# Live, plain MQTT only (no HA discovery)
python main.py --serial /dev/ttyUSB0 --no-ha
```

---

## CLI reference

| Flag | Default | Description |
|---|---|---|
| `--serial PORT` | — | Serial device, e.g. `/dev/ttyUSB0` |
| `--file PATH` | — | Replay a telegram log file |
| `--baudrate N` | `115200` | Override baud rate (9600 for DSMR 2.2/4.x) |
| `--loop` | off | Loop the file forever (file mode only) |
| `--delay N` | `0` | Seconds between telegrams in file replay |
| `--no-crc` | off | Skip CRC-16 validation |
| `--dry-run` | off | Parse only, print JSON to stdout, no MQTT |
| `--publish-raw` | off | Also publish raw telegram text to `p1/raw` |
| `--no-ha` | off | Disable HA discovery for this run |

Exactly one of `--serial` or `--file` is required.

---

## Configuration

All settings are read from environment variables. Defaults work for a local Mosquitto broker with no auth.

### Serial

| Variable | Default | Description |
|---|---|---|
| `P1_SERIAL_PORT` | `/dev/ttyUSB0` | Serial device path |
| `P1_BAUDRATE` | `115200` | DSMR 5.x: 115200 · DSMR 2.2/4.x: 9600 |
| `P1_SERIAL_TIMEOUT` | `5` | Read timeout in seconds |

### MQTT

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` | Broker hostname or IP |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_USER` | _(none)_ | Username |
| `MQTT_PASSWORD` | _(none)_ | Password |
| `MQTT_CLIENT_ID` | `p1_dsmr_bridge` | MQTT client identifier |
| `MQTT_QOS` | `1` | QoS level (0, 1, or 2) |
| `MQTT_RETAIN` | `true` | Retain data messages |
| `MQTT_TOPIC_DATA` | `p1/data` | Parsed JSON payload topic |
| `MQTT_TOPIC_RAW` | `p1/raw` | Raw telegram topic |
| `MQTT_TOPIC_STATUS` | `p1/status` | Online/offline LWT topic |
| `MQTT_PUBLISH_RAW` | `false` | Publish raw telegrams |

### Home Assistant discovery

| Variable | Default | Description |
|---|---|---|
| `HA_DISCOVERY` | `true` | Enable MQTT discovery |
| `HA_NODE_ID` | `p1_dsmr` | Node ID used in discovery topics and unique IDs |
| `HA_DISCOVERY_PREFIX` | `homeassistant` | Must match HA's `discovery_prefix` |

---

## MQTT topic layout

```
p1/status                                    "online" / "offline" (LWT, retained)
p1/data                                      JSON payload, one object per telegram
p1/raw                                       Raw telegram text (opt-in)

homeassistant/sensor/p1_dsmr/<field>/config  HA discovery configs (retained)
```

### Example `p1/data` payload

```json
{
  "header": "/ISK5\\2MT382-1000",
  "timestamp": "2024-03-14T17:35:29+01:00",
  "parsed_at": "2024-03-14T16:35:29+00:00",
  "energy_delivered_tariff1": 1234.567,
  "energy_delivered_tariff2": 2345.678,
  "energy_returned_tariff1": 12.34,
  "energy_returned_tariff2": 23.45,
  "power_delivered": 0.412,
  "power_returned": 0.0,
  "power_delivered_l1": 0.142,
  "power_delivered_l2": 0.135,
  "power_delivered_l3": 0.135,
  "voltage_l1": 229.0,
  "voltage_l2": 230.1,
  "voltage_l3": 229.9,
  "current_l1": 1,
  "current_l2": 1,
  "current_l3": 1,
  "reactive_power_delivered": 0.05,
  "gas_delivered": 1234.567,
  "tariff_indicator": 1,
  "power_failures": 3,
  "crc": "32EA",
  "unknown_obis": []
}
```

---

## Home Assistant

Discovery fires automatically on every connect. After the first run you'll find a **DSMR P1 Meter** device under **Settings → Devices & Services → MQTT** with all sensors grouped under it.

For the **Energy dashboard** (Settings → Dashboards → Energy), assign:

- Grid consumption: `Energy Consumed Tariff 1` + `Energy Consumed Tariff 2`
- Grid return: `Energy Returned Tariff 1` + `Energy Returned Tariff 2`
- Gas: `Gas Delivered`

To disable discovery permanently set `HA_DISCOVERY=false`, or pass `--no-ha` for a single run.

---

## Running as a systemd service

```ini
# /etc/systemd/system/p1-dsmr.service
[Unit]
Description=DSMR P1 MQTT Bridge
After=network.target

[Service]
User=p1bridge
WorkingDirectory=/opt/p1_dsmr
ExecStart=/opt/p1_dsmr/venv/bin/python main.py --serial /dev/ttyUSB0
Restart=on-failure
RestartSec=10
Environment=MQTT_HOST=192.168.1.10
Environment=MQTT_USER=p1_bridge
Environment=MQTT_PASSWORD=secret

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now p1-dsmr
```

### Stable device path (udev)

FTDI adapters can enumerate as `/dev/ttyUSB0`, `ttyUSB1`, etc. depending on plug order. Pin it with a udev rule using the adapter's USB IDs (find them with `lsusb`):

```
# /etc/udev/rules.d/99-p1-meter.rules
SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ATTRS{idProduct}=="6001", SYMLINK+="ttyP1"
```

Then use `--serial /dev/ttyP1` in the service file.

---

## Hardware notes

**RTS**: The P1 port uses an open-collector output that requires RTS high to enable data. The bridge calls `setRTS(True)` automatically after opening the port. Most off-the-shelf P1 cables include the pull-up; bare FTDI breakouts may need a 10 kΩ resistor from RTS to the data line.

**Baud rate**: DSMR 5.x runs at 115200. DSMR 2.2 and 4.x run at 9600. Set `P1_BAUDRATE=9600` or pass `--baudrate 9600` for older meters.

**Signal inversion**: Some meters output an inverted signal. If you receive garbled data on a known-good cable, the serial port may need `dsrdtr=True` or you need a cable with a built-in inverter.

---

## Running tests

```bash
python -m pytest test_parser.py test_ha_discovery.py -v
```

`test_parser.py` — CRC validation, OBIS parsing, timestamp conversion, error handling.  
`test_ha_discovery.py` — HA discovery payload structure, unique IDs, reactive power scaling, sensor coverage.

---

## File overview

| File | Purpose |
|---|---|
| `reader.py` | `SerialReader` and `FileReader` — yield raw telegram strings |
| `parser.py` | `DsmrParser` — OBIS map, CRC-16, telegram → dict |
| `publisher.py` | `MqttPublisher` base + `HaMqttPublisher` subclass |
| `ha_discovery.py` | HA discovery payload builder and publisher |
| `config.py` | All settings, overridable via environment variables |
| `main.py` | CLI entrypoint, wires the layers together |
| `test_parser.py` | Parser unit tests |
| `test_ha_discovery.py` | Discovery payload unit tests |