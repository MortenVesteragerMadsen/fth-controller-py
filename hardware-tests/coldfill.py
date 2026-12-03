"""One cold-fill (pump only, no heat), with a stop after 10 s. Usage: python coldfill.py"""
import os,sys,time
from fth_controller.commands import Controller
with Controller(os.environ["FTH_PORT"]) as f:
    print("firmware", f.version(), flush=True); t0=time.monotonic(); ended=False
    try:
        f.cold_fill()
        while time.monotonic()-t0<10 and not ended:
            r=f._transport.wait_response(0.1)
            if r: print(f"t={time.monotonic()-t0:.2f}", r, flush=True); ended = r==b"S0005"
    finally:
        if not ended:
            try: f.stop()
            except Exception as e: print("stop reply", e)
sys.exit(0 if ended else 1)
