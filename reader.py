"""
reader.py — Input layer.

Yields complete, raw DSMR telegram strings one at a time.
Knows nothing about parsing or MQTT.

A DSMR telegram starts with '/' and ends with '!' followed by a 4-hex CRC
and a CRLF, e.g.:

    /ISK5\\2MT382-1000
    ...
    !AB12\r\n

Two sources are supported:
  • SerialReader   — reads from an FTDI-attached P1 port
  • FileReader     — replays a log file (one or many concatenated telegrams)

Both implement the same iterable protocol so the rest of the pipeline doesn't
care which source is active.
"""

import logging
import time
from pathlib import Path
from typing import Generator, Optional

import serial  # pyserial

logger = logging.getLogger(__name__)

# Telegram framing constants
TELEGRAM_START = ord("/")
TELEGRAM_END   = ord("!")
CRC_LENGTH     = 6   # '!' + 4 hex digits + '\r\n'


def _iter_telegrams_from_lines(
    lines: Generator[bytes, None, None],
    source_name: str,
) -> Generator[str, None, None]:
    """
    Shared framing logic for both serial and file sources.

    Scans a byte-stream line by line, accumulates everything between '/' and
    the CRC trailer, and yields each complete telegram as a decoded string.
    """
    buffer: list[str] = []
    in_telegram = False

    for raw_line in lines:
        try:
            line = raw_line.decode("ascii", errors="replace")
        except Exception:
            continue

        stripped = line.strip()

        if stripped.startswith("/"):
            # Start of a new telegram — discard any incomplete previous one
            if in_telegram and buffer:
                logger.warning("[%s] Incomplete telegram discarded", source_name)
            buffer = [line]
            in_telegram = True

        elif in_telegram:
            buffer.append(line)

            if stripped.startswith("!"):
                # End of telegram reached
                telegram = "".join(buffer)
                logger.debug(
                    "[%s] Telegram received (%d bytes)", source_name, len(telegram)
                )
                yield telegram
                buffer = []
                in_telegram = False

        # Lines outside a telegram frame are silently ignored


class SerialReader:
    """
    Reads DSMR telegrams from a P1 serial port (typically an FTDI adapter).

    DSMR 5.x: 115200 8N1, RTS must be HIGH to enable P1 output.
    DSMR 4.x: 9600 8N1, same RTS requirement.
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        timeout: float = 5.0,
    ) -> None:
        self.port     = port
        self.baudrate = baudrate
        self.timeout  = timeout
        self._serial: Optional[serial.Serial] = None

    def open(self) -> None:
        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            xonxoff=False,
            rtscts=False,
            timeout=self.timeout,
        )
        # Pull RTS high — this enables P1 data output on the meter
        self._serial.setRTS(True)
        logger.info("Serial port %s opened at %d baud", self.port, self.baudrate)

    def close(self) -> None:
        if self._serial and self._serial.is_open:
            self._serial.close()
            logger.info("Serial port %s closed", self.port)

    def __iter__(self) -> Generator[str, None, None]:
        if self._serial is None or not self._serial.is_open:
            self.open()

        def _line_gen() -> Generator[bytes, None, None]:
            assert self._serial is not None
            while True:
                line = self._serial.readline()
                if line:
                    yield line

        yield from _iter_telegrams_from_lines(_line_gen(), self.port)

    def __enter__(self) -> "SerialReader":
        self.open()
        return self

    def __exit__(self, *_) -> None:
        self.close()


class FileReader:
    """
    Replays DSMR telegrams from a plain-text log file.

    Useful for development, unit tests, and offline parsing.
    Set `loop=True` to replay the file indefinitely (simulate live data).
    Set `delay` to throttle replay speed (seconds between telegrams).
    """

    def __init__(
        self,
        path: str | Path,
        loop: bool = False,
        delay: float = 0.0,
    ) -> None:
        self.path  = Path(path)
        self.loop  = loop
        self.delay = delay

    def __iter__(self) -> Generator[str, None, None]:
        while True:
            logger.info("Reading telegrams from %s", self.path)
            with self.path.open("rb") as fh:
                yield from _iter_telegrams_from_lines(
                    (line for line in fh), str(self.path)
                )
            if not self.loop:
                break
            logger.debug("File exhausted — looping")
            if self.delay:
                time.sleep(self.delay)
