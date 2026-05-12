# Reconciled FTH Controller 2.0 protocol notes

Vendor: Ferro Techniek BV. Document sources:

- `FTH Controller/Datasheets/Protocol - v2.pdf` (Rev 001, 17-09-2013) — frame format.
- `FTH Controller/Datasheets/Instruction set v9.pdf` (v009, 14-09-2017) — command catalog, config fields, telemetry fields, error codes.
- `FTH Controller Standalone/SerialCommunication/Serial.cs` (decompiled from the 2019 evaluation binary) — authoritative reference for the implementation actually shipped to customers. When the PDFs and the C# disagree, **trust the C# code**.

## Serial port settings

- 9600 baud (default), 8 data bits, 1 stop bit, no parity, no flow control / handshake.
- Other baud rates exist (1200, 2400, 4800, 14400, 19200, 38400, 57600) selectable via the `Config byte 1` bits 5-7, but the datasheet warns "others are not tested". The Windows eval SW only exposes 4800/9600. We default to 9600 and treat the baud-rate switch as advanced.

## Frame format (both directions)

```
STX | LEN_HI | LEN_LO | DATA[0] ... DATA[n-1] | CHECKSUM | ETX
```

| Field | Encoding | Notes |
|---|---|---|
| STX | 1 byte | `0x02` |
| LEN_HI | 1 ASCII hex digit (`'0'-'9'`, `'A'-'F'`) | High nibble of `n`, where `n = len(DATA)` |
| LEN_LO | 1 ASCII hex digit | Low nibble of `n` |
| DATA[0..n-1] | n ASCII bytes (`0x30-0x7A`) | First byte is the command opcode; payload after is command-specific (see below). Max `n` per `Protocol - v2.pdf` = **115**; the C# code uses 200 but we clamp to 115 to match the documented spec. |
| CHECKSUM | 1 byte | See below |
| ETX | 1 byte | `0x03` |

### Checksum

The C# implementation (the source of truth, since it works with the firmware in the user's eval kit):

```
checksum = ord('*')                      # = 0x2A = 42
for byte in DATA:
    checksum ^= byte
checksum ^= LEN_HI
checksum ^= LEN_LO
if checksum in (0x02, 0x03):             # avoid collisions with STX/ETX
    checksum = ord('*')
```

Equivalent (order-independent because XOR is associative): seed at `'*'` and XOR every byte of `LEN_HI`, `LEN_LO`, `DATA[0]`, …, `DATA[n-1]`. The receiver assembles `LEN_HI`, `LEN_LO`, DATA into a buffer, pops the trailing byte (received checksum), runs the same XOR, and compares. See [`Serial.cs:106-202`](../../../FTH%20Controller%20Standalone/SerialCommunication/Serial.cs) and [`Serial.cs:217-225`](../../../FTH%20Controller%20Standalone/SerialCommunication/Serial.cs).

The pseudo-code in `Protocol - v2.pdf` reads `Checksum = Checksum EXOR Datalen` (singular). The worked example in the PDF (raw `10 2 25 0 0 8` → wire `0CA 0A 02 19 00 00 00 08` checksum `'Z'` (0x5A)) **does not reproduce** under either the PDF's own pseudo-code (treating `Datalen` as the binary count) or the C# implementation (which gives `'*'` = 0x2A). Cross-check against captured frames from the Windows eval SW will resolve this; the C# behaviour is what the firmware in our hardware expects. ⚠️ Flagged as an open question.

### Inter-byte timeout

The receiver in `Serial.cs:116` discards any partially-received frame if more than 100 ms elapse between bytes. Our Python transport must replicate this so a corrupt/aborted send doesn't deadlock the parser.

## Command catalog

From `Instruction set v9.pdf`, reconciled with the strings searched in `FTH_Controller_main.cs`. ASCII opcode is the first byte of `DATA`. Multi-byte payloads use ASCII hex (one byte → 2 chars, big-endian within the byte; multi-byte fields are little-endian per byte-pair where noted).

| Opcode | n | Payload | Purpose | Response opcode |
|---|---|---|---|---|
| `'v'` | 1 | — | Get firmware version | `'v'` + version string |
| `'c'` | 1 | — | Read 23 config fields | `'c'` + 58 chars (see `config-fields.md`) |
| `'C'` | 51 | 50 chars = 23 fields encoded as ASCII hex | Write config (persisted to EEPROM) | `'C' 'O' 'K'` on success, `'C' 'N' 'O'` on failure |
| `'D'` | 1 | — | Start drink (dispense desired volume at desired temp) | `'D' 'O' 'K'` / `'D' 'N' 'O'` |
| `'H'` | 1 | — | Start drink 2 (half volume, secondary pump intensity) | `'H' 'O' 'K'` / `'H' 'N' 'O'` |
| `'W'` | 1 | — | Hot water (drink with max power, pump-speed modulation instead of triac power modulation) | `'W' 'O' 'K'` / `'W' 'N' 'O'` |
| `'E'` | 1 | — | Steam (pump-pulse control to hold steam temp setpoint) | `'E' 'O' 'K'` / `'E' 'N' 'O'` |
| `'G'` | 1 | — | Steam (power control variant) | `'G' 'O' 'K'` / `'G' 'N' 'O'` |
| `'F'` | 1 | — | Cold fill (run pump several seconds, element off) | `'F' 'O' 'K'` / `'F' 'N' 'O'` |
| `'f'` | 1 | — | Short fill (run pump 1 s, element off) | `'f' 'O' 'K'` / `'f' 'N' 'O'` |
| `'P'` | 5 | 4 hex chars = pump intensity uint16 (0..1000, 1000 = 100%) | Start pump at intensity (ad-hoc) | `'P' 'O' 'K'` / `'P' 'N' 'O'` |
| `'T'` | 3 | 2 ASCII decimal digits (`00`-`99`, °C) | Set output temperature (volatile, not saved to EEPROM until next run) | `'T' 'O' 'K'` / `'T' 'N' 'O'` |
| `'S'` | 1 | — | Stop / abort current function | `'S' 'O' 'K'` |
| `'x'` | 1 | — | Soft restart controller (also clears error mode) | — |
| `'X'` | 1 | — | Factory default reset | — |

