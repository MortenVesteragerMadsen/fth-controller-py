"""FrameAssembler tests — pure state machine, no I/O."""

from __future__ import annotations

from typing import List

import pytest

from fth_controller.protocol import ETX, MAX_DATA_LEN, STX, encode_frame
from fth_controller.transport import INTER_BYTE_TIMEOUT_S, FrameAssembler


VERSION_FRAME = encode_frame(b"v")
STOP_FRAME = encode_frame(b"S")
PUMP_FRAME = encode_frame(b"P0320")


class TestFrameAssembler:
    def test_single_frame_arrives_in_one_chunk(self) -> None:
        asm = FrameAssembler()
        assert asm.feed(VERSION_FRAME, now=0.0) == [b"v"]

    def test_single_frame_arrives_byte_by_byte(self) -> None:
        asm = FrameAssembler()
        t = 0.0
        collected: List[bytes] = []
        for b in VERSION_FRAME:
            t += 0.001
            collected.extend(asm.feed(bytes([b]), now=t))
        assert collected == [b"v"]

    def test_back_to_back_frames(self) -> None:
        asm = FrameAssembler()
        out = asm.feed(VERSION_FRAME + STOP_FRAME + PUMP_FRAME, now=0.0)
        assert out == [b"v", b"S", b"P0320"]

    def test_garbage_between_frames_is_ignored(self) -> None:
        asm = FrameAssembler()
        out = asm.feed(b"\x00noise" + VERSION_FRAME + b"more-junk" + STOP_FRAME, now=0.0)
        assert out == [b"v", b"S"]

    def test_inter_byte_timeout_discards_partial_frame(self) -> None:
        asm = FrameAssembler()
        asm.feed(VERSION_FRAME[:3], now=0.0)
        out = asm.feed(VERSION_FRAME[3:], now=INTER_BYTE_TIMEOUT_S + 0.05)
        assert out == []
        # A fresh frame after the gap still parses cleanly.
        assert asm.feed(VERSION_FRAME, now=1.0) == [b"v"]

    def test_corrupt_checksum_increments_invalid_count(self) -> None:
        bad = bytearray(VERSION_FRAME)
        bad[-2] ^= 0xFF
        asm = FrameAssembler()
        assert asm.feed(bytes(bad), now=0.0) == []
        assert asm.invalid_frame_count == 1

    def test_length_mismatch_increments_invalid_count(self) -> None:
        asm = FrameAssembler()
        bad = bytes([STX, ord("0"), ord("2"), ord("v"), 0x00, ETX])
        asm.feed(bad, now=0.0)
        assert asm.invalid_frame_count == 1

    def test_stx_in_mid_frame_restarts_capture(self) -> None:
        # Embedded STX should clear the buffer and start fresh.
        asm = FrameAssembler()
        out = asm.feed(bytes([STX]) + b"junk" + VERSION_FRAME, now=0.0)
        assert out == [b"v"]

    def test_oversized_in_progress_frame_dropped(self) -> None:
        asm = FrameAssembler()
        asm.feed(bytes([STX]) + b"X" * (MAX_DATA_LEN + 10), now=0.0)
        assert asm.feed(VERSION_FRAME, now=1.0) == [b"v"]
        assert asm.invalid_frame_count >= 1
