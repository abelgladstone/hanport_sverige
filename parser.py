"""
parser.py — Parsing layer.

Converts a raw DSMR telegram string into a typed Python dict (ready for JSON
serialisation). Knows nothing about serial ports or MQTT.

Supported: DSMR 2.2, 4.x, 5.x (Dutch standard).
Extended MSN (Belgian) OBIS codes are also mapped where they don't conflict.

CRC-16 validation is performed before any parsing. Telegrams with a bad CRC
raise `TelegramCRCError`; structurally malformed telegrams raise
`TelegramParseError`.

Usage:
    from parser import DsmrParser, TelegramCRCError, TelegramParseError

    parser = DsmrParser()
    try:
        data = parser.parse(raw_telegram_string)
    except (TelegramCRCError, TelegramParseError) as exc:
        log.warning("Bad telegram: %s", exc)
"""

import re
import logging
from datetime import datetime, timezone, timedelta
from typing import Any

logger = logging.getLogger(__name__)


# ── Exceptions ─────────────────────────────────────────────────────────────────

class TelegramCRCError(ValueError):
    """Raised when the CRC-16 in the telegram does not match the payload."""

class TelegramParseError(ValueError):
    """Raised when the telegram structure is not recognisable."""


# ── CRC-16 ─────────────────────────────────────────────────────────────────────

def _crc16(data: bytes) -> int:
    """CRC-16/ARC as used by DSMR P1."""
    crc = 0x0000
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


# ── OBIS mapping ───────────────────────────────────────────────────────────────
# Each entry: obis_code -> (field_name, unit_or_None, converter_fn)
# Converter receives the matched value string and returns a Python value.

def _kw(v: str) -> float:   return float(v)
def _kwh(v: str) -> float:  return float(v)
def _v(v: str) -> float:    return float(v)
def _a(v: str) -> float:    return float(v)
def _hz(v: str) -> float:   return float(v)
def _int(v: str) -> int:    return int(v)
def _str(v: str) -> str:    return v.strip()

def _ts(v: str) -> str:
    """Convert DSMR timestamp YYMMDDHHmmssX to ISO-8601."""
    # X is W (winter/CET) or S (summer/CEST)
    try:
        naive = datetime.strptime(v[:12], "%y%m%d%H%M%S")
        dst   = v[12:13].upper()
        offset = timedelta(hours=2) if dst == "S" else timedelta(hours=1)
        aware  = naive.replace(tzinfo=timezone(offset))
        return aware.isoformat()
    except (ValueError, IndexError):
        return v  # Return raw if unparseable


OBIS_MAP: dict[str, tuple[str, str | None, Any]] = {
    # ── Identification & metadata ──────────────────────────────────────────
    "0-0:1.0.0":   ("timestamp",                       None,  _ts),
    "0-0:96.1.1":  ("equipment_id",                    None,  _str),
    "0-0:96.14.0": ("tariff_indicator",                None,  _int),

    # ── Electricity: consumed ──────────────────────────────────────────────
    "1-0:1.8.1":   ("energy_delivered_tariff1",        "kWh", _kwh),
    "1-0:1.8.2":   ("energy_delivered_tariff2",        "kWh", _kwh),

    # ── Electricity: produced (feed-in) ───────────────────────────────────
    "1-0:2.8.1":   ("energy_returned_tariff1",         "kWh", _kwh),
    "1-0:2.8.2":   ("energy_returned_tariff2",         "kWh", _kwh),

    # ── Active power ──────────────────────────────────────────────────────
    "1-0:1.7.0":   ("power_delivered",                 "kW",  _kw),
    "1-0:2.7.0":   ("power_returned",                  "kW",  _kw),

    # ── Phase active power ────────────────────────────────────────────────
    "1-0:21.7.0":  ("power_delivered_l1",              "kW",  _kw),
    "1-0:41.7.0":  ("power_delivered_l2",              "kW",  _kw),
    "1-0:61.7.0":  ("power_delivered_l3",              "kW",  _kw),
    "1-0:22.7.0":  ("power_returned_l1",               "kW",  _kw),
    "1-0:42.7.0":  ("power_returned_l2",               "kW",  _kw),
    "1-0:62.7.0":  ("power_returned_l3",               "kW",  _kw),

    # ── Voltage ───────────────────────────────────────────────────────────
    "1-0:32.7.0":  ("voltage_l1",                      "V",   _v),
    "1-0:52.7.0":  ("voltage_l2",                      "V",   _v),
    "1-0:72.7.0":  ("voltage_l3",                      "V",   _v),

    # ── Current ───────────────────────────────────────────────────────────
    "1-0:31.7.0":  ("current_l1",                      "A",   _a),
    "1-0:51.7.0":  ("current_l2",                      "A",   _a),
    "1-0:71.7.0":  ("current_l3",                      "A",   _a),

    # ── Electricity: total (tariff-independent) ──────────────────────────────
    "1-0:1.8.0":   ("energy_delivered_total",          "kWh",  _kwh),
    "1-0:2.8.0":   ("energy_returned_total",           "kWh",  _kwh),

    # ── Reactive power instantaneous (Q1+Q4 delivered, Q2+Q3 returned) ───────
    "1-0:3.7.0":   ("reactive_power_delivered",        "kvar", _kw),
    "1-0:4.7.0":   ("reactive_power_returned",         "kvar", _kw),

    # ── Phase reactive power ───────────────────────────────────────────────────
    "1-0:23.7.0":  ("reactive_power_delivered_l1",     "kvar", _kw),
    "1-0:24.7.0":  ("reactive_power_returned_l1",      "kvar", _kw),
    "1-0:43.7.0":  ("reactive_power_delivered_l2",     "kvar", _kw),
    "1-0:44.7.0":  ("reactive_power_returned_l2",      "kvar", _kw),
    "1-0:63.7.0":  ("reactive_power_delivered_l3",     "kvar", _kw),
    "1-0:64.7.0":  ("reactive_power_returned_l3",      "kvar", _kw),

    # ── Reactive energy (extended meters) ─────────────────────────────────────
    "1-0:3.8.0":   ("reactive_energy_q1q4",            "kvarh", _kwh),
    "1-0:4.8.0":   ("reactive_energy_q2q3",            "kvarh", _kwh),

    # ── Failures & events ────────────────────────────────────────────────
    "0-0:96.7.21": ("power_failures",                  None,  _int),
    "0-0:96.7.9":  ("long_power_failures",             None,  _int),
    "1-0:32.32.0": ("voltage_sags_l1",                 None,  _int),
    "1-0:52.32.0": ("voltage_sags_l2",                 None,  _int),
    "1-0:72.32.0": ("voltage_sags_l3",                 None,  _int),
    "1-0:32.36.0": ("voltage_swells_l1",               None,  _int),
    "1-0:52.36.0": ("voltage_swells_l2",               None,  _int),
    "1-0:72.36.0": ("voltage_swells_l3",               None,  _int),

    # ── MSN / slave meters (e.g. gas) ─────────────────────────────────────
    # channel 0 = electricity, channel 1+ = MSN devices
    "0-1:24.2.1":  ("gas_delivered",                   "m3",  _kwh),  # value in sub-OBIS
    "0-2:24.2.1":  ("gas_delivered_ch2",               "m3",  _kwh),

    # ── Text message ──────────────────────────────────────────────────────
    "0-0:96.13.0": ("text_message",                    None,  _str),
}

