"""High-level Controller API.

Wraps `SerialTransport` with one method per protocol command and typed
return values. The data-encoding details live in `protocol.py` and
`decode.py`; this module is the user-facing surface.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Iterator, Optional

from .decode import (
    ConfigBlock,
    TelemetryFrame,
    decode_config,
    decode_telemetry,
    encode_config,
)
from .protocol import Opcode, is_ack, is_nack
from .transport import SerialTransport

log = logging.getLogger(__name__)


class CommandError(RuntimeError):
    """The controller refused the command (NACK) or no response arrived."""


class Controller:
    """High-level FTH MkII controller.

    Open a port, talk to the firmware, close. Designed for use as a context
    manager:

        with Controller(port="/dev/tty.usbserial-XYZ") as fth:
            print(fth.version())
            cfg = fth.read_config()
            fth.write_config(replace(cfg, desired_temperature=920))
            fth.start_drink()
            for sample in fth.telemetry():
                ...
    """

    DEFAULT_RESPONSE_TIMEOUT_S = 1.0

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        response_timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S,
    ) -> None:
        self._transport = SerialTransport(port=port, baudrate=baudrate)
        self._timeout = response_timeout_s

    # --- context manager ---

    def __enter__(self) -> "Controller":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._transport.close()

    @property
    def port(self) -> str:
        return self._transport.port

    @property
    def baudrate(self) -> int:
        return self._transport.baudrate

    # --- low-level helpers ---

    def _exchange(self, payload: bytes, expect_opcode: Optional[bytes] = None) -> bytes:
        """Send a frame and return the first response whose opcode matches.

        Telemetry frames are ignored here (they go to a separate queue).
        Raises CommandError on NACK or timeout.
        """
        self._transport.drain_responses()
        self._transport.send_data(payload)
        deadline = self._timeout
        # Most commands respond in one frame; loop in case a stray status
        # message arrives first.
        attempts = 0
        while attempts < 5:
            resp = self._transport.wait_response(timeout=deadline)
            if resp is None:
                raise CommandError(
                    f"no response to {payload[:1]!r} within {self._timeout}s"
                )
            if expect_opcode and resp[0:1] != expect_opcode:
                attempts += 1
                continue
            if is_nack(resp, payload[0:1]):
                raise CommandError(f"controller NACKed {payload[:1]!r}")
            return resp
        raise CommandError(
            f"no matching response for {payload[:1]!r} after {attempts} frames"
        )

    # --- commands ---

    def version(self) -> str:
        """Query firmware version. Returns the controller's reply string."""
        resp = self._exchange(Opcode.GET_VERSION, expect_opcode=Opcode.GET_VERSION)
        # Reply is 'v' + ASCII version string; decode best-effort.
        return resp[1:].decode("ascii", errors="replace")

    def read_config(self) -> ConfigBlock:
        resp = self._exchange(Opcode.READ_CONFIG, expect_opcode=Opcode.READ_CONFIG)
        return decode_config(resp)

    def write_config(self, cfg: ConfigBlock) -> None:
        """Write a full config block. Persisted to EEPROM by the firmware."""
        payload = encode_config(cfg)
        resp = self._exchange(payload, expect_opcode=Opcode.WRITE_CONFIG)
        if not is_ack(resp, Opcode.WRITE_CONFIG):
            raise CommandError(f"unexpected response to write_config: {resp!r}")

    def update_config(self, **changes: int) -> ConfigBlock:
        """Convenience: read current config, change selected fields, write back."""
        current = self.read_config()
        updated = replace(current, **changes)
        self.write_config(updated)
        return updated

    def start_drink(self) -> None:
        self._ack_command(Opcode.START_DRINK)

    def start_drink_2(self) -> None:
        self._ack_command(Opcode.START_DRINK_2)

    def hot_water(self) -> None:
        self._ack_command(Opcode.HOT_WATER)

    def steam_pump_control(self) -> None:
        self._ack_command(Opcode.STEAM_PUMP_CTRL)

    def steam_power_control(self) -> None:
        self._ack_command(Opcode.STEAM_POWER_CTRL)

    def cold_fill(self) -> None:
        self._ack_command(Opcode.COLD_FILL)

    def short_fill(self) -> None:
        self._ack_command(Opcode.SHORT_FILL)

    def stop(self) -> None:
        self._ack_command(Opcode.STOP)

    def set_pump(self, intensity_per_mille: int) -> None:
        """Run the pump at `intensity_per_mille` (0..1000, 1000 = 100 %)."""
        if not 0 <= intensity_per_mille <= 1000:
            raise ValueError(f"pump intensity {intensity_per_mille} out of range (0..1000)")
        # ASCII hex, big-endian uint16, 4 chars after the 'P' opcode.
        payload = Opcode.SET_PUMP + f"{intensity_per_mille:04X}".encode("ascii")
        resp = self._exchange(payload, expect_opcode=Opcode.SET_PUMP)
        if not is_ack(resp, Opcode.SET_PUMP):
            raise CommandError(f"unexpected response to set_pump: {resp!r}")

    def set_temperature_c(self, temperature_c: int) -> None:
        """Set the target output temperature in whole °C (0..99).

        Volatile — only persisted to EEPROM on the next function run. Use
        `update_config(desired_temperature=...)` for an immediate persisted
        change (in 0.1 °C units).
        """
        if not 0 <= temperature_c <= 99:
            raise ValueError(f"temperature {temperature_c} out of range (0..99 °C)")
        payload = Opcode.SET_TEMP + f"{temperature_c:02d}".encode("ascii")
        resp = self._exchange(payload, expect_opcode=Opcode.SET_TEMP)
        if not is_ack(resp, Opcode.SET_TEMP):
            raise CommandError(f"unexpected response to set_temperature_c: {resp!r}")

    def restart(self) -> None:
        """Soft-restart the controller (also clears error mode). No reply."""
        self._transport.send_data(Opcode.RESTART)

    def factory_reset(self) -> None:
        """Reset every config field to factory defaults. **Destructive.**"""
        self._transport.send_data(Opcode.FACTORY_RESET)

    # --- telemetry ---

    def telemetry(self, timeout: Optional[float] = None) -> Iterator[TelemetryFrame]:
        """Yield decoded `TelemetryFrame`s as they arrive.

        Pass `timeout` (seconds per frame) to stop iterating after a quiet
        period; `None` blocks until the transport closes. Use this when you
        want the stream to end naturally at the end of a function (e.g.
        after a drink completes).
        """
        for payload in self._transport.iter_telemetry(timeout=timeout):
            try:
                yield decode_telemetry(payload)
            except Exception:
                log.warning("failed to decode telemetry payload: %r", payload)

    def poll_telemetry(self, timeout: float = 0.1) -> Optional[TelemetryFrame]:
        """Wait up to `timeout` seconds for one telemetry frame.

        Returns `None` on timeout. Use this for fixed-duration captures
        where the loop terminates on wall-clock time rather than on a quiet
        period in the telemetry stream.
        """
        for payload in self._transport.iter_telemetry(timeout=timeout):
            try:
                return decode_telemetry(payload)
            except Exception:
                log.warning("failed to decode telemetry payload: %r", payload)
                return None
        return None

    # --- internals ---

    def _ack_command(self, opcode: bytes) -> None:
        resp = self._exchange(opcode, expect_opcode=opcode)
        if not is_ack(resp, opcode):
            raise CommandError(f"unexpected response to {opcode!r}: {resp!r}")
