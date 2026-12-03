"""Telemetry and config decoder tests.

Fixtures from the worked examples in
`FTH Controller/Datasheets/Instruction set v9.pdf` pages 4 and 11.
"""

from __future__ import annotations

import pytest

from fth_controller.decode import (
    CONFIG_FIELD_COUNT,
    CONFIG_READ_PAYLOAD_LEN,
    CONFIG_WRITE_PAYLOAD_LEN,
    TELEMETRY_PAYLOAD_LEN,
    ConfigBlock,
    StatusFrame,
    SteamPowerTrack,
    TelemetryFrame,
    VolumeMode,
    decode_config,
    decode_flow_meter_pulses,
    decode_status,
    decode_telemetry,
    encode_config,
    get_preheat,
    get_steam_power_track,
    get_volume_mode,
    set_preheat,
    set_steam_power_track,
    set_volume_mode,
)
from fth_controller.protocol import (
    ETX,
    FrameError,
    STX,
    decode_frame,
    encode_frame,
)


# Bulk telemetry example from Instruction set v9.pdf p11:
#   wire payload: 29B8A0201000000EE02E60005003A010000E1000000j
TELEMETRY_FRAME_WIRE = (
    bytes([STX]) + b"29B8A0201000000EE02E60005003A010000E1000000j" + bytes([ETX])
)
TELEMETRY_DATA_PAYLOAD = b"B8A0201000000EE02E60005003A010000E1000000"
TELEMETRY_EXPECTED = TelemetryFrame(
    pump_intensity=650,
    desired_volume_ml=1,
    volume_dosed_ml=0,
    desired_temperature=750,
    # PDF p11 claims "E600" decodes to 0x006E = 110 (11.0 °C). The C#
    # DecodeBulkRecord (Serial.cs:227-263) decodes it as 0x00E6 = 230 (23.0
    # °C), which is also the plausible idle reading for a coffee machine.
    # We trust the C#/firmware here — PDF transcription typo.
    output_temperature=230,
    e_fast_raw=5,
    steel_current_raw=314,
    mains_current_ma=0,
    mains_voltage_v=225,
    mains_power_w=0,
)


class TestTelemetry:
    def test_data_payload_length_matches_constant(self) -> None:
        assert len(TELEMETRY_DATA_PAYLOAD) == TELEMETRY_PAYLOAD_LEN

    def test_full_wire_frame_decodes_then_telemetry_matches_datasheet(self) -> None:
        data = decode_frame(TELEMETRY_FRAME_WIRE)
        assert data == TELEMETRY_DATA_PAYLOAD
        decoded = decode_telemetry(data)
        assert decoded == TELEMETRY_EXPECTED

    def test_derived_units(self) -> None:
        assert TELEMETRY_EXPECTED.pump_intensity_pct == 65.0
        assert TELEMETRY_EXPECTED.desired_temperature_c == 75.0
        assert TELEMETRY_EXPECTED.output_temperature_c == 23.0

    def test_wrong_opcode_rejected(self) -> None:
        bad = b"X" + TELEMETRY_DATA_PAYLOAD[1:]
        with pytest.raises(FrameError, match="telemetry opcode"):
            decode_telemetry(bad)

    def test_wrong_length_rejected(self) -> None:
        with pytest.raises(FrameError, match="payload length"):
            decode_telemetry(TELEMETRY_DATA_PAYLOAD[:-4])


# Set-Config example from Instruction set v9.pdf p4. Decoded 23 fields:
SET_CONFIG_EXPECTED = ConfigBlock(
    config_byte_1=126,
    pump_intensity=650,
    desired_volume_ml=120,
    desired_temperature=950,
    input_temperature=200,
    p_gain=26,
    i_gain=1,
    d_gain=38,
    flow_meter_pulses=8,
    epsilon_i=1,
    lower_pump_limit=550,
    flags=0,
    steam_temperature_c=70,
    frequency=50,
    steam_timer=30,
    power=255,
    p_gain_2=3,
    i_gain_2=0,
    d_gain_2=20,
    pump_pulse_time=255,
    e_fast_limit=255,
    drink_2_pump_intensity=255,
    pump_intensity_2=725,
)

