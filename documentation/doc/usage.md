# Using fth-controller

End-to-end hands-on guide. Assumes you have an FTH MkII evaluation kit (heater module, control PCB, pump, flow meter, USB cable) on macOS.

## 1. Install

Python 3.9+. Stock macOS Python works.

```bash
cd fth-controller-py
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

`pip install -e .` puts the `fth` CLI on your PATH and lets you iterate on the source without reinstalling.

## 2. Hook up the kit

Follow the vendor's [`Evaluation Kit User Manual v018.pdf`](../../../FTH%20Controller/Datasheets/Evaluation%20Kit%20User%20Manual%20v018.pdf) for wiring, water connections, and safety. Critical points:

- **All electronics are at mains potential** — keep them on an insulated base.
- **Protective Earth must be connected** to mains PE.
- **Flow meter direction matters!** There is an arrow on the meter's housing. Water must enter from the side *opposite* the arrow (the arrow shows the flow exit direction). If you install it backwards, the impeller still spins but no pulses reach the controller and the firmware will abort drinks with `No flow` after ~10 s. The illustrations in the vendor manual can be misleading on this point — trust the arrow on the housing.
- **Have a vessel under the spout** before any drink/hot-water test. Output water is ~90 °C.

## 3. Find the serial port

```bash
fth ports
```
Output looks like:
```
/dev/cu.usbserial-XXXXXXXX    USB-Serial Controller
/dev/cu.Bluetooth-Incoming-Port    n/a
```
Pick the `usbserial-*` (or `usbmodem-*`) device. To avoid passing `--port` every time, export it:
```bash
export FTH_PORT=/dev/cu.usbserial-XXXXXXXX
```
All commands below use the env var; equivalent to passing `--port /dev/cu.usbserial-XXXXXXXX` each time.

## 4. Probe the controller

```bash
fth scan
```
Expected output:
```
connected at /dev/cu.usbserial-XXXXXXXX @ 9600 — firmware: <version-string>
```

If this hangs or errors out, see [`troubleshooting.md`](troubleshooting.md).

## 5. Read the current config

```bash
fth config get
```
Prints all 23 fields with raw value + human units, plus the decoded volume determination mode. Look for the `desired_temperature`, `pump_intensity`, `desired_volume_ml`, and `-> volume mode` lines — these are what you'll be changing.

## 6. Prime the system: cold-fill

Before any heating, run a cold-fill to purge air. This drives the pump only — no heater current — so it's safe to repeat.

```bash
fth cold-fill --log /tmp/coldfill.csv
```
Expected:
```
cold fill ACKed
t=  5.85s  STATUS [function] Function: Abort (ended)
summary: 0 telemetry frame(s), 1 status frame(s), 0 invalid frame(s)
wrote /tmp/coldfill.csv (0 frame(s))
```
**Note**: cold-fill does not emit telemetry frames — the firmware only streams `'B'` (bulk) frames during drinks, hot-water, or steam. Cold-fill ends with a `Function: Abort (ended)` status when its built-in duration elapses (~5–6 s on this hardware). Run it 2–3 times if there's still air in the line.

## 7. Configure a first drink

Pick safe starting values. The example below: 30 mL at 90 °C, pump at 80 %, flow-meter-based volume control.

```bash
fth config set \
  --volume-mode flow \
  --desired-temp-c 90 \
  --pump-intensity-pct 80 \
  --volume-ml 30