Confirmation format (`Instruction set v9.pdf`, page 10): `03 <cmd> O K <chk>` for ACK, `03 <cmd> N O <chk>` for NACK. The C# checks bytes [3:5] of `DATA` for `"OK"` / `"NO"`.

## Unsolicited messages from the controller

### Bulk telemetry — opcode `'B'`, length `0x29` (41 chars)

Format: `29 B uuPP uuVD uuVA nnTD nnTA uuEF nnSI uuVI uuVA uuPW` then checksum, ETX. Each of the 10 fields is 4 ASCII hex chars. See `telemetry-fields.md` for units. The C# decoder lives at [`Serial.cs:227-263`](../../../FTH%20Controller%20Standalone/SerialCommunication/Serial.cs).

**Byte-pair endianness:** each 4-nibble field is *low-byte-then-high-byte*, but each byte is high-nibble-first. So the ASCII string `"8A02"` decodes as `low = 0x8A`, `high = 0x02`, value `= 0x028A = 650`. Confirmed against the example in `Instruction set v9.pdf` page 11 (`8A02` = 650 = 65.0% pump intensity).

### Status / function-event messages — opcode `'S'`

The controller emits unsolicited `'S'`-opcode frames in three observed sub-formats, distinguished by the first byte after `'S'`. The Python decoder is `decode_status()` in `src/fth_controller/decode.py`; it returns a `StatusFrame(category, code, label, param)`.

| Wire length | Payload pattern | Category | Meaning |
|---|---|---|---|
| 5 | `S 00 NN` | **function event** | Lifecycle: function start/end. `NN` is one of `02` = Start drink, `05` = Function aborted/ended, `06` = Start steam. Observed live as `S0005` at the end of every cold-fill and naturally-completed drink. |
| 7 | `S 01 XX YY` | **error** | 16-bit error bitmask, **byte-swapped** (low byte first). The example `07S010800` decodes to value `0x0008` = bit 3 = "NTC outlet open". See bit table below. |
| 9 | `S 00 02 XX YY` | **function-with-param** | Drink-start with the firmware's internal drink counter `0xXXYY`. Observed live as `S00020009` at the start of drink #9 (the firmware persists this counter across power cycles). |

Error bits (used in the length-7 form):

| Bit | Value | Meaning |
|---|---|---|
| 0 | 1 | NTC inlet shorted (not present in kit) |
| 1 | 2 | NTC inlet open (not present in kit) |
| 2 | 4 | NTC outlet shorted |
| 3 | 8 | NTC outlet open |
| 4 | 16 | Heating element open (no current) |
| 5 | 32 | Relay fault |
| 6 | 64 | E-fast not connected |
| 7 | 128 | No flow |
| 8 | 256 | E-fast overheated |
| 9 | 512 | E-fast long-term scale build-up (not implemented) |
| 10 | 1024 | Inlet temperature too high |
| 11 | 2048 | Outlet temperature too high |
| 12 | 4096 | No water (not present in kit) |

## Resolved during live bring-up (2026-05-12)

- The C#-derived checksum reproduces all but two of the `Instruction set v9.pdf` worked examples; the `'T'` and `'W'` examples appear to be PDF transcription typos (the matching cases lock down the algorithm definitively).
- The `Protocol - v2.pdf` page 1 worked checksum also doesn't reproduce — same root cause, PDF transcription error.
- The `Instruction set v9.pdf` page 11 bulk-frame example shows `"E600" → 0x006E`, but the actual decoding is `0x00E6` (matches the C# code and physical plausibility). Third PDF transcription typo.
- Cold-fill emits *no* `'B'` telemetry frames — only one `'S' 00 05` status frame on completion. Drinks emit `'B'` frames at ~10 Hz.
- The flow meter is required for `volume_mode = flow`. The Sysko meter has a directional arrow on its housing; the vendor's eval-kit-manual illustration is ambiguous and is *not* the authoritative source.

## Still open

1. **PID gain scaling**: page 3 of `Instruction set v9.pdf` lists P/I/D with one scaling; page 5 with another. We use page 5 (more recent, more detailed) in `config-fields.md`. Verify against tuning behaviour if PID is being adjusted.
2. **Telemetry fields 5 (`unEfast`) and 6 (`nSteelI`) units**: the datasheet's column header and worked-example unit labels disagree. The fields are exposed as raw `u16` in `TelemetryFrame.e_fast_raw` / `steel_current_raw`. Calibration is a TODO if a customer needs them in physical units.
3. **`config_byte_1`'s "spare" bits and field #13 (`Frequency` / read-only)**: page 6 documents the bitfield layout but field #13 is described as a 50/60 Hz readback only. Treat the rest as opaque.
4. **`'x'` / `'X'` baud-rate switch sequencing**: the eval SW pairs these opcodes (with a port-reopen) to change baud. The instruction-set PDF documents them as "restart controller" and "factory reset" respectively. The library exposes `restart()` and `factory_reset()` matching the PDF semantics; baud changes stay out of the public API until clarified.
5. **Mid-shot config writes**: it is not yet confirmed whether the firmware applies a `'C'` write *during* an active function or only at the next function start. This is the foundation of the streaming-recipe feature. Diagnostic procedure in `documentation/doc/troubleshooting.md`.