# Hand-built reference payload from PDF p4 ASCII row:
SET_CONFIG_PAYLOAD = (
    b"C"           # opcode
    b"B"           # WriteAll flag = 0x42
    b"7E"          # config_byte_1 = 126
    b"028A"        # pump_intensity = 650
    b"0078"        # desired_volume_ml = 120
    b"03B6"        # desired_temperature = 950
    b"00C8"        # input_temperature = 200
    b"1A"          # p_gain = 26
    b"01"          # i_gain = 1
    b"26"          # d_gain = 38
    b"08"          # flow_meter_pulses = 8 (PDF: "Delta time")
    b"01"          # epsilon_i = 1
    b"0226"        # lower_pump_limit = 550
    b"00"          # flags = 0
    b"46"          # steam_temperature_c = 70
    b"32"          # frequency = 50
    b"1E"          # steam_timer = 30
    b"FF"          # power = 255
    b"03"          # p_gain_2 = 3
    b"00"          # i_gain_2 = 0
    b"14"          # d_gain_2 = 20
    b"FF"          # pump_pulse_time = 255
    b"FF"          # e_fast_limit = 255
    b"FF"          # drink_2_pump_intensity = 255
    b"02D5"        # pump_intensity_2 = 725
)


class TestConfigEncode:
    def test_reference_length(self) -> None:
        assert len(SET_CONFIG_PAYLOAD) == CONFIG_WRITE_PAYLOAD_LEN == 60

    def test_encode_matches_datasheet_example(self) -> None:
        encoded = encode_config(SET_CONFIG_EXPECTED)
        assert encoded == SET_CONFIG_PAYLOAD

    def test_encoded_frame_has_correct_length_nibbles_and_checksum(self) -> None:
        encoded = encode_config(SET_CONFIG_EXPECTED)
        frame = encode_frame(encoded)
        # Wire length nibbles for n=60 (0x3C) → '3', 'C'
        assert frame[1:3] == b"3C"
        # PDF p4 shows the checksum byte = 41 (decimal) = 0x29 = ')'. (The
        # PDF labels the value in the ASCII row as '*' but that's a column-
        # alignment artefact — 41 is not 42.) Our implementation matches.
        assert frame[-2] == 41

    def test_round_trip_through_decode_config(self) -> None:
        encoded = encode_config(SET_CONFIG_EXPECTED)
        # The 'C' write payload has a WriteAll byte the 'c' read response
        # does not. Strip it before round-tripping through decode_config.
        as_read_response = b"c" + encoded[2:]
        decoded = decode_config(as_read_response)
        assert decoded == SET_CONFIG_EXPECTED

    def test_value_out_of_u16_range_rejected(self) -> None:
        bad = ConfigBlock(**{**vars(SET_CONFIG_EXPECTED), "pump_intensity": 70000})
        with pytest.raises(FrameError, match="u16 range"):
            encode_config(bad)

    def test_value_out_of_u8_range_rejected(self) -> None:
        bad = ConfigBlock(**{**vars(SET_CONFIG_EXPECTED), "p_gain": 300})
        with pytest.raises(FrameError, match="u8 range"):
            encode_config(bad)


class TestConfigDecode:
    def test_read_payload_constant(self) -> None:
        assert CONFIG_READ_PAYLOAD_LEN == 59

    def test_decode_round_trip(self) -> None:
        encoded = encode_config(SET_CONFIG_EXPECTED)
        read_payload = b"c" + encoded[2:]
        assert len(read_payload) == CONFIG_READ_PAYLOAD_LEN
        decoded = decode_config(read_payload)
        assert decoded == SET_CONFIG_EXPECTED
        assert decoded.pump_intensity_pct == 65.0
        assert decoded.desired_temperature_c == 95.0

    def test_decode_live_board_capture(self) -> None:
        # 'c' reply captured 2026-12-03 from a board with firmware 01D501080000.
        raw = b"c66028A007803B600C8200A56790101F42096320650120267231E320226"
        cfg = decode_config(raw)
        assert cfg.flow_meter_pulses == 121
        assert cfg.flow_meter_pulses_per_ml == 2.1
        assert cfg.power == 80
        assert encode_config(cfg)[2:] == raw[1:]

    @pytest.mark.parametrize(
        "raw, expected", [(8, 8.0), (100, 100.0), (101, 0.1), (112, 1.2), (199, 9.9)]
    )
    def test_flow_meter_pulses_scaling(self, raw: int, expected: float) -> None:
        assert decode_flow_meter_pulses(raw) == expected

    def test_wrong_opcode_rejected(self) -> None:
        bad = b"X" + b"0" * 58
        with pytest.raises(FrameError, match="config-read opcode"):
            decode_config(bad)

    def test_wrong_length_rejected(self) -> None:
        with pytest.raises(FrameError, match="payload length"):
            decode_config(b"c" + b"0" * 10)

    def test_field_count_matches(self) -> None:
        assert CONFIG_FIELD_COUNT == 23


