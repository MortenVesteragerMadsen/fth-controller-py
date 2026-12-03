"""Decoders for the controller's bulk telemetry (`'B'`) and config readback
(`'c'`) frames, plus the encoder for config writes (`'C'`).

Inputs to the decoders are the **data payload** of a frame (i.e. what
`protocol.decode_frame` returns — STX/LEN/CHECKSUM/ETX already stripped).

See documentation/spec/telemetry-fields.md and config-fields.md.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import List, Optional

from .protocol import FrameError, ascii_to_nibble, byte_to_ascii_pair


# --- Telemetry ---

TELEMETRY_OPCODE = b"B"
TELEMETRY_FIELD_COUNT = 10
TELEMETRY_PAYLOAD_LEN = 1 + TELEMETRY_FIELD_COUNT * 4  # opcode + 10×4 ASCII hex chars = 41


@dataclass(frozen=True)
class TelemetryFrame:
    """A single 10-field bulk telemetry record from the controller.

    Units mirror what the firmware emits — see telemetry-fields.md. Two
    fields (`e_fast` and `steel_current`) have ambiguous units in the
    datasheet; they are exposed as raw uint16 here and labelled in
    documentation/spec/telemetry-fields.md.
    """

    pump_intensity: int          # field 0: 0.1 %  (1000 = 100 %)
    desired_volume_ml: int       # field 1: mL
    volume_dosed_ml: int         # field 2: mL
    desired_temperature: int     # field 3: 0.1 °C (1000 = 100 °C)
    output_temperature: int      # field 4: 0.1 °C
    e_fast_raw: int              # field 5: raw u16 (scaling per datasheet ≈ 4.8 mV/LSB)
    steel_current_raw: int       # field 6: raw u16 (datasheet labels mixed)
    mains_current_ma: int        # field 7: mA
    mains_voltage_v: int         # field 8: Vac (RMS, integer)
    mains_power_w: int           # field 9: W

    @property
    def pump_intensity_pct(self) -> float:
        return self.pump_intensity / 10.0

    @property
    def desired_temperature_c(self) -> float:
        return self.desired_temperature / 10.0

    @property
    def output_temperature_c(self) -> float:
        return self.output_temperature / 10.0


def _decode_uint16_byteswapped(payload: bytes, offset: int) -> int:
    """Decode a 4-ASCII-hex-char uint16 in low-byte-first order.

    Layout: payload[offset..offset+3] = (lo_hi_nib, lo_lo_nib, hi_hi_nib, hi_lo_nib)
    Result = (hi_byte << 8) | lo_byte.
    """
    lo = (ascii_to_nibble(payload[offset]) << 4) | ascii_to_nibble(payload[offset + 1])
    hi = (ascii_to_nibble(payload[offset + 2]) << 4) | ascii_to_nibble(payload[offset + 3])
    return (hi << 8) | lo


def _decode_uint16_big_endian(payload: bytes, offset: int) -> int:
    """Decode a 4-ASCII-hex-char uint16 in straight high-nibble-first order.

    Layout: payload[offset..offset+3] = (hi_hi_nib, hi_lo_nib, lo_hi_nib, lo_lo_nib)
    Result = (hi_byte << 8) | lo_byte.
    """
    return (
        (ascii_to_nibble(payload[offset]) << 12)
        | (ascii_to_nibble(payload[offset + 1]) << 8)
        | (ascii_to_nibble(payload[offset + 2]) << 4)
        | ascii_to_nibble(payload[offset + 3])
    )


def _decode_uint8(payload: bytes, offset: int) -> int:
    return (ascii_to_nibble(payload[offset]) << 4) | ascii_to_nibble(payload[offset + 1])


def decode_telemetry(data: bytes) -> TelemetryFrame:
    """Decode a 'B' bulk telemetry data payload (41 bytes)."""
    if len(data) != TELEMETRY_PAYLOAD_LEN:
        raise FrameError(
            f"telemetry payload length {len(data)} != {TELEMETRY_PAYLOAD_LEN}"
        )
    if data[0:1] != TELEMETRY_OPCODE:
        raise FrameError(f"expected telemetry opcode 'B', got {data[0:1]!r}")
    values = [
        _decode_uint16_byteswapped(data, 1 + i * 4) for i in range(TELEMETRY_FIELD_COUNT)
    ]
    return TelemetryFrame(*values)


# --- Config ---

CONFIG_READ_OPCODE = b"c"
CONFIG_WRITE_OPCODE = b"C"
CONFIG_FIELD_COUNT = 23

# Read payload: 'c' + 58 chars of field data = 59 bytes
CONFIG_READ_PAYLOAD_LEN = 59

# Write payload: 'C' + 1 byte WriteAll flag + 58 chars of field data = 60 bytes
# (matches the worked example in Instruction set v9.pdf page 4, length = 0x3C = 60)
CONFIG_WRITE_PAYLOAD_LEN = 60
WRITE_ALL_FLAG = 0x42  # 'B' — what the Windows eval SW emits


@dataclass
class ConfigBlock:
    """The 23 config fields. Names mirror the column order in
    Instruction set v9.pdf page 5 and ConfigList[i] in FTH_Controller_main.cs.
    """

    config_byte_1: int           # 0:  u8 bitfield
    pump_intensity: int          # 1:  u16, 0.1 %
    desired_volume_ml: int       # 2:  u16, mL
    desired_temperature: int     # 3:  u16, 0.1 °C
    input_temperature: int       # 4:  u16, 0.1 °C
    p_gain: int                  # 5:  u8, 100 = 1.0
    i_gain: int                  # 6:  u8, 100 = 0.1
    d_gain: int                  # 7:  u8, 100 = 1.0
    flow_meter_pulses: int       # 8:  u8, pulses/mL, see flow_meter_pulses_per_ml (PDF: "Delta time")
    epsilon_i: int               # 9:  u8
    lower_pump_limit: int        # 10: u16, 0.1 %
    flags: int                   # 11: u8 bitfield
    steam_temperature_c: int     # 12: u8, °C
    frequency: int               # 13: u8, mains Hz (read-only)
    steam_timer: int             # 14: u8, ×10 s
    power: int                   # 15: u8, % (0..100)
    p_gain_2: int                # 16: u8
    i_gain_2: int                # 17: u8
    d_gain_2: int                # 18: u8
    pump_pulse_time: int         # 19: u8, ×10 ms
    e_fast_limit: int            # 20: u8, ×10
    drink_2_pump_intensity: int  # 21: u8
    pump_intensity_2: int        # 22: u16, 0.1 %

    @property
    def pump_intensity_pct(self) -> float:
        return self.pump_intensity / 10.0

    @property
    def desired_temperature_c(self) -> float:
        return self.desired_temperature / 10.0

    @property
    def flow_meter_pulses_per_ml(self) -> float:
        return decode_flow_meter_pulses(self.flow_meter_pulses)


def decode_flow_meter_pulses(raw: int) -> float:
    """Convert raw config field 8 to flow-meter pulses per mL.

    Matches the vendor software (ConfigForm.cs:337-349): raw values above 100
    are tenths offset by 100 (121 = 2.1), others are whole pulses/mL. The
    instruction-set PDF still documents this field as the PID "Delta time".
    """
    return (raw - 100) / 10.0 if raw > 100 else float(raw)


# Field decode plan: (index, is_uint16). u16 fields are big-endian (matches C#
# DecodeConfig and the Set-Config example in Instruction set v9.pdf p4).
_CONFIG_LAYOUT = [
    (0, False),                  # config byte 1 (u8)
    *[(i, True) for i in range(1, 5)],   # pump intensity, desired vol, desired temp, input temp (u16)
    *[(i, False) for i in range(5, 10)], # P, I, D, flow-meter pulses, εI (u8)
    (10, True),                  # lower pump limit (u16)
    *[(i, False) for i in range(11, 22)], # flags ... drink 2 pump intensity (u8)
    (22, True),                  # pump intensity 2 (u16)
]


def decode_config(data: bytes) -> ConfigBlock:
    """Decode a 'c' config-read data payload (59 bytes)."""
    if len(data) != CONFIG_READ_PAYLOAD_LEN:
        raise FrameError(
            f"config-read payload length {len(data)} != {CONFIG_READ_PAYLOAD_LEN}"
        )
    if data[0:1] != CONFIG_READ_OPCODE:
        raise FrameError(f"expected config-read opcode 'c', got {data[0:1]!r}")
    fields_data = data[1:]
    return _decode_fields_into_block(fields_data)


def _decode_fields_into_block(fields_data: bytes) -> ConfigBlock:
    values: List[int] = [0] * CONFIG_FIELD_COUNT
    cursor = 0
    for index, is_uint16 in _CONFIG_LAYOUT:
        if is_uint16:
            values[index] = _decode_uint16_big_endian(fields_data, cursor)
            cursor += 4
        else:
            values[index] = _decode_uint8(fields_data, cursor)
            cursor += 2
    if cursor != len(fields_data):
        raise FrameError(
            f"config decode consumed {cursor} of {len(fields_data)} field bytes"
        )
    return ConfigBlock(*values)


# --- Status / function-event frames ('S' opcode) ---
#
# Per Instruction set v9.pdf page 10 the firmware emits unsolicited 'S'
# frames in three sub-formats, distinguished by the first byte after 'S':
#
#   S 00 NN          — function event (start/abort/etc.), payload length 5
#   S 01 XX YY       — error word, payload length 7. XX YY is a 16-bit
#                       bitmask, byte-swapped (low byte first).
#   S 00 02 NN MM    — drink-start with drink number, payload length 9
#
# These are routed to the transport's response queue (not telemetry); use
# `decode_status` to turn them into a typed `StatusFrame`.

# --- Config byte 1 bitfield helpers (see config-fields.md) ---

class VolumeMode:
    """Volume determination modes — bits 0-1 of config_byte_1.

    See `Instruction set v9.pdf` page 6.
    """
    NONE = 0b00      # Desired volume acts as a time counter
    ENERGY = 0b01    # Q = m·c·dT energy estimate
    FLOW = 0b10      # Physical flow meter
    NA = 0b11        # n/a

    _NAME_TO_VALUE = {"none": NONE, "energy": ENERGY, "flow": FLOW}
    _VALUE_TO_NAME = {NONE: "none", ENERGY: "energy", FLOW: "flow", NA: "n/a"}

    @classmethod
    def from_name(cls, name: str) -> int:
        try:
            return cls._NAME_TO_VALUE[name.lower()]
        except KeyError as e:
            raise ValueError(
                f"unknown volume mode {name!r}; choose one of "
                f"{sorted(cls._NAME_TO_VALUE)}"
            ) from e

    @classmethod
    def to_name(cls, value: int) -> str:
        return cls._VALUE_TO_NAME.get(value & 0b11, "n/a")


def set_volume_mode(config_byte_1: int, mode: int) -> int:
    """Return `config_byte_1` with bits 0-1 replaced by `mode`."""
    return (config_byte_1 & ~0b11) | (mode & 0b11)


def get_volume_mode(config_byte_1: int) -> int:
    return config_byte_1 & 0b11


# Preheat — bit 2 of config_byte_1. When set, the firmware heats the 3.5 mL
# of fluid already in the chamber to setpoint before starting pump pulses.
# Significantly reduces the initial water-pulsing stage at the start of
# steam (and to a lesser extent drink) functions. See Instruction set v9.pdf
# page 6 and Evaluation Kit User Manual v018.pdf page 17.

PREHEAT_BIT = 0b100


def set_preheat(config_byte_1: int, enabled: bool) -> int:
    if enabled:
        return config_byte_1 | PREHEAT_BIT
    return config_byte_1 & ~PREHEAT_BIT


def get_preheat(config_byte_1: int) -> bool:
    return bool(config_byte_1 & PREHEAT_BIT)


# Steam heater track selection — bits 3-4 of config_byte_1.
#
# Per Instruction set v9.pdf page 6 the FTH MkII has two heater tracks
# (e.g. 800 W + 400 W on a 1200 W unit). Selecting which track(s) fire
# during steam scales the available power:
#
#   bits = 00 → both tracks    → max power class  (CLI: "high")
#   bits = 01 → low-power only → min power class  (CLI: "low")
#   bits = 10 → high-power     → mid power class  (CLI: "mid")
#   bits = 11 → both tracks    → max (datasheet says same as 00)
#
# The CLI surface is named by *semantic power level* (low/mid/high)
# rather than by which physical track, since users care about how
# intense the steam is, not the firmware's internal track labels.

STEAM_TRACK_MASK = 0b11000   # bits 3-4 of config_byte_1
STEAM_TRACK_SHIFT = 3


class SteamPowerTrack:
    """Steam heater track selection — bits 3-4 of config_byte_1.

    Values match the firmware encoding (see config-fields.md). The class
    methods translate to/from the user-facing CLI names ("low" / "mid" /
    "high"), which are ranked by *steam intensity*.
    """

    BOTH = 0b00         # max steam power — both tracks
    LOW_TRACK = 0b01    # min steam power — low-power track only
    HIGH_TRACK = 0b10   # mid steam power — high-power track only
    BOTH_ALT = 0b11     # max steam power — datasheet says same as 00

    _NAME_TO_VALUE = {
        "low": LOW_TRACK,   # min intensity
        "mid": HIGH_TRACK,  # middle intensity
        "high": BOTH,       # max intensity
    }
    _VALUE_TO_NAME = {
        LOW_TRACK: "low",
        HIGH_TRACK: "mid",
        BOTH: "high",
        BOTH_ALT: "high",   # firmware-equivalent to BOTH
    }

    @classmethod
    def from_name(cls, name: str) -> int:
        try:
            return cls._NAME_TO_VALUE[name.lower()]
        except KeyError as e:
            raise ValueError(
                f"unknown steam power track {name!r}; choose one of "
                f"{sorted(cls._NAME_TO_VALUE)}"
            ) from e

    @classmethod
    def to_name(cls, value: int) -> str:
        return cls._VALUE_TO_NAME.get(value & 0b11, f"unknown(0b{value:02b})")


def set_steam_power_track(config_byte_1: int, track: int) -> int:
    """Return `config_byte_1` with bits 3-4 replaced by `track`."""
    return (config_byte_1 & ~STEAM_TRACK_MASK) | ((track & 0b11) << STEAM_TRACK_SHIFT)


def get_steam_power_track(config_byte_1: int) -> int:
    return (config_byte_1 >> STEAM_TRACK_SHIFT) & 0b11


STATUS_OPCODE = b"S"

_FUNCTION_EVENT_LABELS = {
    0x02: "Start function: Drink",
    0x05: "Function: Abort (ended)",
    0x06: "Start function: Steam",
}

_ERROR_BIT_LABELS = {
    0x0001: "NTC inlet shorted (not in eval kit)",
    0x0002: "NTC inlet open (not in eval kit)",
    0x0004: "NTC outlet shorted",
    0x0008: "NTC outlet open",
    0x0010: "Heating element open (no current)",
    0x0020: "Relay fault",
    0x0040: "E-fast not connected",
    0x0080: "No flow",
    0x0100: "E-fast overheated",
    0x0200: "E-fast long-term scale build-up (not implemented)",
    0x0400: "Inlet temperature too high",
    0x0800: "Outlet temperature too high",
    0x1000: "No water (not in eval kit)",
}


@dataclass(frozen=True)
class StatusFrame:
    """A decoded 'S' status / function-event / error frame."""

    raw: bytes
    category: str        # "function" | "error" | "function-with-param" | "unknown"
    code: int            # function event id, error bitmask, or 0
    label: str           # human-readable description
    param: Optional[int] = None  # drink number, etc., when present


def decode_status(payload: bytes) -> StatusFrame:
    if payload[0:1] != STATUS_OPCODE:
        raise FrameError(f"expected status opcode 'S', got {payload[0:1]!r}")
    # Body after opcode is ASCII-hex byte pairs.
    body = payload[1:]
    if len(body) % 2 != 0:
        raise FrameError(f"status body length {len(body)} not a multiple of 2")
    bytes_decoded = bytes(
        (ascii_to_nibble(body[i]) << 4) | ascii_to_nibble(body[i + 1])
        for i in range(0, len(body), 2)
    )
    if len(bytes_decoded) == 2 and bytes_decoded[0] == 0x00:
        # Function event: '00' <code>
        code = bytes_decoded[1]
        return StatusFrame(
            raw=payload,
            category="function",
            code=code,
            label=_FUNCTION_EVENT_LABELS.get(code, f"unknown function event 0x{code:02X}"),
        )
    if len(bytes_decoded) == 3 and bytes_decoded[0] == 0x01:
        # Error word: '01' <hi> <lo>, byte-swapped (low byte first per PDF p11).
        err = bytes_decoded[1] | (bytes_decoded[2] << 8)
        bits = [name for bit, name in _ERROR_BIT_LABELS.items() if err & bit]
        return StatusFrame(
            raw=payload,
            category="error",
            code=err,
            label=", ".join(bits) if bits else f"unknown error 0x{err:04X}",
        )
    if len(bytes_decoded) == 4 and bytes_decoded[:2] == b"\x00\x02":
        # Drink-start with drink number.
        param = (bytes_decoded[2] << 8) | bytes_decoded[3]
        return StatusFrame(
            raw=payload,
            category="function-with-param",
            code=0x02,
            label=f"Start function: Drink (number {param})",
            param=param,
        )
    return StatusFrame(
        raw=payload,
        category="unknown",
        code=0,
        label=f"unrecognised status payload {payload!r}",
    )


def encode_config(cfg: ConfigBlock, *, write_all: int = WRITE_ALL_FLAG) -> bytes:
    """Build a 'C' config-write data payload (60 bytes).

    The Windows eval SW always sets `write_all = 0x42` ('B') when issuing
    a config write (FTH_Controller_main.cs:1482-1489). We default to the
    same value; callers can override if reverse-engineering reveals
    different semantics.
    """
    out = bytearray()
    out += CONFIG_WRITE_OPCODE
    out.append(write_all & 0xFF)
    values = [getattr(cfg, f.name) for f in fields(cfg)]
    for index, is_uint16 in _CONFIG_LAYOUT:
        v = values[index]
        if is_uint16:
            if not 0 <= v <= 0xFFFF:
                raise FrameError(f"config field {index} out of u16 range: {v}")
            out += byte_to_ascii_pair((v >> 8) & 0xFF)
            out += byte_to_ascii_pair(v & 0xFF)
        else:
            if not 0 <= v <= 0xFF:
                raise FrameError(f"config field {index} out of u8 range: {v}")
            out += byte_to_ascii_pair(v & 0xFF)
    if len(out) != CONFIG_WRITE_PAYLOAD_LEN:
        raise FrameError(
            f"encoded config payload length {len(out)} != {CONFIG_WRITE_PAYLOAD_LEN}"
        )
    return bytes(out)
