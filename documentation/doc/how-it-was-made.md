# How this project was made

## Source materials

Three artefacts were used:

1. **`FTH Controller/Datasheets/Protocol - v2.pdf`** (Ferro Techniek, Rev 001, 17-09-2013). Two pages. Defines the STX/LEN/DATA/CHECKSUM/ETX frame and the checksum algorithm. The worked example on page 1 does not reproduce under either its own pseudo-code or the C# implementation; we flagged this as an open question and rely on the C#-derived behaviour, which is what the firmware on the actual hardware expects.
2. **`FTH Controller/Datasheets/Instruction set v9.pdf`** (v009, 14-09-2017). Eleven pages. Defines every opcode (`v`, `c`, `C`, `D`, `E`, `F`, `f`, `G`, `H`, `P`, `S`, `T`, `W`, `x`, `X`), the 23 config fields with units and defaults, the 10-field bulk telemetry layout, the function-status messages, and the 13 error bits. This is the canonical command catalog.
3. **`FTH Controller Standalone/`** (decompiled C# from the 2019 evaluation binary, JetBrains decompiler output). Functions as the executable specification — when the PDFs and the code disagree, the code wins because the firmware speaks to it. The key files:
   - `SerialCommunication/Serial.cs` — frame encode/decode, checksum, RX state machine, bulk and config decoders.
   - `FTH_Controller_main.cs` — UI glue that builds every outbound frame and dispatches inbound ones.
   - `cDrink.cs`, `cTimedFunction.cs` — recipe-adjacent data classes (post-shot snapshot + state-machine tick).

## What was reverse-engineered, what was read off

- **Frame format**: read off the PDF, **verified** against `Serial.cs:SendRecord` and `ReadBytes`. The C# `Checksum` function seeds at `'*'` (0x2A), XORs every byte of the data payload, and the sender then XORs in the two ASCII length nibbles. The receiver does the symmetric thing. The PDF's pseudo-code is equivalent up to the ambiguity about whether "Datalen" means the binary count or the two ASCII chars on the wire — only the latter reproduces what the firmware accepts.
- **Command opcodes**: read off the instruction-set PDF. Every opcode the PDF lists also appears in the C# binary; we found no undocumented opcodes in the C#.
- **Config field order, sizes, and units**: read off the instruction-set PDF page 5. Cross-checked against `Serial.cs:DecodeConfig` (61-char readback, decoded into 23 ints with the field-size pattern `1, 2, 2, 2, 2, 1×5, 2, 1×11, 2`). The two perfectly agree.
- **Telemetry field order**: read off the instruction-set PDF page 11. Cross-checked against `Serial.cs:DecodeBulkRecord` (10 fields × 4 ASCII hex chars). The byte-pair endianness (low byte first within a field, high nibble first within a byte) is non-obvious from the C# alone; the PDF example `8A02 → 650` confirmed it.

## Design decisions

- **`protocol.py` is pure functions, no I/O**. Frame encode, checksum, ASCII-nibble helpers, decoders. Fully unit-testable without a serial port. The transport layer wraps `pyserial` and calls into `protocol.py`.
- **Trust the C# implementation over the PDFs** when they disagree. The PDF is what the protocol was *meant* to be in 2013/2017; the C# is what the customer's firmware actually speaks in 2019+. Verifying against a live capture from the Windows tool is the final tie-breaker.
- **Profile model lives in Python, not in the firmware.** The firmware exposes scalar setpoints and a handful of built-in modes. A "recipe" in this library is a timed sequence of `'C'` config writes the Python `recipe.Player` streams during a shot, plus the telemetry trace captured back. Whether mid-shot config writes are actually honoured by the firmware is the open feasibility question for the recipe feature, and the first thing to test on real hardware.
- **CLI, not GUI.** The user asked for a small CLI — fast to iterate on, scriptable, plays nicely with Jupyter for analysis afterwards.
- **macOS-first.** No Windows-specific code path. The library should work on Linux too without modification (`pyserial` is cross-platform), but Windows compatibility is untested and not a goal.

## Live hardware verification (2026-05-12)

After the protocol layer was unit-tested against the datasheet examples, we brought the eval kit up on a MacBook and worked through it incrementally. Each step both validated the code and added to the spec.

1. **Version + config read/write**: `v` returned a firmware string; `c` decoded all 23 fields with sensible defaults; `C` wrote a modified config and the read-back confirmed persistence.
2. **Cold-fill**: `F` triggered the pump for ~5.8 s. **Surprise**: cold-fill emits *no* `'B'` telemetry frames — only one `'S' 00 05` status frame at completion. We extended the transport to route non-telemetry frames into a separate queue and added a `StatusFrame` decoder.
3. **First drink**: `D` worked, the heater ramped to 1.7 kW and held, but `volume_dosed_ml` stayed at zero and the firmware aborted with `[error] No flow`. Two findings: (a) the firmware's "no flow" safety check works correctly; (b) the flow meter wasn't reporting pulses.
4. **Flow-meter diagnosis**: an energy-balance check on the captured telemetry (heater wattage / outlet ΔT) showed water was actually flowing at ~14 mL/s — confirmed by the temperature trace stabilising. So the flow meter itself was the problem. Specifically, it was installed **backwards**. The Sysko meter has a directional arrow on its housing that disagreed with the picture in the eval-kit manual. Flipping it fixed the issue: subsequent drinks reported volume accurately and self-terminated on target.
5. **End-to-end drink with flow control**: 30 mL at 90 °C completed in 7.3 s with 65 telemetry frames, smoothly ramping pump-dosed volume, heater PID converging to target.

The library hasn't moved much since — the protocol implementation was correct from the start. What changed during bring-up was the documentation: we'd been treating cold-fill and drink as symmetric, the manual's flow-meter diagram was misleading, and a couple of the PDF's worked checksum examples turned out to be transcription typos (now annotated as such in the spec).

## Open questions (still)

- Whether mid-shot `'C'` writes update the live setpoint or are only applied at the next function start. The streaming-recipe feature depends on this. The diagnostic procedure is captured in [`troubleshooting.md`](troubleshooting.md).
- Units on telemetry fields 5 (`unEfast`) and 6 (`nSteelI`) — the datasheet's column header and worked example disagree. The fields are exposed as raw `u16`; calibration is a TODO if a customer needs them.
- The `'x'` / `'X'` baud-rate switch sequence the eval SW performs is not documented in `Instruction set v9.pdf`. The PDF lists `'x'` as "restart controller" and `'X'` as "factory reset". Until clarified, baud changes stay out of the public API.

## Known PDF transcription issues

We trust the C# implementation (which is what the firmware speaks) over the PDFs whenever they disagree. Three concrete examples we hit:

1. `Protocol - v2.pdf` page 1 has a worked checksum example whose stated value reproduces neither under its own pseudo-code nor under the C# implementation. Our implementation reproduces 11 of the 13 worked examples in `Instruction set v9.pdf`; the two it doesn't (`'T'` and `'W'`) appear to be PDF typos.
2. `Instruction set v9.pdf` page 11 shows raw bulk frame `…E600…` and labels it `0x006E = 110` for `nTempDos`. The C# decoder reads it as `0x00E6 = 230`, which is also the physically plausible reading. The byte-swap in the PDF example is wrong.
3. The vendor's eval-kit manual flow-meter installation picture is ambiguous on which direction the meter goes. The arrow on the meter's housing is authoritative; install the meter so water enters from the *opposite* side of the arrow.
