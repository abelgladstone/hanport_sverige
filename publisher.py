"""
publisher.py — MQTT relay layer.

Class hierarchy:

    MqttPublisher          — pure transport: connect, publish_data, publish_raw
        └── HaMqttPublisher — adds HA MQTT discovery on connect/reconnect

Usage:
    # Plain MQTT (no HA discovery)
    with MqttPublisher(host="192.168.1.10") as pub:
        pub.publish_data(parsed_dict)

    # With HA auto-discovery
    with HaMqttPublisher(host="192.168.1.10") as pub:
        pub.publish_data(parsed_dict)
"""

import json
import logging
import time
from typing import Any, Optional

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

_BACKOFF_BASE   = 2    # seconds
_BACKOFF_MAX    = 60
_BACKOFF_FACTOR = 2


# ── Base publisher ─────────────────────────────────────────────────────────────

class MqttPublisher:
    """
    Pure MQTT transport. Knows nothing about HA or DSMR.

    Handles connection, LWT, and QoS publishing.
    Subclasses can hook into _on_connected() which is called after every
    successful (re)connect, before any data is published.
    """

    def __init__(
        self,
        host: str,
        port: int = 1883,
        username: Optional[str] = None,
        password: Optional[str] = None,
        client_id: str = "p1_dsmr_bridge",
        topic_data: str = "p1/data",
        topic_raw: str = "p1/raw",
        topic_status: str = "p1/status",
        qos: int = 1,
        retain: bool = True,
    ) -> None:
        self.host         = host
        self.port         = port
        self.topic_data   = topic_data
        self.topic_raw    = topic_raw
        self.topic_status = topic_status
        self.qos          = qos
        self.retain       = retain

        self._client = mqtt.Client(client_id=client_id, clean_session=True)
        self._connected = False
        self._backoff   = _BACKOFF_BASE

        if username:
            self._client.username_pw_set(username, password)

        self._client.will_set(
            topic_status, payload="offline", qos=qos, retain=True
        )
        self._client.on_connect    = self.__on_connect
        self._client.on_disconnect = self.__on_disconnect

    # ── Connection management ──────────────────────────────────────────────────

    def connect(self) -> None:
        logger.info("Connecting to MQTT broker %s:%d", self.host, self.port)
        self._client.connect(self.host, self.port, keepalive=60)
        self._client.loop_start()

    def disconnect(self) -> None:
        self._client.publish(self.topic_status, "offline", qos=self.qos, retain=True)
        self._client.loop_stop()
        self._client.disconnect()
        logger.info("Disconnected from MQTT broker")

    # ── Internal paho callbacks (name-mangled to stay out of subclass namespace)

    def __on_connect(self, client, userdata, flags, rc) -> None:
        if rc == 0:
            self._connected = True
            self._backoff   = _BACKOFF_BASE
            logger.info("MQTT connected")
            client.publish(self.topic_status, "online", qos=self.qos, retain=True)
            self._on_connected(client)          # extension point for subclasses
        else:
            logger.error("MQTT connection refused, rc=%d", rc)

    def __on_disconnect(self, client, userdata, rc) -> None:
        self._connected = False
        if rc != 0:
            logger.warning("Unexpected MQTT disconnect (rc=%d) — will reconnect", rc)

    # ── Extension point ────────────────────────────────────────────────────────

    def _on_connected(self, client: mqtt.Client) -> None:
        """Called after every successful connect/reconnect. Override in subclasses."""

    # ── Publishing ────────────────────────────────────────────────────────────

    def _wait_for_connection(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while not self._connected:
            if time.monotonic() > deadline:
                logger.error("Timed out waiting for MQTT connection")
                return False
            time.sleep(0.1)
        return True

    def publish_data(self, data: dict[str, Any]) -> bool:
        """Serialise `data` to JSON and publish to the data topic."""
        if not self._wait_for_connection():
            return False
        payload = json.dumps(data, ensure_ascii=False, default=str)
        info = self._client.publish(
            self.topic_data, payload, qos=self.qos, retain=self.retain
        )
        info.wait_for_publish()
        logger.debug("Published %d bytes to %s", len(payload), self.topic_data)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def publish_raw(self, telegram: str) -> bool:
        """Publish the raw telegram string (plain text) to the raw topic."""
        if not self._wait_for_connection():
            return False
        info = self._client.publish(
            self.topic_raw, telegram, qos=self.qos, retain=self.retain
        )
        info.wait_for_publish()
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    # ── Context manager ────────────────────────────────────────────────────────

    def __enter__(self) -> "MqttPublisher":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()


# ── HA-aware subclass ──────────────────────────────────────────────────────────

class HaMqttPublisher(MqttPublisher):
    """
    Extends MqttPublisher with Home Assistant MQTT Discovery.

    On every (re)connect, publishes discovery config payloads so HA
    automatically creates and updates all sensor entities.
    """

    def __init__(
        self,
        *args,
        ha_node_id: str = "p1_dsmr",
        ha_discovery_prefix: str = "homeassistant",
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._ha_node_id = ha_node_id
        self._ha_prefix  = ha_discovery_prefix

    def _on_connected(self, client: mqtt.Client) -> None:
        from ha_discovery import HaDiscoveryPublisher
        disc = HaDiscoveryPublisher(
            client,
            node_id             = self._ha_node_id,
            discovery_prefix    = self._ha_prefix,
            state_topic         = self.topic_data,
            availability_topic  = self.topic_status,
            qos                 = self.qos,
        )
        disc.publish_discovery()
