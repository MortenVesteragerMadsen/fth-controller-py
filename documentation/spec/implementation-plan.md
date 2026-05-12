# Python implementation of the FTH Controller for macOS

## Context

The FTH (Sysko) MkII controller is an espresso-machine evaluation board the user wants to use in a coffee project. The vendor ships only a Windows GUI (`FTH Controller Standalone.exe`). To experiment with temperature and pumping profiles from a MacBook, we want a Python implementation that exposes every control the eval SW does.

Feasibility verdict: **easy port**. The wire protocol is plain 8N1 ASCII over a virtual COM port (no Windows-specific drivers, no USB-HID, no signed firmware). The decompiled C# in `FTH Controller Standalone/` and the vendor docs in `FTH Controller/Datasheets/Protocol - v2.pdf` and `Instruction set v9.pdf` give us a complete spec.

Constraint worth flagging up-front: the firmware holds the temperature/pump *curves* internally. The PC writes scalar setpoints (target temp, target volume, pump %, PID gains, …) via the `C` config-write command and triggers built-in modes (`D` drink, `F` fill, `H` hot water, `E` steam). A "recipe" in our Python lib therefore = a timed sequence of config-writes (and optional mode triggers) the player streams to the board during a shot, plus a telemetry trace captured back. The user has agreed to cross-check behaviour against the Windows app.

## Wire protocol (verified against `Serial.cs`)

Frame layout, both directions:

```
STX(0x02) | LEN_HI_ASCII | LEN_LO_ASCII | DATA[0..LEN-1] | CHECKSUM | ETX(0x03)
```

- `LEN_HI/LEN_LO` are the high/low nibble of `len(DATA)` rendered as ASCII hex digits (`0-9`, `A-F`). Max DATA = 200 bytes.
- `CHECKSUM` = `'*' XOR LEN_HI XOR LEN_LO XOR (XOR of every DATA byte)`. If the result is `0x02` or `0x03`, it is replaced by `'*'` (0x2A). See `../../../FTH Controller Standalone/SerialCommunication/Serial.cs` lines 160-201 for the byte order in `SendRecord` and the seed-from-`'*'` rule in `Checksum`.
- Receiver discards a partial frame after 100 ms of inactivity (`Serial.cs:116`).
- Port settings: 8 data bits, 1 stop, no parity, no handshake. Baud rate is 9600 by default; the board also supports 4800 (and the eval SW exposes a `x`/`X` opcode pair to switch it, requiring a port reopen).

Telemetry frames use opcode `'B'` (0x42) with prefix `29B` and pack 10 little-endian 16-bit values as 4 ASCII hex nibbles each, decoded by `DecodeBulkRecord` (`Serial.cs:227-263`). Config readback (`'c'`) returns 23 fields in a 61-byte ASCII block, decoded by `DecodeConfig` (`Serial.cs:265-373`). Both decoders need to be ported.

The 23 config fields and their semantics (units, scaling) are listed in `FTH_Controller_main.cs` around the `DecodeConfig` consumer. Treat the decompiled C# as source of truth for ordering; treat `Datasheets/Protocol - v2.pdf` and `Instruction set v9.pdf` as source of truth for opcode purpose. First implementation step is to read both PDFs to confirm the meaning of opcodes the C# does not name clearly (`G`, `I`, `W`, baud-rate switch, etc.).

## Deliverable

A new project folder, `fth-controller-py/`, created **next to** the existing `FTH Controller/` and `FTH Controller Standalone/` directories inside `Coffee project/FHT Controller/`. The folder is a self-contained Python project: library + CLI, no GUI.

```
fth-controller-py/
  pyproject.toml          # deps: pyserial, typer, pydantic
  README.md               # short — points users to documentation/doc/
  .gitignore
  src/fth_controller/
    __init__.py
    transport.py          # SerialTransport: open/close, frame encode/decode, RX thread
    protocol.py           # Opcodes, Checksum, ByteToAscii/AsciiToDec, frame builder
    decode.py             # DecodeBulkRecord, DecodeConfig -> typed dataclasses
    commands.py           # High-level Controller: get_version(), read_config(),
                          #   write_config(**kw), start_drink(), start_fill(),
                          #   start_hot_water(), start_steam(), stop(), set_baud()
    telemetry.py          # TelemetryStream: iterator of decoded B-frames
    recipe.py             # Recipe model (segments: t, target_temp, pump_pct,
                          #   trigger?), JSON load/save, Player that streams writes
    cli.py                # `fth scan`, `fth status`, `fth config get/set`,
                          #   `fth run <recipe.json>`, `fth log <out.csv>`
  tests/
    test_framing.py       # round-trip frames against captures from Windows tool
    test_decode.py        # fixtures from real B-frames / config blocks
  documentation/
    spec/
      implementation-plan.md     # this plan, copied verbatim — the contract
      protocol-v2-notes.md       # reconciled opcode + field table from
                                 # decompiled C# + Datasheets/Protocol - v2.pdf
                                 # + Instruction set v9.pdf
      config-fields.md           # the 23 ConfigList fields, units, ranges
      telemetry-fields.md        # the 10 B-frame fields, units, scaling
    doc/
      README.md                  # entry point: what this is, who it's for
      how-it-was-made.md         # narrative: source materials (decompiled
                                 # eval SW + datasheets), how the protocol
                                 # was reverse-engineered, design choices,
                                 # known unknowns
      maintenance.md             # dev setup (python -m venv, pip install -e .),
                                 # test commands, where to add a new opcode,
                                 # how to capture & add a new frame fixture,
                                 # release/tagging convention
      usage.md                   # end-user manual: connect on macOS,
                                 # `fth scan`, read/write config,
                                 # run a recipe, log telemetry, recipe JSON
                                 # schema with examples
      troubleshooting.md         # no /dev/tty.usb*, CRC failures, baud
                                 # mismatch, mid-shot writes ignored, etc.
```

