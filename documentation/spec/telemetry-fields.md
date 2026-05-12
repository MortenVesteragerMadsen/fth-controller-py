# Telemetry frame (`'B'` bulk message)

Wire format (41 chars of `DATA`, so `n = 0x29`):

```
'2' '9' 'B' <f0:4ch> <f1:4ch> <f2:4ch> <f3:4ch> <f4:4ch> <f5:4ch> <f6:4ch> <f7:4ch> <f8:4ch> <f9:4ch>
```

The first three chars (`'2' '9' 'B'`) duplicate length+opcode inside `DATA` (a quirk of the firmware) — the C# decoder strips them in `DecodeBulkRecord` and adds the integer triple `[2, 9, 66]` to the output as a sentinel. The Python port should keep the same convention or, cleaner, just emit a 10-tuple of decoded values plus a fixed frame-id.

## Per-field encoding

Each field is 4 ASCII hex characters representing a uint16. Endianness: **low byte first** within the field; high-nibble first within each byte. So `"8A02"` decodes as `low = 0x8A`, `high = 0x02`, value `= (high << 8) | low = 0x028A = 650`. Worked example from `Instruction set v9.pdf` page 11:

| ASCII | Decoded uint16 |
|---|---|
| `8A02` | 650 |
| `0100` | 1 |
| `0000` | 0 |
| `EE02` | 750 |
| `E600` | 110 |
| `0500` | 5 |
| `3A01` | 314 |
| `0000` | 0 |
| `E100` | 225 |
| `0000` | 0 |

## Fields (in transmission order)

| # | C# name | Friendly name | Units | Example raw | Example real | Notes |
|---|---|---|---|---|---|---|
| 0 | unPump | Pump intensity | 0.1 % (0-1000 = 0-100 %) | 650 | 65.0 % | matches Config field 1 |
| 1 | unVolDes | Desired volume | mL | 1 | 1 mL | matches Config field 2 |
| 2 | unVolDos | Volume dosed | mL | 0 | 0 mL | running total this shot |
| 3 | nTempDes | Desired temperature | 0.1 °C | 750 | 75.0 °C | matches Config field 3 |
| 4 | nTempDos | Output temperature | 0.1 °C | 110 | 11.0 °C | measured at outlet NTC |
| 5 | unEfast | E-fast signal | — | 5 | 0.024 V (per datasheet example) | scaling unclear; 1 LSB ≈ 4.8 mV from the example |
| 6 | nSteelI | Steel-tube heater current | — | 314 | 1.53 V (per datasheet example) | datasheet labels this in volts despite the `I` suffix — likely a current-sense voltage; verify on the bench |
| 7 | unI | Mains current | mA | 0 | 0 mA | total mains current draw |
| 8 | unV | Mains voltage | Vac | 225 | 225 Vac | RMS mains |
| 9 | unP | Mains power | W | 0 | 0 W | average power |

## PDF transcription issue

The worked example on `Instruction set v9.pdf` page 11 shows `nTempDos` raw ASCII `"E600"` and decodes it to `0x006E = 110` (11 °C). Under the C# implementation (`Serial.cs:DecodeBulkRecord`), `"E600"` decodes to `0x00E6 = 230` (23 °C) — which is also the plausible idle reading for a coffee machine outlet. We trust the C#/firmware behaviour; the PDF appears to have swapped the byte halves on this one field while transcribing the example. Verified in `tests/test_decode.py::TestTelemetry`.

## Notes for the Python decoder

- `Serial.cs:227-263` checks the first three bytes are `'2'`, `'9'`, `'B'` before decoding; if they don't match, it falls back to converting each byte to its `int` value and returning the list unchanged (treated as a non-bulk record by the caller). Python port should mirror this fallback so non-bulk frames are routed correctly upstream.
- Field 5 (`unEfast`) and field 6 (`nSteelI`) have ambiguous unit metadata in the datasheet (the column header says current but the example says volts). Capture a Windows-tool session and reconcile against the GUI's labelled readouts before committing units in the Python public API.
- Telemetry frames arrive autonomously while a function (drink/fill/steam) is active. Cadence per `Serial.cs` is ~10 Hz (the read loop sleeps 10 ms between byte polls; the controller pushes frames roughly every 100 ms).
