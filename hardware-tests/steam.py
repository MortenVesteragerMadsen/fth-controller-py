"""MAKES STEAM. 120 C for 10 s in pump-control mode, automatic stops, restores the original settings, short refill.
Usage: python steam.py out.csv"""
import csv, os, signal, sys, time
from dataclasses import asdict, replace
from fth_controller.commands import Controller
from fth_controller.decode import decode_config, decode_status, decode_telemetry
ORIG = decode_config(b'c66028A007803B600C8200A56790101F42096320650120267231E320226')
TEST = replace(ORIG, steam_temperature_c=120, steam_timer=1)
MAX_C, MAX_EFAST, MAX_S, NOFLOW_S, SILENT_S, FIRST_S = 140.0, 150, 25.0, 9.0, 2.0, 3.0
def term(*_): raise KeyboardInterrupt
signal.signal(signal.SIGTERM, term)
p = lambda *a: print(*a, flush=True)
with Controller(os.environ["FTH_PORT"]) as f:
    tr = f._transport
    if f.read_config() != ORIG: p("ABORT: settings differ from originals"); sys.exit(1)
    ended, started, reason, rows, fault = True, False, None, [], False
    try:
        f.write_config(TEST); time.sleep(0.3)
        if f.read_config() != TEST: raise RuntimeError("settings readback mismatch; not starting")
        p("verified: steam 120 C, 10 s, pump-control")
        started, ended = True, False; t0 = time.monotonic(); last = heat_on = None
        f.steam_pump_control(); p(f"t={time.monotonic()-t0:.2f} steam ACKed")
        while not ended and reason is None:
            r = tr.poll_response()
            if r:
                st = decode_status(r) if r[:1] == b"S" else None
                p(f"t={time.monotonic()-t0:.2f} {r!r} {st.label if st else ''}")
                if r == b"S0005": ended = True; break
                if st and st.category == "error": reason, fault = "board error: " + st.label, True; break
            for raw in tr.iter_telemetry(timeout=0.05):
                x = decode_telemetry(raw); now = last = time.monotonic() - t0
                rows.append({"t_s": round(now, 3), **asdict(x)})
                if len(rows) % 4 == 1: p(f"t={now:5.2f} pump {x.pump_intensity_pct:5.1f}% vol {x.volume_dosed_ml:3d} mL T {x.output_temperature_c:5.1f} C {x.mains_power_w:5d} W efast {x.e_fast_raw}")
                if heat_on is None: heat_on = now  # from first frame: power reads 0 W during preheat
                if x.output_temperature_c > MAX_C: reason = f"outlet {x.output_temperature_c} C"
                elif x.e_fast_raw > MAX_EFAST: reason = f"e-fast {x.e_fast_raw}"
                elif heat_on is not None and x.volume_dosed_ml == 0 and now - heat_on > NOFLOW_S: reason, fault = "no flow measured", True
                break
            now = time.monotonic() - t0
            if reason is None and now > MAX_S: reason = "time limit"
            if reason is None and last is None and now > FIRST_S: reason, fault = "no telemetry", True
            if reason is None and last is not None and now - last > SILENT_S: reason, fault = "telemetry went silent", True
    except BaseException as e: reason, fault = f"exception {type(e).__name__}: {e}", True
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
                f.write_config(ORIG); time.sleep(0.3); ok = f.read_config() == ORIG
                p("original settings restored:", ok)
                if ok: break
            except Exception as e: p("restore failed:", e)
        if started and not fault:
            time.sleep(5)
            try:
                f.short_fill(); p("short fill (1 s, no heat) ACKed"); end = time.monotonic() + 4
                while time.monotonic() < end:
                    r = tr.wait_response(0.1)
                    if r: p("short fill:", r)
                    if r == b"S0005": break
                else: tr.send_data(b"S"); p("stop sent; reply", tr.wait_response(1))
            except Exception as e: p("short fill problem:", e); tr.send_data(b"S"); p("stop reply", tr.wait_response(1))
    else: p("!!! STOP NOT CONFIRMED - CUT MAINS POWER")
    p("frames", len(rows), "invalid", tr.invalid_frame_count)
    if rows:
        with open(sys.argv[1], "w", newline="") as fh:
            w = csv.DictWriter(fh, rows[0].keys()); w.writeheader(); w.writerows(rows)