`documentation/spec/implementation-plan.md` is the durable copy of this plan and the contract for implementation. `documentation/doc/` is written after each meaningful slice of work lands — never speculatively — so it reflects what actually exists. Both folders live inside the project so the docs travel with the code.

## Critical files to port

| Python module | C# source | What to lift |
|---|---|---|
| `transport.py` | `Serial.cs:106-202` | `ReadBytes` state machine (STX/ETX framing, 100 ms timeout, checksum verify); `SendRecord` byte layout |
| `protocol.py` | `Serial.cs:217-407` | `Checksum`, `ByteToAsci`, `AsciToDec`. Don't reinvent — match exactly. |
| `decode.py` | `Serial.cs:227-373` | `DecodeBulkRecord` (10× telemetry), `DecodeConfig` (23 fields). Field names come from `FTH_Controller_main.cs` (search for `ConfigList[`). |
| `commands.py` | `FTH_Controller_main.cs` (search for `SendRecord` and char-array constructions starting with `'v'`, `'c'`, `'C'`, `'D'`, `'F'`, `'H'`, `'E'`, `'S'`, `'x'`, `'X'`) | Each user-facing command and its response opcode + ACK/NACK format (`OK`/`NO` at bytes 3-4). |
| `recipe.py` | `cDrink.cs`, `cTimedFunction.cs` | Field list for what's worth logging per shot; the timing model itself is new — the eval SW doesn't do timed setpoint streaming. |

## Recipe model

```json
{
  "name": "Slayer-style 92C with declining pressure",
  "volume_ml": 36,
  "segments": [
    {"t_s": 0.0,  "pump_pct": 30, "temp_c": 93.0},
    {"t_s": 8.0,  "pump_pct": 100},
    {"t_s": 18.0, "pump_pct": 70,  "temp_c": 92.0},
    {"t_s": 30.0, "stop": true}
  ]
}
```

The `Player` opens the transport, writes initial config (`C`), triggers `D` (drink), then on a wall-clock loop issues `C` writes at each segment's `t_s` and finally `S` (stop). Telemetry frames are captured in parallel into a CSV alongside the recipe trace. Whether mid-shot `C` writes are honoured by the firmware is the one open question — the user will validate this against the Windows tool (see Verification).

## Verification

1. **Static**: unit tests for `Checksum`, `ByteToAscii`/`AsciiToDec`, and frame round-trip using a hand-crafted version-query frame whose bytes are computed by hand from the spec.
2. **Loopback against the Windows eval SW**: connect the eval kit, run the Windows tool, sniff the COM traffic (e.g. with `socat -d -d -x` on a separate Mac or `Free Serial Port Monitor` on Windows). Capture: version handshake, a config read, a config write that changes target temp, a drink trigger and the resulting B-frames, a stop. Replay each captured frame from Python's `transport.py` and assert byte-equality.
3. **Live on the Mac**: `ls /dev/tty.usb*` to find the device. `fth scan` opens the port at 9600 8N1, sends `v`, prints the firmware version. Then `fth config get` to dump the 23 fields, `fth config set --temp 92.0`, `fth status` to see live B-frames. Run a 2-segment recipe and capture telemetry to CSV; compare the temperature trace to what the Windows tool reports for the same setpoints.
4. **Mid-shot setpoint streaming smoke test** (the unknown): trigger a drink with one initial config, wait 5 s, send a `C` that changes pump % by 30 points, observe the B-frame `pump intensity` field. If the firmware ignores mid-shot writes, fall back to "one config per shot" recipes (still useful — covers temperature/pressure scans across many shots).

## First implementation step

1. Create the `fth-controller-py/` project skeleton (folders, empty `pyproject.toml`, empty modules, empty docs).
2. Copy this plan verbatim to `fth-controller-py/documentation/spec/implementation-plan.md`.
3. Read `FTH Controller/Datasheets/Protocol - v2.pdf` and `Instruction set v9.pdf` end-to-end and reconcile against the opcode table extracted from the C#. Write the reconciled tables into `documentation/spec/protocol-v2-notes.md`, `config-fields.md`, and `telemetry-fields.md`. These become the spec the Python code is tested against.
4. Implement `protocol.py` (pure functions, fully unit-tested) before touching the serial port.
