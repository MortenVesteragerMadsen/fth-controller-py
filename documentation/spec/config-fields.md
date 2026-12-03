# Config fields (commands `'c'` read / `'C'` write)

23 fields, total raw size **28 bytes**, ASCII-hex-encoded on the wire = **56 chars** of payload (plus the leading opcode + a 2-char internal length the firmware emits — read frames are 58 chars after the opcode, 61 chars total `DATA` including the `'29c'` framing prefix used by the C# decoder; write frames are 50 chars after `'C'` for `n=51` total).

Per-field encoding when **writing** (`'C'` command): each byte is sent as 2 ASCII hex chars high-nibble-first; multi-byte (uint16) fields are sent **big-endian** (high byte first, then low byte). Reading (`'c'` response) uses the same encoding decoded by the byte-pair-swapped scheme in `Serial.cs:265-373` — verify the read/write directions are symmetric during the first capture session against the Windows tool.

Indices match `ConfigList[i]` in the decompiled `FTH_Controller_main.cs` and the order in `Instruction set v9.pdf` page 5.

| # | Name | Size | Units / scaling | Range | Default | Notes |
|---|---|---|---|---|---|---|
| 0 | Config byte 1 | u8 | bitfield | 0-255 | 126 | b0-1 = volume determination, b2 = preheat, b3-4 = steam track, b5-7 = baud rate (see below) |
| 1 | Pump intensity | u16 | 0.1 % | 0-1000 | 800 | 1000 = 100 % |
| 2 | Desired volume | u16 | 1 mL | 0-1000 | 60 | |
| 3 | Desired temperature | u16 | 0.1 °C | 0-1000 | 950 | 1000 = 100 °C |
| 4 | Input temperature | u16 | 0.1 °C | 0-1000 | 200 | inlet/cold-water side |
| 5 | P (PID #1) | u8 | 100 = 1.0 | 0-255 | 44 | |
| 6 | I (PID #1) | u8 | 100 = 0.1 | 0-255 | 86 | i.e. 1 unit = 0.001 |
| 7 | D (PID #1) | u8 | 100 = 1.0 | 0-255 | 20 | |
| 8 | Flow-meter pulses (`flow_meter_pulses`) | u8 | pulses/mL: raw > 100 = (raw − 100) / 10, else raw | 0-255 | 112 (vendor SW) | The PDF calls this "Delta time" (100 = 1.0 s, default 8); see below |
| 9 | Epsilon I | u8 | 100 = 100 | 0-255 | 1 | I-term clamp |
| 10 | Lower pump limit | u16 | 0.1 % | 0-1000 | 500 | floor for PID-driven pump output |
| 11 | Flags | u8 | bitfield | 0-255 | 0 | b2-3 = preheat multiplier, b4 = 25 Hz pump (see below) |
| 12 | Steam temperature | u8 | °C | 0-255 | 130 | |
| 13 | Frequency | u8 | 50/60 (read only) | — | 255 | mains frequency probe |
| 14 | Steam timer | u8 | ×10 s | 0-255 | 6 | so default = 60 s |
| 15 | Power | u8 | 1 = 1 % | 0-100 | 90 (vendor SW) | The PDF lists 0-255, default 255; see below |
| 16 | P (PID #2) | u8 | 100 = 1.0 | 0-255 | 16 | for `'H'` drink-2 mode |
| 17 | I (PID #2) | u8 | 100 = 0.1 | 0-255 | 2 | |
| 18 | D (PID #2) | u8 | 100 = 1.0 | 0-255 | 165 | |
| 19 | Pump pulse time | u8 | ×10 ms | 0-255 | 40 | used by steam mode `'G'` |
| 20 | E-fast limit | u8 | ×10 | 0-255 | 30 | E-fast = fast-response heating element |
| 21 | Drink 2 pump intensity | u8 | 1 = 1 % | 0-100 | 50 | listed as "Spare4" on the read-side table |
| 22 | Pump intensity (2nd) | u16 | 0.1 % | 0-1000 | 725 | secondary pump setpoint (drink-2 / second stage) |

## Fields where the PDF and the vendor software disagree

`Instruction set v9.pdf` page 5 is out of date for two fields. We follow the vendor software (`ConfigForm.cs`), and the values read from a live board on 2026-12-03 (firmware reply `01D501080000`) fit it:

- **Field 8** is shown by the vendor software as "Flow meter pulses/ml", not the PID delta time. That board holds `121` = 2.1 pulses/mL. Do not write the PDF default of `8`: it would be read as 8 pulses/mL and throw off volume dosing.
- **Field 15** is capped at 100 by the vendor software and shown as "Power" without a unit. We read it as a percentage (inferred from the 1–100 range). That board holds `80`.

The same board has bit 5 of `Flags` set (`32`), which the PDF lists as spare. Its meaning is unknown; preserve it.

## Config byte 1 (field #0) bit layout

| Bits | Field | Encoding |
|---|---|---|
| 0-1 | Volume determination | `00` = not determined (timer counter), `01` = energy estimate `Q = m·c·dT`, `10` = flow meter, `11` = n/a |
| 2 | Preheat | `0` = off, `1` = preheat element before pump starts |
| 3-4 | Steam power track | `00` = both tracks, `01` = low-power track, `10` = high-power track, `11` = both |
| 5-7 | Baud rate | `000` = 1200, `001` = 2400, `010` = 4800, `011` = 9600 (default), `100` = 14400, `101` = 19200, `110` = 38400, `111` = 57600 |

## Flags (field #11) bit layout

| Bits | Field | Encoding |
|---|---|---|
| 0-1 | Spare | — |
| 2-3 | Preheat multiplier | `00` = 3.5, `01` = 4.0, `10` = 4.5, `11` = 5.0. Preheat timer = (temperature delta) × multiplier |
| 4 | Pump frequency | `0` = 50 Hz, `1` = 25 Hz |
| 5-7 | Spare | — |
