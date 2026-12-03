"""HEATS WATER. One 30 mL drink, preheat off, automatic stops, then restores the original settings.
Usage: python hot_water.py out.csv <target in 0.1 C> <pump in 0.1 %>   e.g. out.csv 850 600"""
import csv, os, signal, sys, time
from dataclasses import asdict, replace
from fth_controller.commands import Controller
from fth_controller.decode import decode_config, decode_status, decode_telemetry

ORIG = decode_config(b'c66028A007803B600C8200A56790101F42096320650120267231E320226')
TEST = replace(ORIG, desired_volume_ml=30, desired_temperature=int(sys.argv[2]), pump_intensity=int(sys.argv[3]), config_byte_1=ORIG.config_byte_1 & ~0b100)
assert 500 <= TEST.desired_temperature <= 950 and 520 <= TEST.pump_intensity <= 800
MAX_C, MAX_W = 93.0, 99999
MAX_S, NOFLOW_S, SILENT_S, FIRST_S = 20.0, 3.0, 1.0, 3.0
def term(*_): raise KeyboardInterrupt
signal.signal(signal.SIGTERM, term)
p = lambda *a: print(*a, flush=True)

with Controller(os.environ["FTH_PORT"]) as f:
    tr = f._transport
    if f.read_config() != ORIG: p("ABORT: board settings differ from saved originals; nothing changed"); sys.exit(1)
    ended = True; started = False; reason = None; rows = []
    try:
        f.write_config(TEST); time.sleep(0.3)
        if f.read_config() != TEST: raise RuntimeError("settings readback mismatch; not starting")
        p("test settings verified:", TEST.desired_volume_ml, "mL", TEST.desired_temperature_c, "C, pump", TEST.pump_intensity_pct, "%, preheat", bool(TEST.config_byte_1 & 4))
        started = True; ended = False; t0 = time.monotonic(); last = None; pump_on = None
        f.start_drink(); p(f"t={time.monotonic()-t0:.2f} drink ACKed")
        while not ended and reason is None:
            now = time.monotonic() - t0
            r = tr.poll_response()
            if r:
                st = decode_status(r) if r[:1] == b"S" else None
                p(f"t={now:.2f} {r!r} {st.label if st else ''}")
                if r == b"S0005": ended = True; break
                if st and st.category == "error": reason = "board error: " + st.label; break
            for raw in tr.iter_telemetry(timeout=0.05):
                x = decode_telemetry(raw); now = time.monotonic() - t0; last = now
                rows.append({"t_s": round(now, 3), **asdict(x)})
                if len(rows) % 3 == 1 or x.output_temperature_c > 90:
                    p(f"t={now:5.2f} pump {x.pump_intensity_pct:5.1f}% vol {x.volume_dosed_ml:3d} mL T {x.output_temperature_c:5.1f} C  {x.mains_current_ma:5d} mA {x.mains_voltage_v} V {x.mains_power_w:5d} W efast {x.e_fast_raw}")
                if x.pump_intensity > 0 and pump_on is None: pump_on = now
                if len(rows) == 1 and x.output_temperature_c > 35: reason = f"warm start, {x.output_temperature_c} C"
                elif x.output_temperature_c > MAX_C: reason = f"outlet {x.output_temperature_c} C"
                elif x.mains_power_w > MAX_W: reason = f"heater drew {x.mains_power_w} W"
                elif pump_on is not None and x.volume_dosed_ml == 0 and now - pump_on > NOFLOW_S: reason = "no flow measured"
                break
            now = time.monotonic() - t0
            if reason is None and now > MAX_S: reason = "time limit"
            if reason is None and last is None and now > FIRST_S: reason = "no telemetry"
            if reason is None and last is not None and now - last > SILENT_S: reason = "telemetry went silent"
    except BaseException as e:
        reason = f"exception {type(e).__name__}: {e}"
    if started and not ended:
        p("STOPPING:", reason)
        for _ in range(5):
            try: tr.send_data(b"S")
            except Exception as e: p("stop send failed:", e)
            end = time.monotonic() + 1
            while time.monotonic() < end and not ended:
                r = tr.wait_response(0.1)
                if r: p("reply", r); ended = r in (b"S0005", b"SOK")
            if ended: break
    elif reason: p("NOT STARTED:", reason)
    time.sleep(1.5)
    while (r := tr.poll_response()) is not None: p("late", r, decode_status(r).label if r[:1] == b"S" else "")
    if ended:
        for _ in range(3):
            try:
                f.write_config(ORIG); time.sleep(0.3)
                ok = f.read_config() == ORIG; p("original settings restored:", ok)
                if ok: break
            except Exception as e: p("restore failed:", e)
    else: p("!!! STOP NOT CONFIRMED - CUT MAINS POWER; settings not restored")
    p("frames", len(rows), "invalid", tr.invalid_frame_count)
    if rows:
        with open(sys.argv[1], "w", newline="") as fh:
            w = csv.DictWriter(fh, rows[0].keys()); w.writeheader(); w.writerows(rows)
