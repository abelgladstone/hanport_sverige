"""
main.py — Wires Reader → Parser → Publisher.

Each concern lives in its own module; this file is just the glue.

Usage:
    python main.py --serial /dev/ttyUSB0
    python main.py --file telegrams.log [--loop] [--delay 1.0]
    python main.py --serial /dev/ttyUSB0 --dry-run     # parse only, no MQTT
"""

import argparse
import json
import logging
import signal

import config
from reader    import SerialReader, FileReader
from parser    import DsmrParser, TelegramCRCError, TelegramParseError
from publisher import MqttPublisher, HaMqttPublisher


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="DSMR P1 → MQTT bridge")

    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--serial", metavar="PORT",
                        help="Serial device (e.g. /dev/ttyUSB0)")
    source.add_argument("--file",   metavar="PATH",
                        help="Log file to replay")

    p.add_argument("--baudrate",    type=int,   default=config.SERIAL_BAUDRATE)
    p.add_argument("--loop",        action="store_true",
                   help="Loop the input file forever (file mode only)")
    p.add_argument("--delay",       type=float, default=0.0,
                   help="Seconds between telegrams in file-replay mode")
    p.add_argument("--no-crc",      action="store_true",
                   help="Skip CRC validation (useful for malformed test data)")
    p.add_argument("--dry-run",     action="store_true",
                   help="Parse and print to stdout; do not connect to MQTT")
    p.add_argument("--publish-raw", action="store_true",
                   default=config.MQTT_PUBLISH_RAW,
                   help="Also publish the raw telegram text to p1/raw")
    p.add_argument("--no-ha",       action="store_true",
                   help="Disable HA discovery (overrides config)")

    return p.parse_args()


def build_reader(args: argparse.Namespace):
    if args.serial:
        return SerialReader(
            port=args.serial,
            baudrate=args.baudrate,
            timeout=config.SERIAL_TIMEOUT,
        )
    return FileReader(
        path=args.file,
        loop=args.loop,
        delay=args.delay,
    )


def build_publisher(args: argparse.Namespace) -> MqttPublisher:
    """
    Return a HaMqttPublisher when HA discovery is enabled,
    plain MqttPublisher otherwise. Both share the same interface.
    """
    common = dict(
        host         = config.MQTT_HOST,
        port         = config.MQTT_PORT,
        username     = config.MQTT_USER,
        password     = config.MQTT_PASSWORD,
        client_id    = config.MQTT_CLIENT_ID,
        topic_data   = config.MQTT_TOPIC_DATA,
        topic_raw    = config.MQTT_TOPIC_RAW,
        topic_status = config.MQTT_TOPIC_STATUS,
        qos          = config.MQTT_QOS,
        retain       = config.MQTT_RETAIN,
    )

    use_ha = config.HA_DISCOVERY and not args.no_ha
    if use_ha:
        return HaMqttPublisher(
            **common,
            ha_node_id          = config.HA_NODE_ID,
            ha_discovery_prefix = config.HA_DISCOVERY_PREFIX,
        )
    return MqttPublisher(**common)


def run(args: argparse.Namespace) -> None:
    reader = build_reader(args)
    parser = DsmrParser(validate_crc=not args.no_crc)
    log    = logging.getLogger(__name__)

    _running = True
    def _shutdown(sig, frame):
        nonlocal _running
        log.info("Shutdown signal received")
        _running = False
    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    if args.dry_run:
        _run_dry(reader, parser)
        return

    with build_publisher(args) as publisher:
        for raw_telegram in reader:
            if not _running:
                break

            try:
                data = parser.parse(raw_telegram)
            except TelegramCRCError as exc:
                log.warning("CRC error — skipping telegram: %s", exc)
                continue
            except TelegramParseError as exc:
                log.error("Parse error — skipping telegram: %s", exc)
                continue

            publisher.publish_data(data)

            if args.publish_raw:
                publisher.publish_raw(raw_telegram)

            log.info(
                "Published: P=%.3f kW  P_ret=%.3f kW  T=%s",
                data.get("power_delivered", 0),
                data.get("power_returned",  0),
                data.get("timestamp", "?"),
            )


def _run_dry(reader, parser: DsmrParser) -> None:
    """Parse-only mode: pretty-print JSON to stdout."""
    log = logging.getLogger(__name__)
    for raw_telegram in reader:
        try:
            data = parser.parse(raw_telegram)
            print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        except (TelegramCRCError, TelegramParseError) as exc:
            log.warning("Skipping telegram: %s", exc)


if __name__ == "__main__":
    args = parse_args()
    setup_logging(config.LOG_LEVEL)
    run(args)