```

Volume modes:

| Mode | Meaning | When to use |
|---|---|---|
| `flow` | Physical flow meter pulses count volume | **Default**: most accurate. Requires the flow meter to be wired correctly. |
| `energy` | Volume estimated from heater energy and ΔT: `Q = m·c·ΔT` | Diagnostic only. Unreliable for short shots — gives nonsense when heater hasn't reached steady state. |
| `none` | "Timed" mode — pumps for a fixed duration (firmware assumes ~1.7 mL/s) | Fallback when the flow meter isn't working. `desired_volume_ml` becomes a time knob, not a real mL value. |

Verify with `fth config get` — the bottom of the output shows `-> volume mode: flow`.

## 8. Run the drink with telemetry

```bash
fth drink --log /tmp/drink.csv
```
A typical drink looks like this on screen:
```
drink ACKed
t=  0.00s  STATUS [function-with-param] Start function: Drink (number 9)
t=  0.42s  pump  80.0%  vol   1 mL  T_out  18.8 C  I 8312 mA  P 1737 W
t=  0.89s  pump  80.0%  vol   5 mL  T_out  21.5 C  I 8360 mA  P 1763 W
t=  1.53s  pump  80.0%  vol  10 mL  T_out  31.9 C  I 8399 mA  P 1763 W
...
t=  7.35s  STATUS [function] Function: Abort (ended)
summary: 65 telemetry frame(s), 2 status frame(s), 0 invalid frame(s)
wrote /tmp/drink.csv (65 frame(s))
```

The CSV `/tmp/drink.csv` has the full per-frame trace:
```
t_s,pump_intensity,desired_volume_ml,volume_dosed_ml,desired_temperature,output_temperature,e_fast_raw,steel_current_raw,mains_current_ma,mains_voltage_v,mains_power_w
0.421,800,30,1,900,188,5,1325,8312,232,1737
...
```

Open it in your tool of choice (Excel, Python/pandas, gnuplot) to inspect the trace. Useful sanity checks:

- `volume_dosed_ml` should climb monotonically and hit ~`desired_volume_ml` at the end
- `output_temperature` should climb toward `desired_temperature` then sit around it as the PID converges
- `mains_power_w` peaks at the heater's nominal rating (~1700–1800 W for the 1800 W unit) and oscillates as PID modulates
- The function ends with `Function: Abort (ended)` — natural completion, not an error

## 9. Emergency abort

`Ctrl+C` in the drink terminal sends an `S` stop frame before exiting. If something looks wrong mid-shot, that's the safe response. Pulling the USB cable also works (the firmware will abort on its own once you re-open).

## 10. Steam (optional, **read warnings first**)

The kit can also generate steam. **Run steam only after** you've successfully completed cold-fill and drink, and after reading the steam safety checklist below.

### Safety checklist (the same the CLI shows when you forget `--yes`)

1. **Steam outlet must be unrestricted.** No brewer, no narrow nozzle, no cap. The eval kit's open PEF tube (without the supplied nozzle attachment) is the correct outlet. Steam vapour expands 1600× — 1 mL of water becomes 1.6 L of steam. Restricting the outlet builds dangerous pressure.
2. **Steam exits at ~130 °C** (default) with possible superheated water spits. Keep skin and face well clear. Direct the outlet downward into a heat-safe vessel placed at least 20 cm away.
3. **Set a short duration first.** The firmware default is 60 s of continuous steam. For a first test:
   ```bash
   fth config set --steam-timer-s 10
   ```
4. **Cold-fill the boiler before steaming** if it might be empty.
5. **Abort at any time** with `Ctrl+C` in the terminal or `fth stop` from another.

### Two steam modes

| Verb | Opcode | What the firmware does | When to use |
|---|---|---|---|
| `fth steam-pump --yes` | `'E'` | Holds steam temperature by modulating **pump-pulse timing**, heater power stays constant. Gentler on the heater. | First steam test. |
| `fth steam-power --yes` | `'G'` | Holds steam temperature by modulating **heater power**, pump pulse time stays constant. Faster temperature response. | Once you understand pump-mode behaviour. |

Both verbs require an explicit `--yes` flag. Without it the CLI prints the safety checklist and exits without sending anything to the controller.

### First steam test

```bash
# 1. Cold-fill if needed
fth cold-fill

# 2. Set a short duration (10 s) and enable preheat
#    Preheat warms the 3.5 mL of water already in the chamber to setpoint
#    BEFORE the pump starts pulsing — eliminates the initial water spray
#    that otherwise sprays out before the boiler reaches steam temperature.
fth config set --steam-timer-s 10 --preheat

# 3. Optionally set the steam temperature (130 °C = wet steam, default)
fth config set --steam-temp-c 130

# 4. Run pump-control steam with telemetry capture
fth steam-pump --yes --log /tmp/steam.csv
```

You should see telemetry frames during steam (the firmware emits `'B'` frames just like for drinks). The function ends naturally when `steam_timer` elapses, with a `Function: Abort (ended)` status.

### Tuning the preheat delay

If the steam still starts with a brief water phase, the preheat duration may be too short. The preheat time is computed as `(target_temp − current_temp) × multiplier`, where the multiplier lives in `flags` (bits 2–3): default 3.5, also 4.0 / 4.5 / 5.0 selectable. Increasing the multiplier extends preheat. This isn't exposed via a friendly CLI flag yet; for now use `fth config set` to write the raw `flags` byte, or open an issue if you need a `--preheat-multiplier` option.

### Controlling steam intensity

Four levers, from coarsest to finest:

1. **Heater track selection** (`--steam-power-track`): which heating tracks fire. Biggest single knob — switches the available wattage class.
   - `low` — low-power track only (min intensity, ≈400 W on a 1200 W unit)
   - `mid` — high-power track only (mid intensity, ≈800 W on a 1200 W unit)
   - `high` — both tracks (max intensity, full kit wattage; this is the firmware default)
2. **Steam temperature setpoint** (`--steam-temp-c`): 105 = barely-boiling wet steam, 130 = wet steam (default), 140+ = superheated/dry.
3. **Duration** (`--steam-timer-s`): firmware quantum 10 s, default 60 s.
4. **Steam mode**: `fth steam-pump` ('E') is gentler on the heater than `fth steam-power` ('G'); start with pump-control.

### Gentle steam

```bash
fth config set --steam-power-track low --steam-temp-c 110 --steam-timer-s 10 --preheat
fth config get | grep -E "steam|preheat|track"
fth steam-pump --yes --log /tmp/steam-gentle.csv
```

### Power sweep (characterise the envelope)

The `--track` flag on the steam verbs lets you change tracks per-run without two commands:

```bash
fth config set --steam-temp-c 130 --steam-timer-s 10 --preheat

