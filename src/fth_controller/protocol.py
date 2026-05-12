"""Wire-format primitives for the FTH Controller 2.0 protocol.

Pure functions only — no I/O. See documentation/spec/protocol-v2-notes.md.
"""

from __future__ import annotations

STX = 0x02
ETX = 0x03
CHECKSUM_SEED = 0x2A
MAX_DATA_LEN = 115


class FrameError(ValueError):
    """Raised when a byte stream cannot be parsed as a valid frame."""


def nibble_to_ascii(nibble: int) -> int:
    n = nibble & 0x0F
    if n < 10:
        return n + 0x30
    return n + 55


def ascii_to_nibble(ch: int) -> int:
    if 0x30 <= ch <= 0x39:
        return ch - 0x30
    if 0x41 <= ch <= 0x46:
        return ch - 55
    if 0x61 <= ch <= 0x66:
        return ch - 87
    raise FrameError(f"not an ASCII hex digit: {ch!r}")


def byte_to_ascii_pair(byte: int) -> bytes:
    return bytes((nibble_to_ascii(byte >> 4), nibble_to_ascii(byte)))


def ascii_pair_to_byte(pair: bytes) -> int:
    if len(pair) != 2:
        raise FrameError(f"expected 2 ASCII chars, got {len(pair)}")
    return (ascii_to_nibble(pair[0]) << 4) | ascii_to_nibble(pair[1])


def checksum(data: bytes, length_high: int, length_low: int) -> int:
    """C# Serial.cs port: seed at '*', XOR data and the two ASCII length nibbles.

    If the byte collides with STX/ETX, remap to '*' so it can travel in-band.
    """
    c = CHECKSUM_SEED
    for b in data:
        c ^= b
    c ^= length_high
    c ^= length_low
    if c in (STX, ETX):
        c = CHECKSUM_SEED
    return c


def encode_frame(data: bytes) -> bytes:
    n = len(data)
    if n == 0:
        raise FrameError("empty data payload not allowed")
    if n > MAX_DATA_LEN:
        raise FrameError(f"data payload too long: {n} > {MAX_DATA_LEN} bytes")
    length_high = nibble_to_ascii(n >> 4)
    length_low = nibble_to_ascii(n)
    chk = checksum(data, length_high, length_low)
    return bytes((STX, length_high, length_low)) + data + bytes((chk, ETX))


def decode_frame(frame: bytes) -> bytes:
    if len(frame) < 5:
        raise FrameError(f"frame too short: {len(frame)} bytes")
    if frame[0] != STX:
        raise FrameError(f"expected STX at offset 0, got 0x{frame[0]:02X}")
    if frame[-1] != ETX:
        raise FrameError(f"expected ETX at offset -1, got 0x{frame[-1]:02X}")

    length_high = frame[1]
    length_low = frame[2]
    declared_n = (ascii_to_nibble(length_high) << 4) | ascii_to_nibble(length_low)

    body = frame[3:-1]
    if len(body) != declared_n + 1:
        raise FrameError(
            f"declared length {declared_n} does not match actual data length "
            f"{len(body) - 1}"
        )
    data = body[:-1]
    received_chk = body[-1]
    expected_chk = checksum(data, length_high, length_low)
    if received_chk != expected_chk:
        raise FrameError(
            f"checksum mismatch: received 0x{received_chk:02X}, "
            f"expected 0x{expected_chk:02X}"
        )
    return data


class Opcode:
    GET_VERSION = b"v"
    READ_CONFIG = b"c"
    WRITE_CONFIG = b"C"
    START_DRINK = b"D"
    START_DRINK_2 = b"H"
    HOT_WATER = b"W"
    STEAM_PUMP_CTRL = b"E"
    STEAM_POWER_CTRL = b"G"
    COLD_FILL = b"F"
    SHORT_FILL = b"f"
    SET_PUMP = b"P"
    SET_TEMP = b"T"
    STOP = b"S"
    RESTART = b"x"
    FACTORY_RESET = b"X"
    TELEMETRY = b"B"


ACK_SUFFIX = b"OK"
NACK_SUFFIX = b"NO"


def is_ack(data: bytes, opcode: bytes) -> bool:
    return len(data) >= 3 and data[0:1] == opcode and data[1:3] == ACK_SUFFIX


def is_nack(data: bytes, opcode: bytes) -> bool:
    return len(data) >= 3 and data[0:1] == opcode and data[1:3] == NACK_SUFFIX