class TestStatusDecode:
    def test_real_capture_cold_fill_end(self) -> None:
        """Captured from a live cold-fill on the eval kit on 2026-05-12:
        b'S0005' arrives ~5.8 s after the F command, signalling end of
        function (Abort code per PDF p10).
        """
        s = decode_status(b"S0005")
        assert s.category == "function"
        assert s.code == 0x05
        assert "Abort" in s.label

    def test_drink_start(self) -> None:
        s = decode_status(b"S0002")
        assert s.category == "function"
        assert s.code == 0x02
        assert "Drink" in s.label

    def test_steam_start(self) -> None:
        s = decode_status(b"S0006")
        assert s.category == "function"
        assert "Steam" in s.label

    def test_drink_start_with_number(self) -> None:
        # PDF p10 example: 09S00020204 → Drink, drink number 0x0204
        s = decode_status(b"S00020204")
        assert s.category == "function-with-param"
        assert s.param == 0x0204
        assert "number 516" in s.label  # 0x0204 = 516

    def test_error_ntc_outlet_open(self) -> None:
        # PDF p11 example: 07S010800 → bytes 01, 08, 00 →
        # byte-swap last two: 0x0008 = NTC outlet open (bit 3).
        s = decode_status(b"S010800")
        assert s.category == "error"
        assert s.code == 0x0008
        assert "NTC outlet open" in s.label

    def test_error_multiple_bits(self) -> None:
        # err word = 0x000C = bits 2 (outlet shorted) + 3 (outlet open).
        # On the wire (low byte first): 0C 00 → ASCII '0C00'.
        s = decode_status(b"S010C00")
        assert s.category == "error"
        assert s.code == 0x000C
        assert "outlet shorted" in s.label
        assert "outlet open" in s.label

    def test_unrecognised_but_valid_hex_payload(self) -> None:
        # Valid hex (decodes to a single byte 0x99) but doesn't match any
        # documented shape.
        s = decode_status(b"S99")
        assert s.category == "unknown"

    def test_garbage_body_raises(self) -> None:
        from fth_controller.protocol import FrameError
        with pytest.raises(FrameError):
            decode_status(b"SZZ")  # not ASCII hex


class TestVolumeModeBits:
    def test_real_observed_value(self) -> None:
        # On 2026-05-12 the live board read back config_byte_1 = 98 = 0x62.
        # Bits 0-1 = 0b10 = flow meter.
        assert get_volume_mode(98) == VolumeMode.FLOW
        assert VolumeMode.to_name(get_volume_mode(98)) == "flow"

    def test_round_trip_through_set(self) -> None:
        # Start at 98 (flow mode), switch to energy mode, other bits preserved.
        assert set_volume_mode(98, VolumeMode.ENERGY) == 0b01100001  # 97
        # Other bits untouched.
        assert (set_volume_mode(98, VolumeMode.ENERGY) >> 2) == (98 >> 2)

    def test_all_modes(self) -> None:
        assert VolumeMode.from_name("none") == VolumeMode.NONE
        assert VolumeMode.from_name("energy") == VolumeMode.ENERGY
        assert VolumeMode.from_name("flow") == VolumeMode.FLOW
        with pytest.raises(ValueError):
            VolumeMode.from_name("nonsense")


