"""
config.py — all tunables in one place.
Override via environment variables or edit directly.
"""

import os

# ── Serial port ────────────────────────────────────────────────────────────────
SERIAL_PORT     = os.getenv("P1_SERIAL_PORT",  "/dev/ttyUSB0")
SERIAL_BAUDRATE = int(os.getenv("P1_BAUDRATE", "115200"))   # DSMR 5.x: 115200
                                                              # DSMR 2.2/4.x: 9600
SERIAL_TIMEOUT  = float(os.getenv("P1_SERIAL_TIMEOUT", "5"))

# ── MQTT ───────────────────────────────────────────────────────────────────────
MQTT_HOST       = os.getenv("MQTT_HOST",     "localhost")
MQTT_PORT       = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER       = os.getenv("MQTT_USER",     None)
MQTT_PASSWORD   = os.getenv("MQTT_PASSWORD", None)
MQTT_CLIENT_ID  = os.getenv("MQTT_CLIENT_ID", "p1_dsmr_bridge")
MQTT_QOS        = int(os.getenv("MQTT_QOS",  "1"))
MQTT_RETAIN     = os.getenv("MQTT_RETAIN", "true").lower() == "true"

MQTT_TOPIC_DATA   = os.getenv("MQTT_TOPIC_DATA",   "p1/data")
MQTT_TOPIC_RAW    = os.getenv("MQTT_TOPIC_RAW",    "p1/raw")
MQTT_TOPIC_STATUS = os.getenv("MQTT_TOPIC_STATUS", "p1/status")
MQTT_PUBLISH_RAW  = os.getenv("MQTT_PUBLISH_RAW", "false").lower() == "true"

# ── Home Assistant MQTT Discovery ─────────────────────────────────────────────
HA_DISCOVERY        = os.getenv("HA_DISCOVERY", "true").lower() == "true"
HA_NODE_ID          = os.getenv("HA_NODE_ID",          "p1_dsmr")
HA_DISCOVERY_PREFIX = os.getenv("HA_DISCOVERY_PREFIX", "homeassistant")

# ── Logging ────────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
