# Troubleshooting

## No `/dev/tty.usb*` (or `/dev/cu.usbserial-*`) device appears when I plug in the board

- Try a different USB cable. Many "USB cables" are charge-only and don't carry data.
- macOS may need a USB-serial driver. The kit uses an FTDI chip; modern macOS includes a built-in driver but older versions or some FTDI variants need [FTDI's VCP driver](https://ftdichip.com/drivers/vcp-drivers/). For CH340-based boards (not this kit) install [WCH's macOS driver](https://www.wch.cn/downloads/CH34XSER_MAC_ZIP.html).
- Confirm at the OS level: `system_profiler SPUSBDataType | grep -A 5 -i "usb serial\|ftdi"`.
- On macOS you'll see both `/dev/tty.usbserial-*` and `/dev/cu.usbserial-*`. The `cu.*` form is the right one for outgoing serial use; `fth ports` lists what's available.

## The port appears but `fth scan` times out

- Wrong baud rate. Default is 9600; the board can be configured to 4800. Try `fth --port ... --baud 4800 scan`.
- The Windows eval SW is still holding the port from another session (on the same machine via a VM, etc.). Kill it or unplug-replug.
- Slow USB hub. Move the board to a direct port on the Mac.

## "No flow" error on every drink

**By far the most common cause: the flow meter is installed backwards.** The Sysko flow meter has a small **directional arrow** etched into its plastic housing. Water must enter from the side *opposite* the arrow — the arrow shows the *outlet* direction. The illustrations in the vendor's [`Evaluation Kit User Manual v018.pdf`](../../../FTH%20Controller/Datasheets/Evaluation%20Kit%20User%20Manual%20v018.pdf) can be ambiguous on which way the meter goes between pump and heater; **trust the arrow on the housing**, not the picture.

Symptoms when installed backwards:
- Pump runs and visibly moves water (cold-fill works fine)
- During a drink, `output_temperature` climbs as expected (heater is heating real flowing water)
- `volume_dosed_ml` stays at `0` for the whole shot
- Firmware aborts with `STATUS [error] No flow` after ~10 s

If you must keep working before fixing the wiring, switch volume control mode:
```bash
fth config set --volume-mode energy   # Q=m·c·dT estimate, unreliable for short shots
# or
fth config set --volume-mode none     # timed mode, assumes 1.7 mL/s — calibrate manually
```
See [`usage.md`](usage.md) Volume modes table for details.

## "No flow" persists even after correcting the arrow direction

- Visually confirm the impeller is spinning during a cold-fill — some flow meter housings are translucent enough to see this.
- Check the JST connector on the flow meter cable. Reseat it firmly on the controller PCB.
- Cross-check with the Windows eval SW (`FTH Controller Standalone.exe`). It talks the same protocol to the same firmware. If the Windows tool *also* shows zero flow, the issue is hardware-side (meter, wiring, or controller PCB input). If the Windows tool *does* show flow, file an issue — that would mean we're dropping flow-meter frames somewhere.

## `output_temperature` reads low / climbs slowly even though the heater is on

- Air bubbles in the heater. Run several `cold-fill` cycles to purge.
- Heater not connected to the high-power track (or only one track of a dual-track heater). Confirm with the vendor's diagram.
- The temperature sensor (NTC) is on the outlet, not the boiler core. A long cold pipe between the heater and the NTC will look like "the heater isn't warm".

## `volume_dosed_ml` jumps in big increments (10+ mL per frame)

You're probably in `energy` volume mode without the heater being in steady operation. The volume estimate is `Q / (c · ΔT)` — at low ΔT it's numerically unstable. Switch to `flow` mode (preferred) or `none` mode (predictable but unitless).

## Telemetry stream stops mid-shot

- The board emits `'B'` (bulk) frames only while a function is active. After a stop or natural completion, frames stop — by design.
- A protocol error (single corrupt frame) does not abort the stream. The receiver discards and re-syncs on the next `STX`. Check `invalid frame(s)` count in the summary line.

## Cold-fill produces no telemetry at all

Expected. Cold-fill (`'F'`) is pump-only and the firmware doesn't emit `'B'` frames for it. You will see exactly one status frame at the end:
```
STATUS [function] Function: Abort (ended)
```
That's the function self-terminating after its built-in duration (~5–6 s).

## Frames are received but checksum check fails

- The reference implementation seeds checksum at `'*'` (0x2A), XORs the data bytes, XORs the two ASCII length nibbles, remaps `0x02`/`0x03` collisions back to `'*'`. This reproduces every checksum example in `Instruction set v9.pdf` pages 3–9 except two (`'T'` and `'W'`, which appear to be PDF transcription typos — see [`../spec/protocol-v2-notes.md`](../spec/protocol-v2-notes.md)).
- If you see real-world checksum failures, capture the raw bytes and compare against `protocol-v2-notes.md`. The `invalid frame(s)` summary at the end of `drink`/`cold-fill`/`log` reports how many frames were rejected by the framer.

## Config writes appear to do nothing

- `'C'` writes the full 23-field block. `fth config set --desired-temp-c 92` is a *read-modify-write* — the library reads the current config first, modifies the one field, and writes it back. If the initial read fails silently, you could end up writing zeros. Run `fth scan` first to confirm the link is healthy.
- The firmware persists `'C'` writes to EEPROM. Power cycle does not clear them.
- If the eval kit is in a wedged state, `fth.factory_reset()` (Python API) or sending `'X'` directly will reset everything to defaults. **`'X'` wipes everything — use sparingly.**

## Mid-shot config writes seem to be ignored

This is the project's one outstanding open question. The firmware may only sample the config block at function start. Verify on your hardware:

1. Start a drink with target temp 90 °C.
2. Mid-shot, send a `'C'` to change target temp to 95 °C.
3. Look at `desired_temperature` in the next telemetry frame.

If it updates → mid-shot streaming works; recipes can do live curves. If it doesn't → break recipes into multiple drinks separated by `'S'`/`'D'` cycles (which still covers parameter sweeps cleanly).

## `pip install -e .` fails

`pyserial` is pure-Python; `typer` and `pydantic` have prebuilt wheels for all current Python versions on macOS. If you see compile errors, either pip is too old (`pip install --upgrade pip`) or your Python install itself is broken. Stock macOS Python 3.9 works fine.
