"""Frame encode/decode and checksum tests.

The expected-checksum values for single-byte opcodes come from the worked
examples in `FTH Controller/Datasheets/Instruction set v9.pdf` pages 3-9.
Most reproduce under the C#-derived checksum algorithm; the 'T' and 'W'
examples in the PDF do not (we believe these are typos in the datasheet —
'W' reproduces correctly if the data byte is treated as lowercase 'w', and
the v2 protocol PDF also contains a checksum example that does not
reproduce). The matching cases are sufficient to lock down the algorithm.
"""

from __future__ import annotations

import pytest

from fth_controller.protocol import (
    ETX,
    FrameError,
    MAX_DATA_LEN,
    Opcode,
    STX,
    ascii_pair_to_byte,
    ascii_to_nibble,
    byte_to_ascii_pair,
    checksum,
    decode_frame,
    encode_frame,
    is_ack,
    is_nack,
    nibble_to_ascii,
)


class TestAsciiNibbles:
    @pytest.mark.parametrize("nibble,ascii_char", [
        (0x0, ord("0")), (0x9, ord("9")),
        (0xA, ord("A")), (0xF, ord("F")),
    ])
    def test_nibble_to_ascii(self, nibble: int, ascii_char: int) -> None:
        assert nibble_to_ascii(nibble) == ascii_char

    def test_nibble_to_ascii_masks_high_bits(self) -> None:
        assert nibble_to_ascii(0xF0) == ord("0")
        assert nibble_to_ascii(0xFF) == ord("F")

    @pytest.mark.parametrize("ascii_char,nibble", [
        (ord("0"), 0x0), (ord("9"), 0x9),
        (ord("A"), 0xA), (ord("F"), 0xF),
        (ord("a"), 0xA), (ord("f"), 0xF),
    ])
    def test_ascii_to_nibble(self, ascii_char: int, nibble: int) -> None:
        assert ascii_to_nibble(ascii_char) == nibble

    def test_ascii_to_nibble_rejects_garbage(self) -> None:
        with pytest.raises(FrameError):
            ascii_to_nibble(ord("Z"))
        with pytest.raises(FrameError):
            ascii_to_nibble(0x00)

    @pytest.mark.parametrize("byte,pair", [
        (0x00, b"00"), (0x0A, b"0A"),
        (0xAB, b"AB"), (0xFF, b"FF"),
        (0x42, b"42"),
    ])
    def test_byte_pair_round_trip(self, byte: int, pair: bytes) -> None:
        assert byte_to_ascii_pair(byte) == pair
        assert ascii_pair_to_byte(pair) == byte


class TestChecksum:
    """Each parametrized case is `(opcode_byte, declared_checksum_decimal)`
    taken from `Instruction set v9.pdf` pages 3-9. Single-byte data (n=1)
    means len_hi='0', len_lo='1'.
    """

    @pytest.mark.parametrize("opcode,expected", [
        (b"c", 72),    # PDF p3
        (b"D", 111),   # PDF p7
        (b"E", 110),   # PDF p7
        (b"f", 77),    # PDF p7
        (b"F", 109),   # PDF p7
        (b"G", 108),   # PDF p8
        (b"H", 99),    # PDF p8
        (b"S", 120),   # PDF p8
        (b"v", 93),    # PDF p9
        (b"x", 83),    # PDF p9
        (b"X", 115),   # PDF p9
    ])
    def test_single_byte_opcode_against_datasheet(
        self, opcode: bytes, expected: int
    ) -> None:
        chk = checksum(opcode, ord("0"), ord("1"))
        assert chk == expected, f"opcode {opcode!r}: got 0x{chk:02X}, want 0x{expected:02X}"

    def test_command_P_with_payload(self) -> None:
        """PDF p8: '0x02 0 5 P 0 3 2 0 126 0x03' — sets pump intensity 0x0320 = 80.0%."""
        data = b"P0320"
        chk = checksum(data, ord("0"), ord("5"))
        assert chk == 126

    def test_collision_with_stx_is_remapped_to_star(self) -> None:
        """If the raw XOR equals STX or ETX it must be replaced by '*' (0x2A)."""
        # We need to find a `data` whose XOR with the seed and length nibbles
        # produces 0x02 or 0x03. Engineer it: pick data such that the running
        # XOR before the remap equals STX/ETX.
        # checksum(data, '0', '1') = 0x2A ^ data[0] ^ ... ^ 0x30 ^ 0x31
        # We want the result to be 0x02. Then check it gets remapped to 0x2A.
        target = 0x02
        # 0x2A ^ X ^ 0x30 ^ 0x31 = target -> X = 0x2A ^ target ^ 0x30 ^ 0x31
        x = 0x2A ^ target ^ 0x30 ^ 0x31
        assert checksum(bytes([x]), ord("0"), ord("1")) == 0x2A

    def test_xor_is_associative(self) -> None:
        """Order of data vs length-nibble XORs is irrelevant — verify."""
        a = checksum(b"abc", ord("0"), ord("3"))
        # Manually: '*' ^ 'a' ^ 'b' ^ 'c' ^ '0' ^ '3'
        manual = 0x2A
        for b in b"abc":
            manual ^= b
        manual ^= ord("0")
        manual ^= ord("3")
        if manual in (STX, ETX):
            manual = 0x2A
        assert a == manual