fth steam-pump --yes --track low  --log /tmp/steam-low.csv
fth steam-pump --yes --track mid  --log /tmp/steam-mid.csv
fth steam-pump --yes --track high --log /tmp/steam-high.csv
```

Each run logs telemetry to its own CSV; compare `mains_power_w`, `output_temperature_c`, and steam delivery visually to characterise your kit's steam envelope.

## CLI reference

```bash
fth --help                    # top-level help, lists all verbs
fth <verb> --help             # detail per verb
fth ports                     # list candidate serial ports
fth scan                      # version handshake
fth config get                # dump all 23 fields with units
fth config set [options]      # read-modify-write selected fields
fth log --out X.csv -d 5      # passive telemetry capture (no command sent)
fth cold-fill [--log X.csv]   # pump-only fill, no heater
fth short-fill [--log X.csv]  # 1-second pump pulse
fth pump <0..1000> [--log]    # ad-hoc pump intensity (per-mille)
fth drink [--log X.csv]       # heated drink using persisted config
fth steam-pump --yes [--track LMH] [--log]   # steam, pump-pulse control (safety: --yes required)
fth steam-power --yes [--track LMH] [--log]  # steam, heater-power control (safety: --yes required)
fth stop                      # send S abort
fth run <recipe.json> [--out X.csv]  # play a recipe (timed config sequence)
```

`config set` options:
```
--pump-intensity-pct FLOAT    e.g. 80   → 80.0%
--desired-temp-c FLOAT        e.g. 92   → 92.0 °C
--volume-ml INT               e.g. 30   → 30 mL
--volume-mode {flow|energy|none}
--preheat / --no-preheat      preheat the 3.5 mL chamber water before pumping (recommended for steam)
--steam-power-track {low|mid|high}    heater track selection — biggest steam-power lever
--steam-timer-s INT           e.g. 10   → steam duration (firmware stores in 10s units)
--steam-temp-c INT            e.g. 130  → steam temperature setpoint
```

## Library usage

The CLI is a thin shell over the library. To drive the kit from Python directly:

```python
from dataclasses import replace
from fth_controller import Controller, VolumeMode
from fth_controller.decode import set_volume_mode

with Controller(port="/dev/cu.usbserial-XXXXXXXX") as fth:
    print("firmware:", fth.version())

    cfg = fth.read_config()
    cfg = replace(
        cfg,
        config_byte_1=set_volume_mode(cfg.config_byte_1, VolumeMode.FLOW),
        desired_temperature=900,   # 90.0 °C (0.1 °C units)
        pump_intensity=800,        # 80.0 %  (0.1 % units)
        desired_volume_ml=30,
    )
    fth.write_config(cfg)
    fth.start_drink()

    for sample in fth.telemetry(timeout=2.0):  # ends after 2 s silence
        print(f"t_out={sample.output_temperature_c:.1f}°C  "
              f"vol={sample.volume_dosed_ml}mL  "
              f"P={sample.mains_power_w}W")
```

## Recipes

A recipe is a timed sequence of config overrides. Example `/tmp/slow-ramp.json`:

```json
{
  "name": "Slow-ramp 90 °C, 30 mL",
  "initial_desired_temperature_c": 90.0,
  "initial_desired_volume_ml": 30,
  "initial_pump_intensity_pct": 50,
  "segments": [
    {"t_s": 3.0,  "pump_intensity_pct": 100},
    {"t_s": 10.0, "stop": true}
  ]
}
```

The `Player` writes the initial config, triggers `D` (drink), then at each segment's `t_s` writes another `C` to override fields. Run with:

```bash
fth run /tmp/slow-ramp.json --out /tmp/slow-ramp.csv
```

**Caveat — verified open question**: it's not yet confirmed whether the firmware applies mid-shot `'C'` config writes. Most CFG fields might be sampled only at function start. The pump intensity *may* update live; temperature setpoints probably don't. If you build multi-segment recipes, run them and inspect the telemetry CSV to see which fields actually change mid-shot before relying on it.

## Where to look next

- [`troubleshooting.md`](troubleshooting.md) — common failure modes and fixes (including the flowmeter direction issue)
- [`../spec/config-fields.md`](../spec/config-fields.md) — full 23-field table with units, defaults, bitfield layouts
- [`../spec/telemetry-fields.md`](../spec/telemetry-fields.md) — 10-field bulk telemetry format
- [`../spec/protocol-v2-notes.md`](../spec/protocol-v2-notes.md) — wire format, opcode catalog, status/error frame format
- [`maintenance.md`](maintenance.md) — dev setup, tests, how to extend the library
