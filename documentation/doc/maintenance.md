# Maintaining fth-controller

## Dev setup

Python 3.9+ (stock macOS works; 3.11 or newer recommended). From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Editable install gives you the `fth` CLI on `$PATH` and lets you iterate on the source without reinstalling.

## Running tests

```bash
pytest -q
```

Tests live in `tests/`. They are pure — no serial port required. Frame round-trip tests use captures from the Windows eval SW stored as hex strings in the test files (when we have them — early in the project, fixtures are hand-rolled).

## Layering

```
cli.py        ──▶ commands.Controller ──▶ transport.SerialTransport ──▶ pyserial
recipe.py     ──▶ commands.Controller                                   │
                                                                        │
                                              decode.py ◀── protocol.py ┘
                                              (pure)      (pure)
```

`protocol.py` and `decode.py` are pure functions — no I/O, fully unit-testable. `transport.py` owns the `pyserial` instance and the RX background thread. `commands.py` is the user-facing wrapper that turns method calls into frames and decodes replies. `recipe.py` plays a JSON-defined schedule on top of `commands.py`. `cli.py` is a thin Typer shell around the library.

## Adding a new opcode

1. Add the opcode + ASCII payload format to `documentation/spec/protocol-v2-notes.md` (Command catalog table). Capture-and-verify against the Windows tool if at all possible.
2. Add a constant in `src/fth_controller/protocol.py`:
   ```python
   class Opcode:
       VERSION = b'v'
       READ_CONFIG = b'c'
       # ...
       NEW_THING = b'?'
   ```
3. Add a method to `commands.Controller`. Keep it terse — build the payload, call `self._transport.send_frame(...)`, read back the reply via the response queue, return a typed result.
4. Add a unit test that round-trips the encoded frame through `protocol.encode_frame` / `decode_frame`.

## Adding a new telemetry field

The 10-field telemetry frame is fixed by the firmware — you cannot add fields. If a new firmware variant adds fields, update `documentation/spec/telemetry-fields.md` first, then bump the decoder in `src/fth_controller/decode.py` and the dataclass in `src/fth_controller/telemetry.py`. Add a fixture test in `tests/test_decode.py` using a real captured frame.

## Capturing fixtures from the Windows eval SW

Goal: byte-accurate captures of real frames to lock down test fixtures.

- On Windows: use Device Monitoring Studio, Free Serial Port Monitor, or `portmon` to sniff the COM port. Run the eval SW, perform the action (e.g. read config, change target temp, trigger a drink). Save the capture as hex.
- On Mac with a USB-to-USB man-in-the-middle: `socat -d -d -x PTY,raw,echo=0,link=/tmp/fakefth PTY,raw,echo=0,link=/tmp/fakepc` and run a hex tee. This is overkill for first development; prefer the Windows route.

Copy the hex bytes into `tests/test_decode.py` (or a new `tests/fixtures/` directory) and write an assertion.

## Versioning

Pre-1.0 the API is unstable; bump `pyproject.toml` `version` for every meaningful release. After the protocol is fully verified on hardware and the recipe feature is stable, tag `1.0.0`. Use [semver](https://semver.org/) afterwards.

## What lives where

| Question | File |
|---|---|
| What does opcode `'X'` mean? | `documentation/spec/protocol-v2-notes.md` |
| What unit is config field 5? | `documentation/spec/config-fields.md` |
| What unit is telemetry field 6? | `documentation/spec/telemetry-fields.md` |
| How does the checksum work? | `src/fth_controller/protocol.py` (`checksum()`); spec in `documentation/spec/protocol-v2-notes.md` |
| How is the RX loop framed? | `src/fth_controller/transport.py` |
| Where do I add a CLI verb? | `src/fth_controller/cli.py` |
| Where do I document a new feature? | `documentation/doc/usage.md` (user-facing) and bump `documentation/doc/README.md` if scope shifts |
