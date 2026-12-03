# fth-controller

Python library and CLI for driving the **Ferro Techniek FTH MkII** coffee-machine evaluation kit from a MacBook over USB. A clean-room replacement for the vendor's Windows-only `FTH Controller Standalone.exe`.

Verified on real hardware: serial framing, version query, config read/write, cold-fill, drink with temperature control and flow-meter-driven volume dosing, telemetry capture at ~10 Hz, status/error frame decoding.

## Tested hardware

| Version | Firmware | Status |
|---|---|---|
| **FTH2-HP** (FTH-II, high pressure) | `01D501080000` | **Tested and working, 3 December 2026:** settings, cold-fill, hot water and steam. Do not use `fth pump` |
| FTH MkII evaluation kit | not recorded | Tested 12 May 2026: settings, cold-fill and hot water |

Results, logs, known limits and test scripts are in [`hardware-tests/`](hardware-tests/README.md). Read them before heating anything.

## Quickstart

```bash
# 1. Install (Python 3.9+; stock macOS Python works)
cd fth-controller-py
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"

# 2. Plug in the eval kit by USB and find its serial port
fth ports
# → /dev/cu.usbserial-XXXXXXXX    USB-Serial Controller
export FTH_PORT=/dev/cu.usbserial-XXXXXXXX    # so you can omit --port below

# 3. Confirm the controller responds
fth scan
# → connected at /dev/cu.usbserial-XXXXXXXX @ 9600 — firmware: <version>

# 4. Read the current 23-field config
fth config get

# 5. Run a cold-fill to prime the line (pump only, no heater)
fth cold-fill --log /tmp/coldfill.csv

# 6. Set up a small drink — 30 mL at 90 °C, 80 % pump, flow-meter volume control
fth config set --volume-mode flow --desired-temp-c 90 --pump-intensity-pct 80 --volume-ml 30

# 7. Run the drink with live telemetry logging
fth drink --log /tmp/drink.csv
```

While the drink runs, you'll see live frames on the terminal:
```
t=  1.31s  pump  80.0%  vol   9 mL  T_out  28.1 C  I 8489 mA  P 1774 W
```
and a CSV with the full telemetry trace at `/tmp/drink.csv`.

## Critical setup gotcha

The **flow meter has a directional arrow on its housing** — the water must enter from the side opposite the arrow. The illustrations in the vendor's eval-kit manual can be misleading; trust the arrow on the meter itself. A backwards-installed flow meter pumps water correctly but reports zero flow, and the firmware will safety-abort with a `No flow` error after ~10 seconds. See [`documentation/doc/troubleshooting.md`](documentation/doc/troubleshooting.md) if you hit this.

## Layout

| Path | Purpose |
|---|---|
| [`src/fth_controller/`](src/fth_controller/) | The library. `protocol.py` is the wire format; `decode.py` turns bytes into typed dataclasses; `transport.py` owns the serial port and RX thread; `commands.py` is the high-level `Controller` API; `recipe.py` plays timed config sequences; `cli.py` is the `fth` command-line front-end. |
| [`documentation/spec/`](documentation/spec/) | The protocol/config/telemetry contract the code is tested against. The first place to look when something on the wire isn't what you expected. |
| [`documentation/doc/`](documentation/doc/) | End-user manual, dev-setup, how-it-was-made narrative, troubleshooting. Start with [`documentation/doc/usage.md`](documentation/doc/usage.md) for hands-on instructions. |
| [`hardware-tests/`](hardware-tests/README.md) | Live test results, telemetry logs and scripts with automatic stops. |
| [`tests/`](tests/) | 102 unit tests, no hardware required. `pytest -q` runs them all in <0.05 s. |

## Vendor files (not included)

The vendor's manuals and software are proprietary, so they are not in this repo. The code does not need them to run. Keep these from the kit's USB stick at hand:

| File | What for |
|---|---|
| `Evaluation Kit User Manual v018.pdf` | Wiring, water connections and safety. **Read before powering on** |
| `122037XX FTH MkII HP Customer Data Sheet.19.pdf` | Limits for the high-pressure heater |
| `Instruction set v9.pdf`, `Protocol - v2.pdf` | Only for changing the protocol code. Known errors are listed in [`config-fields.md`](documentation/spec/config-fields.md) and [`protocol-v2-notes.md`](documentation/spec/protocol-v2-notes.md) |
| `FTH Controller Standalone.exe` | Optional Windows program for cross-checking |

## Safety notes

> **Warning: do not use `fth pump` on firmware `01D501080000`.** That board never replied to the pump command (`P`), so the pump may start even though `fth` reports an error. We could not confirm that `fth stop` switches it off again. Use `fth cold-fill` to move water without heat; it ends by itself after about 6 seconds. Check your version with `fth scan`, and keep the mains plug within reach.

This is mains-powered hardware that heats water to 90 °C+ and draws 8 A peak. Read the vendor's `Evaluation Kit User Manual v018.pdf` before powering it on. Keep a vessel under the spout for every drink/hot-water test. `Ctrl+C` sends a stop only while `fth drink --log <file>` is running. Without `--log` the command returns at once, so use `fth stop`.

## 3d Model for Holder
The custom 3d printed holder to evaluate the system is avaliable at OnShape: https://cad.onshape.com/documents/4791d074615be0aa1dad5626/w/4ab8939e48a6e9556be89e55/e/33e54971984c5675a45b2f59?renderMode=0&uiState=6a0433448c94df1e033d0a55