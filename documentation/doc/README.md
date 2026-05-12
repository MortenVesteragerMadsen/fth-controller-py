# fth-controller documentation

`fth-controller` is a Python library and CLI for driving the **Ferro Techniek FTH MkII** coffee-machine evaluation kit from a MacBook over USB. It is a clean-room replacement for the vendor's Windows-only `FTH Controller Standalone.exe`, built from the published `Protocol - v2.pdf` and `Instruction set v9.pdf` and a decompile of the eval binary, then verified on real hardware.

## When to use this

- You have an FTH eval kit on a Mac (or any non-Windows machine — Linux works too) and want to script the controller.
- You want to author and replay timed temperature/pump recipes and log telemetry to CSV.
- You want to integrate the controller into a larger Python pipeline (Jupyter notebooks, data analysis, automated bench tests).

## When **not** to use this

- You only need to run the vendor's predefined drink modes — the Windows app handles that.
- You need sub-millisecond timing precision — the protocol is ~10 Hz telemetry, ~100 ms inter-byte windows.

## Document index

Start here:
- [`usage.md`](usage.md) — **end-user manual** with step-by-step instructions: install, find the serial port, prime the system, configure a drink, run it with telemetry capture. Read this first.

Reference:
- [`troubleshooting.md`](troubleshooting.md) — common failure modes and fixes. Includes the **flow-meter direction lesson** that bit us during initial bring-up.
- [`maintenance.md`](maintenance.md) — dev setup, test commands, how to add a new opcode or telemetry field, how to capture fixtures from the Windows tool.
- [`how-it-was-made.md`](how-it-was-made.md) — narrative of how this library was built: source materials, decisions, what was reverse-engineered vs read off, and the live-hardware bring-up that uncovered a few PDF typos.

Specification (the contract the code is tested against):
- [`../spec/implementation-plan.md`](../spec/implementation-plan.md) — original design and roadmap (now largely implemented).
- [`../spec/protocol-v2-notes.md`](../spec/protocol-v2-notes.md) — wire format, opcode catalog, status/error frame format.
- [`../spec/config-fields.md`](../spec/config-fields.md) — all 23 config fields with units, defaults, bitfield layouts.
- [`../spec/telemetry-fields.md`](../spec/telemetry-fields.md) — 10-field bulk telemetry layout, byte ordering, units.

These documents reflect what the code **actually does** as of the most recent commit — not aspirational features. Anything still open is called out explicitly.