class TestPreheatBits:
    def test_default_firmware_value_has_preheat_on(self) -> None:
        # Per Instruction set v9.pdf p5, default config_byte_1 = 126 (0x7E).
        # Bit 2 = 1, so preheat is on by default in fresh firmware.
        assert get_preheat(126) is True

    def test_real_observed_value_has_preheat_off(self) -> None:
        # On 2026-05-12 the live board read back config_byte_1 = 98 = 0x62.
        # Bit 2 = 0, so preheat had been switched off at some point.
        assert get_preheat(98) is False

    def test_enable_preserves_other_bits(self) -> None:
        # 98 → enable preheat → expect 102 = 0b01100110. Other bits unchanged.
        assert set_preheat(98, True) == 102
        assert (set_preheat(98, True) & ~0b100) == (98 & ~0b100)

    def test_disable_preserves_other_bits(self) -> None:
        assert set_preheat(126, False) == 122  # 0b01111010
        assert (set_preheat(126, False) & ~0b100) == (126 & ~0b100)

    def test_idempotent(self) -> None:
        assert set_preheat(set_preheat(98, True), True) == set_preheat(98, True)
        assert set_preheat(set_preheat(126, False), False) == set_preheat(126, False)

    def test_round_trip(self) -> None:
        for byte in range(256):
            assert get_preheat(set_preheat(byte, True)) is True
            assert get_preheat(set_preheat(byte, False)) is False


class TestSteamPowerTrackBits:
    def test_real_observed_value_is_both_tracks(self) -> None:
        # Live unit on 2026-05-12 read config_byte_1 = 98 = 0b01100010.
        # Bits 3-4 = 00 = both tracks = "high" intensity.
        assert get_steam_power_track(98) == SteamPowerTrack.BOTH
        assert SteamPowerTrack.to_name(get_steam_power_track(98)) == "high"

    def test_default_firmware_is_both_tracks(self) -> None:
        # Instruction set v9.pdf p5: config_byte_1 default = 126 (0b01111110).
        # Bits 3-4 = 11 = "both tracks" per the datasheet, semantically high.
        assert SteamPowerTrack.to_name(get_steam_power_track(126)) == "high"

    def test_set_low_preserves_other_bits(self) -> None:
        # 98 = 0b01100010. Set track to LOW (bits = 01) → expect 0b01101010 = 106.
        result = set_steam_power_track(98, SteamPowerTrack.LOW_TRACK)
        assert result == 0b01101010
        # Bits outside 3-4 unchanged.
        assert (result & ~0b11000) == (98 & ~0b11000)

    def test_set_mid_preserves_other_bits(self) -> None:
        # 98 → mid (bits = 10) → 0b01110010 = 114.
        result = set_steam_power_track(98, SteamPowerTrack.HIGH_TRACK)
        assert result == 0b01110010
        assert (result & ~0b11000) == (98 & ~0b11000)

    def test_round_trip(self) -> None:
        for byte in range(256):
            for track in (SteamPowerTrack.BOTH, SteamPowerTrack.LOW_TRACK, SteamPowerTrack.HIGH_TRACK):
                assert get_steam_power_track(set_steam_power_track(byte, track)) == track

    def test_name_round_trip(self) -> None:
        for name in ("low", "mid", "high"):
            track = SteamPowerTrack.from_name(name)
            assert SteamPowerTrack.to_name(track) == name

    def test_case_insensitive(self) -> None:
        assert SteamPowerTrack.from_name("LOW") == SteamPowerTrack.LOW_TRACK
        assert SteamPowerTrack.from_name("High") == SteamPowerTrack.BOTH

    def test_unknown_name_rejected(self) -> None:
        with pytest.raises(ValueError):
            SteamPowerTrack.from_name("max")

    def test_setting_does_not_affect_volume_mode_or_preheat(self) -> None:
        # Start with config_byte_1 = 0b01100110 (flow mode + preheat on).
        # Change track without touching the other bits.
        original = 0b01100110
        assert get_volume_mode(original) == VolumeMode.FLOW
        assert get_preheat(original) is True
        result = set_steam_power_track(original, SteamPowerTrack.LOW_TRACK)
        assert get_volume_mode(result) == VolumeMode.FLOW
        assert get_preheat(result) is True
        assert get_steam_power_track(result) == SteamPowerTrack.LOW_TRACK