# Regex to extract a single OBIS data line:
#   0-0:1.0.0(200314173529W)
#   1-0:1.8.1(001234.567*kWh)
# The value group captures everything inside the LAST parentheses pair on the
# line (some OBIS have multiple value sets; we grab just the primary one).
_OBIS_RE = re.compile(
    r"^(?P<obis>[\d\-:\.]+)\((?P<value>[^)]*)\)"
)

# For MSN / slave meters the gas reading is the SECOND parenthesised group:
#   0-1:24.2.1(200314170000W)(01234.567*m3)
_MSN_RE = re.compile(
    r"^(?P<obis>[\d\-:\.]+)\([^)]*\)\((?P<value>[^)]*)\)"
)

# Strip unit from value: "001234.567*kWh" → "001234.567"
_UNIT_RE = re.compile(r"\*[A-Za-z0-9/]+$")


class DsmrParser:
    """
    Parses a single DSMR telegram string into a dict.

    The returned dict always contains:
      - "header"      : the identification line (e.g. "/ISK5\\...")
      - "crc"         : hex string of the received CRC
      - "parsed_at"   : UTC ISO-8601 timestamp of when parse() was called
      - All recognised OBIS fields (flat, by field name)
      - "unknown_obis": list of OBIS codes seen in the telegram but not mapped
    """

    def __init__(self, validate_crc: bool = True) -> None:
        self.validate_crc = validate_crc

    def parse(self, telegram: str) -> dict[str, Any]:
        lines = telegram.splitlines()

        if not lines or not lines[0].startswith("/"):
            raise TelegramParseError("Telegram does not start with '/'")

        header = lines[0]

        # Split at '!' to separate data block from CRC
        telegram_bytes = telegram.encode("ascii", errors="replace")
        excl_pos = telegram_bytes.rfind(b"!")
        if excl_pos == -1:
            raise TelegramParseError("No '!' found — telegram incomplete")

        data_block   = telegram_bytes[: excl_pos + 1]  # includes the '!'
        crc_string   = telegram_bytes[excl_pos + 1 :].decode().strip()

        if self.validate_crc:
            if len(crc_string) != 4:
                raise TelegramParseError(
                    f"CRC field has unexpected length: {crc_string!r}"
                )
            expected = _crc16(data_block)
            received = int(crc_string, 16)
            if expected != received:
                raise TelegramCRCError(
                    f"CRC mismatch: expected {expected:04X}, got {received:04X}"
                )

        result: dict[str, Any] = {
            "crc":        crc_string,
        }
        unknown: list[str] = []

        for line in lines[1:]:
            line = line.strip()
            if not line or line.startswith("!"):
                continue

            # Try MSN (two parenthesis groups) first
            m = _MSN_RE.match(line)
            if not m:
                m = _OBIS_RE.match(line)
            if not m:
                continue

            obis  = m.group("obis")
            value = _UNIT_RE.sub("", m.group("value")).strip()

            if obis in OBIS_MAP:
                field_name, _unit, converter = OBIS_MAP[obis]
                try:
                    result[field_name] = converter(value)
                except (ValueError, TypeError) as exc:
                    logger.warning("OBIS %s: could not convert %r — %s", obis, value, exc)
            else:
                unknown.append(obis)
        if unknown:
            result["unknown_obis"] = unknown
            logger.debug("Parsed telegram: %d known fields, %d unknown OBIS", len(result) - 4, len(unknown))
        return result
