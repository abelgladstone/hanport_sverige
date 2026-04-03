"""
ha_discovery.py — Home Assistant MQTT Discovery payloads.

Publishes one config topic per sensor to:
  homeassistant/sensor/<node_id>/<field_name>/config

HA then auto-creates entities whose state is read from:
  p1/data   (the JSON blob published by publisher.py)

Each sensor uses `value_template` to extract its field from that JSON,
so there is only one live data topic — no per-sensor topics needed.

Call `publish_discovery()` once at startup (and optionally on reconnect).
HA retains the config topics itself; set retain=True to also survive broker
restarts without re-running discovery.

Reference:
  https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Optional

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

# ── Sensor descriptor ─────────────────────────────────────────────────────────

@dataclass
class SensorDef:
    field: str                          # key in the p1/data JSON
    name: str                           # friendly name shown in HA
    device_class: Optional[str]         # HA device_class (or None)
    state_class: Optional[str]          # measurement / total_increasing / total
    unit: Optional[str]                 # unit_of_measurement (or None)
    icon: Optional[str] = None          # mdi:icon override (or None = HA default)
    entity_category: Optional[str] = None  # "diagnostic" for non-primary sensors


# ── Sensor catalogue ──────────────────────────────────────────────────────────
# state_class reference:
#   measurement        — instantaneous, can go up or down   (power, voltage, …)
#   total_increasing   — monotonic counter, resets on rollover (energy meters)
#   total              — cumulative but may decrease (net energy over a period)

SENSORS: list[SensorDef] = [
    # ── Timestamp & identity ──────────────────────────────────────────────────
    SensorDef("timestamp",          "P1 Meter Timestamp",
              device_class="timestamp", state_class=None,  unit=None,
              entity_category="diagnostic"),
    SensorDef("equipment_id",       "P1 Equipment ID",
              device_class=None,        state_class=None,  unit=None,
              entity_category="diagnostic"),
    SensorDef("tariff_indicator",   "P1 Tariff Indicator",
              device_class=None,        state_class="measurement", unit=None,
              icon="mdi:tag-outline",   entity_category="diagnostic"),

    # ── Energy: consumed ──────────────────────────────────────────────────────
    SensorDef("energy_delivered_total",   "Energy Consumed Total",
              device_class="energy",    state_class="total_increasing", unit="kWh",
              icon="mdi:transmission-tower-import"),
    SensorDef("energy_delivered_tariff1", "Energy Consumed Tariff 1",
              device_class="energy",    state_class="total_increasing", unit="kWh"),
    SensorDef("energy_delivered_tariff2", "Energy Consumed Tariff 2",
              device_class="energy",    state_class="total_increasing", unit="kWh"),

    # ── Energy: returned (feed-in) ────────────────────────────────────────────
    SensorDef("energy_returned_total",    "Energy Returned Total",
              device_class="energy",    state_class="total_increasing", unit="kWh",
              icon="mdi:transmission-tower-export"),
    SensorDef("energy_returned_tariff1",  "Energy Returned Tariff 1",
              device_class="energy",    state_class="total_increasing", unit="kWh"),
    SensorDef("energy_returned_tariff2",  "Energy Returned Tariff 2",
              device_class="energy",    state_class="total_increasing", unit="kWh"),

    # ── Active power ──────────────────────────────────────────────────────────
    SensorDef("power_delivered",    "Active Power Consumed",
              device_class="power",    state_class="measurement", unit="kW",
              icon="mdi:flash"),
    SensorDef("power_returned",     "Active Power Returned",
              device_class="power",    state_class="measurement", unit="kW",
              icon="mdi:solar-power"),

    # ── Phase active power ────────────────────────────────────────────────────
    SensorDef("power_delivered_l1", "Active Power Consumed L1",
              device_class="power",    state_class="measurement", unit="kW"),
    SensorDef("power_delivered_l2", "Active Power Consumed L2",
              device_class="power",    state_class="measurement", unit="kW"),
    SensorDef("power_delivered_l3", "Active Power Consumed L3",
              device_class="power",    state_class="measurement", unit="kW"),
    SensorDef("power_returned_l1",  "Active Power Returned L1",
              device_class="power",    state_class="measurement", unit="kW"),
    SensorDef("power_returned_l2",  "Active Power Returned L2",
              device_class="power",    state_class="measurement", unit="kW"),
    SensorDef("power_returned_l3",  "Active Power Returned L3",
              device_class="power",    state_class="measurement", unit="kW"),

    # ── Voltage ───────────────────────────────────────────────────────────────
    SensorDef("voltage_l1",         "Voltage L1",
              device_class="voltage",  state_class="measurement", unit="V"),
    SensorDef("voltage_l2",         "Voltage L2",
              device_class="voltage",  state_class="measurement", unit="V"),
    SensorDef("voltage_l3",         "Voltage L3",
              device_class="voltage",  state_class="measurement", unit="V"),

    # ── Current ───────────────────────────────────────────────────────────────
    SensorDef("current_l1",         "Current L1",
              device_class="current",  state_class="measurement", unit="A"),
    SensorDef("current_l2",         "Current L2",
              device_class="current",  state_class="measurement", unit="A"),
    SensorDef("current_l3",         "Current L3",
              device_class="current",  state_class="measurement", unit="A"),

    # ── Reactive power ────────────────────────────────────────────────────────
    # HA has no "reactive_power" device_class yet; use power + kvar unit.
    # The Energy dashboard won't pick these up, but they'll graph fine.
    SensorDef("reactive_power_delivered",    "Reactive Power Consumed",
              device_class="reactive_power", state_class="measurement", unit="var",
              icon="mdi:sine-wave"),
    SensorDef("reactive_power_returned",     "Reactive Power Returned",
              device_class="reactive_power", state_class="measurement", unit="var",
              icon="mdi:sine-wave"),
    SensorDef("reactive_power_delivered_l1", "Reactive Power Consumed L1",
              device_class="reactive_power", state_class="measurement", unit="var"),
    SensorDef("reactive_power_returned_l1",  "Reactive Power Returned L1",
              device_class="reactive_power", state_class="measurement", unit="var"),
    SensorDef("reactive_power_delivered_l2", "Reactive Power Consumed L2",
              device_class="reactive_power", state_class="measurement", unit="var"),
    SensorDef("reactive_power_returned_l2",  "Reactive Power Returned L2",
              device_class="reactive_power", state_class="measurement", unit="var"),
    SensorDef("reactive_power_delivered_l3", "Reactive Power Consumed L3",
              device_class="reactive_power", state_class="measurement", unit="var"),
    SensorDef("reactive_power_returned_l3",  "Reactive Power Returned L3",
              device_class="reactive_power", state_class="measurement", unit="var"),

    # ── Reactive energy ───────────────────────────────────────────────────────
    SensorDef("reactive_energy_q1q4", "Reactive Energy Q1+Q4",
              device_class="energy",   state_class="total_increasing", unit="kvarh",
              icon="mdi:sine-wave"),
    SensorDef("reactive_energy_q2q3", "Reactive Energy Q2+Q3",
              device_class="energy",   state_class="total_increasing", unit="kvarh",
              icon="mdi:sine-wave"),

    # ── Gas ───────────────────────────────────────────────────────────────────
    SensorDef("gas_delivered",      "Gas Delivered",
              device_class="gas",      state_class="total_increasing", unit="m³",
              icon="mdi:meter-gas"),
    SensorDef("gas_delivered_ch2",  "Gas Delivered (Ch2)",
              device_class="gas",      state_class="total_increasing", unit="m³",
              icon="mdi:meter-gas"),

    # ── Diagnostics: failures & events ───────────────────────────────────────
    SensorDef("power_failures",      "Power Failures",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:lightning-bolt-outline", entity_category="diagnostic"),
    SensorDef("long_power_failures", "Long Power Failures",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:lightning-bolt-outline", entity_category="diagnostic"),
    SensorDef("voltage_sags_l1",    "Voltage Sags L1",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
    SensorDef("voltage_sags_l2",    "Voltage Sags L2",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
    SensorDef("voltage_sags_l3",    "Voltage Sags L3",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
    SensorDef("voltage_swells_l1",  "Voltage Swells L1",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
    SensorDef("voltage_swells_l2",  "Voltage Swells L2",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
    SensorDef("voltage_swells_l3",  "Voltage Swells L3",
              device_class=None,       state_class="total_increasing", unit=None,
              icon="mdi:alert-outline", entity_category="diagnostic"),
]


# ── Discovery payload builder ──────────────────────────────────────────────────

def build_discovery_payload(
    sensor: SensorDef,
    node_id: str,
    state_topic: str,
    availability_topic: str,
) -> dict:
    """
    Build a single HA MQTT discovery config dict for one sensor.

    The `value_template` extracts the field from the flat JSON on state_topic.
    Missing fields render as `unavailable` via `value_template` returning None.
    """
    payload: dict = {
        "name":              sensor.name,
        "unique_id":         f"{node_id}_{sensor.field}",
        "state_topic":       state_topic,
        "value_template":    f"{{{{ value_json.{sensor.field} }}}}",
        "availability": [{
            "topic":   availability_topic,
            "payload_available":   "online",
            "payload_not_available": "offline",
        }],
        "device": {
            "identifiers":    [node_id],
            "name":           "DSMR P1 Meter",
            "model":          "DSMR 5.x",
            "manufacturer":   "P1 Bridge",
        },
    }

    if sensor.device_class:
        payload["device_class"] = sensor.device_class
    if sensor.state_class:
        payload["state_class"] = sensor.state_class
    if sensor.unit:
        payload["unit_of_measurement"] = sensor.unit
    if sensor.icon:
        payload["icon"] = sensor.icon
    if sensor.entity_category:
        payload["entity_category"] = sensor.entity_category

    # kvar values arrive as kvar but HA reactive_power device_class expects var.
    # Scale in the template.
    if sensor.unit == "var":
        payload["unit_of_measurement"] = "var"
        payload["value_template"] = (
            f"{{{{ (value_json.{sensor.field} * 1000) | round(1) }}}}"
        )

    return payload


# ── Publisher ─────────────────────────────────────────────────────────────────

class HaDiscoveryPublisher:
    """
    Publishes HA MQTT discovery configs for every sensor in SENSORS.

    Designed to be called once after the MQTT broker connection is established.
    All config topics are published with retain=True so HA re-reads them after
    a broker or HA restart.
    """

    def __init__(
        self,
        client: mqtt.Client,
        node_id: str          = "varnamo_energy_p1_meter",
        discovery_prefix: str = "homeassistant",
        state_topic: str      = "p1/data",
        availability_topic: str = "p1/status",
        qos: int              = 1,
    ) -> None:
        self.client               = client
        self.node_id              = node_id
        self.discovery_prefix     = discovery_prefix
        self.state_topic          = state_topic
        self.availability_topic   = availability_topic
        self.qos                  = qos

    def publish_discovery(self, sensors: list[SensorDef] = SENSORS) -> int:
        """Publish discovery payloads. Returns count of successfully published."""
        published = 0
        for sensor in sensors:
            config_topic = (
                f"{self.discovery_prefix}/sensor"
                f"/{self.node_id}/{sensor.field}/config"
            )
            payload = build_discovery_payload(
                sensor,
                node_id             = self.node_id,
                state_topic         = self.state_topic,
                availability_topic  = self.availability_topic,
            )
            info = self.client.publish(
                config_topic,
                json.dumps(payload),
                qos    = self.qos,
                retain = True,
            )
            if info.rc == mqtt.MQTT_ERR_SUCCESS:
                published += 1
                logger.debug("Discovery published: %s", config_topic)
            else:
                logger.error("Failed to publish discovery for %s (rc=%d)",
                             sensor.field, info.rc)

        logger.info("HA discovery: %d/%d sensors published", published, len(sensors))
        return published

    def clear_discovery(self, sensors: list[SensorDef] = SENSORS) -> None:
        """
        Remove all discovery entries by publishing empty payloads.
        Causes HA to delete the auto-created entities.
        """
        for sensor in sensors:
            config_topic = (
                f"{self.discovery_prefix}/sensor"
                f"/{self.node_id}/{sensor.field}/config"
            )
            self.client.publish(config_topic, "", qos=self.qos, retain=True)
        logger.info("HA discovery cleared for %d sensors", len(sensors))
