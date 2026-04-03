"""
test_ha_discovery.py — Validates every HA discovery payload.

Checks that payloads are structurally correct and carry the fields HA requires
for each sensor category, without needing a live broker.
"""

import json
import pytest
from ha_discovery import (
    SENSORS, SensorDef, build_discovery_payload,
    HaDiscoveryPublisher,
)

NODE_ID   = "p1_dsmr"
STATE_TOP = "p1/data"
AVAIL_TOP = "p1/status"


def make_payload(sensor: SensorDef) -> dict:
    return build_discovery_payload(sensor, NODE_ID, STATE_TOP, AVAIL_TOP)


class TestPayloadStructure:
    """Every payload must have the mandatory HA discovery fields."""

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_mandatory_fields(self, sensor):
        p = make_payload(sensor)
        assert "name"           in p
        assert "unique_id"      in p
        assert "state_topic"    in p
        assert "value_template" in p
        assert "availability"   in p
        assert "device"         in p

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_unique_id_contains_node_and_field(self, sensor):
        p = make_payload(sensor)
        assert NODE_ID       in p["unique_id"]
        assert sensor.field  in p["unique_id"]

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_state_topic_correct(self, sensor):
        assert make_payload(sensor)["state_topic"] == STATE_TOP

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_value_template_references_field(self, sensor):
        vt = make_payload(sensor)["value_template"]
        assert sensor.field in vt

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_availability_structure(self, sensor):
        avail = make_payload(sensor)["availability"]
        assert isinstance(avail, list) and len(avail) == 1
        a = avail[0]
        assert a["topic"] == AVAIL_TOP
        assert a["payload_available"]     == "online"
        assert a["payload_not_available"] == "offline"

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_device_block(self, sensor):
        dev = make_payload(sensor)["device"]
        assert NODE_ID in dev["identifiers"]
        assert "name" in dev

    @pytest.mark.parametrize("sensor", SENSORS, ids=lambda s: s.field)
    def test_json_serialisable(self, sensor):
        p = make_payload(sensor)
        dumped = json.dumps(p)
        assert json.loads(dumped) == p


class TestOptionalFields:
    def test_device_class_present_when_set(self):
        s = SensorDef("power_delivered", "X", "power", "measurement", "kW")
        assert make_payload(s)["device_class"] == "power"

    def test_device_class_absent_when_none(self):
        s = SensorDef("tariff_indicator", "X", None, "measurement", None)
        assert "device_class" not in make_payload(s)

    def test_unit_present_when_set(self):
        s = SensorDef("energy_delivered_total", "X", "energy", "total_increasing", "kWh")
        assert make_payload(s)["unit_of_measurement"] == "kWh"

    def test_unit_absent_when_none(self):
        s = SensorDef("equipment_id", "X", None, None, None)
        assert "unit_of_measurement" not in make_payload(s)

    def test_icon_present_when_set(self):
        s = SensorDef("gas_delivered", "X", "gas", "total_increasing", "m³",
                      icon="mdi:meter-gas")
        assert make_payload(s)["icon"] == "mdi:meter-gas"

    def test_entity_category_diagnostic(self):
        s = SensorDef("power_failures", "X", None, "total_increasing", None,
                      entity_category="diagnostic")
        assert make_payload(s)["entity_category"] == "diagnostic"


class TestReactivePowerScaling:
    """kvar values must be scaled ×1000 to var in the value_template."""

    def _reactive_sensors(self):
        return [s for s in SENSORS if s.unit == "var"]

    def test_reactive_sensors_exist(self):
        assert len(self._reactive_sensors()) > 0

    def test_unit_is_var_not_kvar(self):
        for s in self._reactive_sensors():
            p = make_payload(s)
            assert p["unit_of_measurement"] == "var"

    def test_template_multiplies_by_1000(self):
        for s in self._reactive_sensors():
            vt = make_payload(s)["value_template"]
            assert "1000" in vt, f"No ×1000 scaling in {s.field}: {vt}"


class TestNoFieldCollisions:
    def test_all_field_names_unique(self):
        fields = [s.field for s in SENSORS]
        assert len(fields) == len(set(fields)), "Duplicate field names in SENSORS"

    def test_all_unique_ids_unique(self):
        ids = [make_payload(s)["unique_id"] for s in SENSORS]
        assert len(ids) == len(set(ids))


class TestCoverage:
    """Sanity-check that key sensors are present."""

    REQUIRED = [
        "energy_delivered_total",
        "energy_returned_total",
        "power_delivered",
        "power_returned",
        "voltage_l1", "voltage_l2", "voltage_l3",
        "current_l1", "current_l2", "current_l3",
        "power_delivered_l1", "power_delivered_l2", "power_delivered_l3",
        "reactive_power_delivered",
        "reactive_power_delivered_l1",
        "gas_delivered",
        "power_failures",
    ]

    def test_required_sensors_present(self):
        fields = {s.field for s in SENSORS}
        missing = [r for r in self.REQUIRED if r not in fields]
        assert not missing, f"Missing sensors: {missing}"
