# Hardware tests: FTH2-HP, 3 December 2026

Live tests of `fth-controller` on one **FTH2-HP** kit (FTH-II, high-pressure version), run from a Mac over USB.

**Result: the code works with the FTH2-HP** for version, settings, cold-fill, hot water and steam. `fth pump` is the exception, see below.

| | |
|---|---|
| Firmware reply (`fth scan`) | `01D501080000` |
| USB / baud rate | FTDI FT232R, 9600 |
| Mains | 50 Hz, about 210 V as reported by the board |
| Delivered settings | [`new-board-config.txt`](../new-board-config.txt) |

## What was tested

| Function | Result |
|---|---|
| Read version and all 23 settings | Works, no corrupt messages |
| Write settings and read them back | Works. Targets below 10 °C are stored as 10 °C |
| Cold-fill | Works, ends by itself after about 5.6 s |
| Hot water (drink) | Works, ends by itself at the metered volume |
| Steam, pump-control mode | Works, ends by itself |
| Stop during a drink | Works |
| `fth pump` | **No reply from the board. Do not use** |
| Drink 2, hot-water mode (`W`), steam power-control, recipes, factory reset | Not tested |

## Runs

All drinks were set to 30 mL on the flow meter.

| Log | Target | Pump | Preheat | Peak | Outcome |
|---|---|---|---|---|---|
| [1](logs/1-hot-60C-pump65-no-flow.csv) | 60 °C | 65 % | on | 70.9 °C | Stopped by the script: flow meter was fitted backwards and read 0 mL |
| [2](logs/2-hot-60C-pump65.csv) | 60 °C | 65 % | on | 71.3 °C | Complete, flow meter turned around |
| [3](logs/3-hot-85C-pump52-stopped.csv) | 85 °C | 52 % | off | 94.4 °C | Stopped by the script after 3.4 s, still rising. Started warm (41 °C) |
| [4](logs/4-hot-85C-pump60.csv) | 85 °C | 60 % | off | 91.5 °C | **Complete, ended at 85.6 °C. Best hot-water setting so far** |
| [5](logs/5-hot-92C-pump59-stopped.csv) | 92 °C | 59 % | off | 96.2 °C | Stopped by the script at its 96 °C limit |
| [6](logs/6-steam-120C-10s.csv) | Steam 120 °C, 10 s | 30 → 21 % | on | about 136 °C | **Complete, settled at about 126 °C** |

## Know before you run it

- **Do not use `fth pump`.** The board never replied to it, and we could not confirm that stop works afterwards.
- **Do not run the delivered settings as they are.** They are 120 mL at 95 °C, and steam at 150 °C for 60 s. Both are hotter than anything completed here.
- **There is no unheated drink.** The heater starts even when the target is below the water temperature. Only cold-fill and short-fill are heat-free.
- **Hot water overshoots** its target by 6 to 11 °C. The heater runs near full power, so pump speed mostly sets the temperature: slower is hotter.
- **The heater is specified for water up to 97 °C.** Do not aim for a 100 °C boil.
- **Check the flow meter's arrow.** It must point the way the water flows.
- **Cool the heater between runs** with a cold-fill. The first water out can be very hot.

## Open questions

1. **Volume:** the heat balance suggests 1.5 to 1.8 times more water than the meter reports. The board is set to 2.1 pulses/mL, and the vendor software defaults to 1.2. Weigh a drink to settle it.
2. **Overshoot:** next idea is 59 % pump with a target of about 82 °C.
3. **Start messages:** "steam started" (`S0006…`) and "hot water started" (`S0008…`) are shown as "unrecognised". This only affects the display.

## Scripts

These run one test each and stop on overheating, missing flow, board errors, lost readings or a time limit. They need the package installed (see the main [README](../README.md)) and `FTH_PORT` set. Stop commands go over USB, so also stay within reach of the mains plug.

```bash
python hardware-tests/coldfill.py                                # pump only
python hardware-tests/hot_water.py out.csv 850 600               # HEATS: 85.0 °C, 60.0 % pump
python hardware-tests/steam.py out.csv                           # STEAM: 120 °C for 10 s
```

`hot_water.py` and `steam.py` write test settings, then restore the delivered ones. They only start if the board's settings match `new-board-config.txt`, so on another board you must first replace `ORIG` in the script with that board's own settings.

The scripts were tidied up after the live runs: the hot-water limit is now 93 °C, and the steam "no water" check starts earlier. Those versions were checked by replaying the logs, not on the board.