class TestEncodeDecodeFrame:
    def test_version_query_frame(self) -> None:
        """PDF p9: get version → STX '0' '1' 'v' 0x5D ETX."""
        frame = encode_frame(Opcode.GET_VERSION)
        assert frame == bytes([STX, ord("0"), ord("1"), ord("v"), 93, ETX])

    def test_stop_frame(self) -> None:
        """PDF p8: stop → STX '0' '1' 'S' 120 ETX."""
        frame = encode_frame(Opcode.STOP)
        assert frame == bytes([STX, ord("0"), ord("1"), ord("S"), 120, ETX])

    def test_pump_frame_with_payload(self) -> None:
        """PDF p8: P 0320 → STX '0' '5' 'P' '0' '3' '2' '0' 126 ETX."""
        frame = encode_frame(b"P0320")
        assert frame == bytes(
            [STX, ord("0"), ord("5"), ord("P"), ord("0"), ord("3"),
             ord("2"), ord("0"), 126, ETX]
        )

    def test_round_trip_short(self) -> None:
        for opcode in (Opcode.GET_VERSION, Opcode.READ_CONFIG, Opcode.STOP):
            assert decode_frame(encode_frame(opcode)) == opcode

    def test_round_trip_with_payload(self) -> None:
        payload = b"P0320"
        assert decode_frame(encode_frame(payload)) == payload

    def test_round_trip_long_payload(self) -> None:
        # Simulate a config write (n=51): 'C' + 50 ASCII hex chars
        payload = b"C" + bytes((ord("0") + (i % 10)) for i in range(50))
        assert decode_frame(encode_frame(payload)) == payload

    def test_empty_payload_rejected(self) -> None:
        with pytest.raises(FrameError):
            encode_frame(b"")

    def test_too_long_payload_rejected(self) -> None:
        with pytest.raises(FrameError):
            encode_frame(b"x" * (MAX_DATA_LEN + 1))

    def test_decode_missing_stx(self) -> None:
        with pytest.raises(FrameError, match="STX"):
            decode_frame(b"  01v" + bytes([93, ETX]))

    def test_decode_missing_etx(self) -> None:
        with pytest.raises(FrameError, match="ETX"):
            decode_frame(bytes([STX]) + b"01v" + bytes([93]))

    def test_decode_bad_checksum(self) -> None:
        bad = bytearray(encode_frame(Opcode.GET_VERSION))
        bad[-2] ^= 0xFF  # corrupt the checksum byte
        with pytest.raises(FrameError, match="checksum"):
            decode_frame(bytes(bad))

    def test_decode_length_mismatch(self) -> None:
        # Declared length 2 but only 1 data byte present
        bad = bytes([STX, ord("0"), ord("2"), ord("v"), 0, ETX])
        with pytest.raises(FrameError, match="length"):
            decode_frame(bad)


class TestAckNack:
    def test_ack(self) -> None:
        assert is_ack(b"COK", b"C")
        assert is_ack(b"DOKextra", b"D")
        assert not is_ack(b"CNO", b"C")
        assert not is_ack(b"COK", b"D")
        assert not is_ack(b"CO", b"C")  # too short

    def test_nack(self) -> None:
        assert is_nack(b"CNO", b"C")
        assert not is_nack(b"COK", b"C")
