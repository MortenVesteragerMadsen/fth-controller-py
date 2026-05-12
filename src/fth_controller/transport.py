"""Serial transport for the FTH Controller.

Two layers:

- `FrameAssembler` is a pure state machine: feed it raw bytes and a wall-clock
  timestamp, and it yields complete validated frame payloads. The state
  machine matches `Serial.cs:ReadBytes` — STX seeds, ETX validates, more than
  100 ms between bytes discards an in-flight frame.
- `SerialTransport` owns the pyserial port and a background reader thread. It
  routes inbound frames into two queues (telemetry vs everything else) so
  callers can poll for command responses without missing telemetry samples.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator, List, Optional

from .protocol import (
    CHECKSUM_SEED,
    ETX,
    MAX_DATA_LEN,
    STX,
    FrameError,
    ascii_to_nibble,
    checksum,
    encode_frame,
)

log = logging.getLogger(__name__)

INTER_BYTE_TIMEOUT_S = 0.100


@dataclass
class FrameAssembler:
    """Byte-stream → validated frame payload, matching Serial.cs:ReadBytes.

    Independent of any I/O so it can be unit-tested with synthetic streams.
    """

    inter_byte_timeout_s: float = INTER_BYTE_TIMEOUT_S
    _in_frame: bool = False
    _buf: bytearray = field(default_factory=bytearray)
    _last_byte_at: float = 0.0
    invalid_frame_count: int = 0

    def feed(self, data: bytes, now: float) -> List[bytes]:
        """Feed bytes received `now`. Returns any validated payloads as a list.

        Each returned payload is the data part of the frame (after the length
        nibbles and before the checksum byte) — same as what
        `protocol.decode_frame` returns for a complete frame.
        """
        out: List[bytes] = []
        for byte in data:
            if (
                self._buf
                and (now - self._last_byte_at) > self.inter_byte_timeout_s
            ):
                # Inter-byte timeout — drop partial frame.
                self._buf.clear()
                self._in_frame = False
            self._last_byte_at = now

            if byte == STX:
                self._in_frame = True
                self._buf.clear()
                continue
            if byte == ETX and self._in_frame:
                payload = self._consume_etx()
                if payload is not None:
                    out.append(payload)
                self._buf.clear()
                self._in_frame = False
                continue
            if self._in_frame:
                self._buf.append(byte)
                if len(self._buf) > MAX_DATA_LEN + 3:
                    # Length-nibble bytes + data + checksum byte — anything
                    # beyond MAX_DATA_LEN+3 is runaway.
                    self._buf.clear()
                    self._in_frame = False
                    self.invalid_frame_count += 1
            elif self._buf:
                # Stray byte outside a frame — discard.
                self._buf.clear()
        return out

    def _consume_etx(self) -> Optional[bytes]:
        if len(self._buf) < 4:
            # Need at least 2 length nibbles + 1 data byte + 1 checksum.
            self.invalid_frame_count += 1
            return None
        length_high = self._buf[0]
        length_low = self._buf[1]
        try:
            declared_n = (
                ascii_to_nibble(length_high) << 4
            ) | ascii_to_nibble(length_low)
        except FrameError:
            self.invalid_frame_count += 1
            return None
        body = bytes(self._buf[2:])  # data + checksum byte
        if len(body) != declared_n + 1:
            self.invalid_frame_count += 1
            return None
        data = body[:-1]
        received = body[-1]
        if checksum(data, length_high, length_low) != received:
            self.invalid_frame_count += 1
            return None
        return data


# --- SerialTransport: pyserial wrapper ----------------------------------

class SerialTransport:
    """Blocking write, threaded read, two output queues.

    The reader thread pulls bytes from the port, feeds them to a
    `FrameAssembler`, and dispatches each completed frame to either the
    telemetry queue (opcode `'B'`) or the response queue (everything else).
    Errors and unsolicited status frames go to the response queue too —
    callers can filter by opcode.

    Not unit-tested here because it touches real I/O; integration tests will
    use a virtual COM pair (`pty` on macOS/Linux) or hardware.
    """

    def __init__(self, port: str, baudrate: int = 9600, on_error: Optional[Callable[[Exception], None]] = None) -> None:
        # Import pyserial lazily so the rest of the package is usable in
        # environments where the dep is unavailable (tests, docs builds).
        import serial  # type: ignore[import-untyped]

        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            stopbits=serial.STOPBITS_ONE,
            parity=serial.PARITY_NONE,
            timeout=0.05,        # short poll; the reader thread loops
            write_timeout=1.0,
        )
        self._assembler = FrameAssembler()
        self._telemetry_q: "queue.Queue[bytes]" = queue.Queue()
        self._response_q: "queue.Queue[bytes]" = queue.Queue()
        self._stop = threading.Event()
        self._reader_thread = threading.Thread(
            target=self._reader_loop, name="fth-rx", daemon=True
        )
        self._on_error = on_error
        self._reader_thread.start()

    # --- public API ---

    @property
    def port(self) -> str:
        return self._serial.port  # type: ignore[no-any-return]

    @property
    def baudrate(self) -> int:
        return self._serial.baudrate  # type: ignore[no-any-return]

    @property
    def is_open(self) -> bool:
        return bool(self._serial.is_open)

    def send_data(self, data: bytes) -> None:
        """Encode `data` as a frame and write it to the port."""
        frame = encode_frame(data)
        self._serial.write(frame)
        self._serial.flush()

    def wait_response(self, timeout: float = 1.0) -> Optional[bytes]:
        """Wait up to `timeout` seconds for a non-telemetry frame; return its data."""
        try:
            return self._response_q.get(timeout=timeout)
        except queue.Empty:
            return None

    def iter_telemetry(self, timeout: Optional[float] = None) -> Iterator[bytes]:
        """Yield telemetry frame payloads as they arrive.

        Blocks up to `timeout` seconds per frame (None = block forever).
        Stops cleanly when the transport is closed.
        """
        while not self._stop.is_set():
            try:
                yield self._telemetry_q.get(timeout=timeout if timeout is not None else 0.1)
            except queue.Empty:
                if timeout is not None:
                    return

    def drain_responses(self) -> int:
        """Discard any queued responses. Returns the number dropped."""
        dropped = 0
        while True:
            try:
                self._response_q.get_nowait()
                dropped += 1
            except queue.Empty:
                return dropped

    def poll_response(self) -> Optional[bytes]:
        """Pop one queued non-telemetry frame, or return None if none waiting.

        Useful for surfacing unsolicited status frames (e.g. 'S' function-
        status messages per Instruction set v9.pdf page 10) during a capture
        loop without blocking.
        """
        try:
            return self._response_q.get_nowait()
        except queue.Empty:
            return None

    @property
    def invalid_frame_count(self) -> int:
        """How many frames the assembler has rejected (bad checksum, bad length…)."""
        return self._assembler.invalid_frame_count

    def close(self) -> None:
        self._stop.set()
        self._reader_thread.join(timeout=1.0)
        if self._serial.is_open:
            self._serial.close()

    def __enter__(self) -> "SerialTransport":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- internals ---

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                chunk = self._serial.read(64)
                if not chunk:
                    continue
                now = time.monotonic()
                for payload in self._assembler.feed(chunk, now):
                    if payload[0:1] == b"B":
                        self._telemetry_q.put(payload)
                    else:
                        self._response_q.put(payload)
        except Exception as e:  # pragma: no cover — only triggered by I/O errors
            log.exception("fth-rx thread died: %s", e)
            if self._on_error:
                self._on_error(e)
