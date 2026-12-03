"""Command-line interface for fth-controller.

Verbs:
    fth scan                   — probe the firmware version
    fth ports                  — list candidate serial ports
    fth config get             — dump the 23 config fields
    fth config set --temp ... --pump ...   — write selected fields
    fth log --out shot.csv     — stream telemetry to CSV until interrupted
    fth run <recipe.json> --out shot.csv   — replay a recipe
    fth stop                   — send abort
    fth pump <permille>        — run pump at intensity (0..1000)
    fth drink                  — start drink with current config
"""

from __future__ import annotations

import csv
import logging
from dataclasses import asdict, fields
from pathlib import Path
from typing import Optional

import typer

from . import __version__
from .commands import CommandError, Controller
from .decode import (
    SteamPowerTrack,
    VolumeMode,
    decode_flow_meter_pulses,
    decode_status,
    get_preheat,
    get_steam_power_track,
    get_volume_mode,
    set_preheat,
    set_steam_power_track,
    set_volume_mode,
)
from .protocol import FrameError
from .recipe import TELEMETRY_CSV_COLUMNS, Player, Recipe


# Field display: maps raw u8/u16 values to human-readable strings with units.
# Fields not listed display as plain integers.
def _display_value(field_name: str, value: int) -> str:
    if field_name in {"pump_intensity", "lower_pump_limit", "pump_intensity_2"}:
        return f"{value} ({value / 10:.1f} %)"
    if field_name in {"desired_temperature", "input_temperature"}:
        return f"{value} ({value / 10:.1f} °C)"
    if field_name == "steam_timer":
        return f"{value} ({value * 10} s)"
    if field_name == "pump_pulse_time":
        return f"{value} ({value * 10} ms)"
    if field_name == "e_fast_limit":
        return f"{value} ({value * 10})"
    if field_name == "drink_2_pump_intensity":
        return f"{value} ({value} %)"
    if field_name == "steam_temperature_c":
        return f"{value} (°C)"
    if field_name == "desired_volume_ml":
        return f"{value} (mL)"
    if field_name == "flow_meter_pulses":
        return f"{value} ({decode_flow_meter_pulses(value):.1f} pulses/mL)"
    if field_name == "power" and value <= 100:
        return f"{value} ({value} %)"
    return str(value)

app = typer.Typer(add_completion=False, no_args_is_help=True)
config_app = typer.Typer(help="Read/write the 23-field config block.")
app.add_typer(config_app, name="config")


def _make_controller(port: str, baud: int) -> Controller:
    try:
        return Controller(port=port, baudrate=baud)
    except Exception as e:
        typer.echo(f"failed to open {port} @ {baud}: {e}", err=True)
        raise typer.Exit(code=1) from e


@app.callback()
def main(
    ctx: typer.Context,
    port: Optional[str] = typer.Option(None, "--port", "-p", envvar="FTH_PORT", help="Serial port path, e.g. /dev/tty.usbserial-XYZ"),
    baud: int = typer.Option(9600, "--baud", "-b", help="Baud rate (default 9600)"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Python control of the Sysko FTH MkII evaluation board."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    ctx.obj = {"port": port, "baud": baud}


def _require_port(ctx: typer.Context) -> str:
    port = ctx.obj.get("port")
    if not port:
        typer.echo("error: --port (or FTH_PORT) is required for this command", err=True)
        raise typer.Exit(code=1)
    return port


@app.command()
def version() -> None:
    """Print the library version."""
    typer.echo(__version__)


@app.command()
def ports() -> None:
    """List candidate USB serial ports on this machine."""
    from serial.tools import list_ports

    found = list(list_ports.comports())
    if not found:
        typer.echo("no serial ports detected", err=True)
        raise typer.Exit(code=1)
    for p in found:
        typer.echo(f"{p.device}\t{p.description}")


@app.command()
def scan(ctx: typer.Context) -> None:
    """Probe the firmware version on the connected board."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        try:
            v = fth.version()
            typer.echo(f"connected at {fth.port} @ {fth.baudrate} — firmware: {v}")
        except CommandError as e:
            typer.echo(f"scan failed: {e}", err=True)
            raise typer.Exit(code=1) from e


@config_app.command("get")
def config_get(ctx: typer.Context) -> None:
    """Read and print the 23-field config block."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        cfg = fth.read_config()
        for f in fields(cfg):
            typer.echo(f"{f.name}: {_display_value(f.name, getattr(cfg, f.name))}")
        # Decoded bitfields for config_byte_1.
        vol_mode = VolumeMode.to_name(get_volume_mode(cfg.config_byte_1))
        track = SteamPowerTrack.to_name(get_steam_power_track(cfg.config_byte_1))
        typer.echo(f"  -> volume mode:       {vol_mode}")
        typer.echo(f"  -> preheat:           {'on' if get_preheat(cfg.config_byte_1) else 'off'}")
        typer.echo(f"  -> steam power track: {track}  (low=min, mid, high=max intensity)")


@config_app.command("set")
def config_set(
    ctx: typer.Context,
    pump_intensity_pct: Optional[float] = typer.Option(None, "--pump-intensity-pct"),
    desired_temperature_c: Optional[float] = typer.Option(None, "--desired-temp-c"),
    desired_volume_ml: Optional[int] = typer.Option(None, "--volume-ml"),
    steam_timer_s: Optional[int] = typer.Option(
        None,
        "--steam-timer-s",
        help="Steam duration in seconds (firmware quantum is 10 s; we round to nearest)",
    ),
    steam_temperature_c: Optional[int] = typer.Option(
        None,
        "--steam-temp-c",
        help="Steam setpoint °C (130 = wet steam, 140+ overheated). Default firmware value is 130.",
    ),
    volume_mode: Optional[str] = typer.Option(
        None,
        "--volume-mode",
        help="Volume determination: none (time counter), energy (Q=m·c·dT), flow (physical flow meter)",
    ),
    preheat: Optional[bool] = typer.Option(
        None,
        "--preheat/--no-preheat",
        help="Heat the 3.5 mL of chamber water to setpoint before starting pump pulses. Eliminates the initial water spray on steam-pump.",
    ),
    steam_power_track: Optional[str] = typer.Option(
        None,
        "--steam-power-track",
        help="Heater track selection for steam: low (min), mid, or high (max). Biggest single steam-power lever.",
    ),
) -> None:
    """Update selected config fields (read-modify-write)."""
    changes: dict[str, int] = {}
    if pump_intensity_pct is not None:
        changes["pump_intensity"] = int(round(pump_intensity_pct * 10))
    if desired_temperature_c is not None:
        changes["desired_temperature"] = int(round(desired_temperature_c * 10))
    if desired_volume_ml is not None:
        changes["desired_volume_ml"] = int(desired_volume_ml)
    if steam_timer_s is not None:
        if not 0 <= steam_timer_s <= 2550:
            raise typer.BadParameter("--steam-timer-s must be in 0..2550 seconds")
        changes["steam_timer"] = int(round(steam_timer_s / 10))
    if steam_temperature_c is not None:
        if not 0 <= steam_temperature_c <= 255:
            raise typer.BadParameter("--steam-temp-c must be in 0..255 °C")
        changes["steam_temperature_c"] = int(steam_temperature_c)
    bits_to_modify = (
        volume_mode is not None or preheat is not None or steam_power_track is not None
    )
    if not changes and not bits_to_modify:
        typer.echo("no fields specified", err=True)
        raise typer.Exit(code=1)
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        if bits_to_modify:
            current = fth.read_config()
            new_byte = current.config_byte_1
            if volume_mode is not None:
                new_byte = set_volume_mode(new_byte, VolumeMode.from_name(volume_mode))
            if preheat is not None:
                new_byte = set_preheat(new_byte, preheat)
            if steam_power_track is not None:
                new_byte = set_steam_power_track(
                    new_byte, SteamPowerTrack.from_name(steam_power_track)
                )
            changes["config_byte_1"] = new_byte
        updated = fth.update_config(**changes)
        typer.echo("ok; new config:")
        for k in changes:
            typer.echo(f"  {k}: {_display_value(k, getattr(updated, k))}")
        if volume_mode is not None:
            typer.echo(
                f"  -> volume mode:       {VolumeMode.to_name(get_volume_mode(updated.config_byte_1))}"
            )
        if preheat is not None:
            typer.echo(
                f"  -> preheat:           {'on' if get_preheat(updated.config_byte_1) else 'off'}"
            )
        if steam_power_track is not None:
            typer.echo(
                f"  -> steam power track: {SteamPowerTrack.to_name(get_steam_power_track(updated.config_byte_1))}"
            )


@app.command()
def log(
    ctx: typer.Context,
    out: Path = typer.Option(..., "--out", "-o", help="CSV file to write"),
    duration_s: Optional[float] = typer.Option(None, "--duration", "-d"),
) -> None:
    """Stream telemetry to CSV until interrupted or `duration_s` elapses.

    Always waits the full duration when `--duration` is set, even if no
    telemetry arrives (the controller only emits B-frames during an active
    function — drink/fill/steam).
    """
    import time
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        with out.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=TELEMETRY_CSV_COLUMNS)
            w.writeheader()
            start = time.monotonic()
            frames = 0
            try:
                while True:
                    t = time.monotonic() - start
                    if duration_s is not None and t >= duration_s:
                        break
                    remaining = (duration_s - t) if duration_s is not None else 0.5
                    frame = fth.poll_telemetry(timeout=min(0.5, max(0.05, remaining)))
                    if frame is None:
                        continue
                    t = time.monotonic() - start
                    w.writerow({"t_s": f"{t:.3f}", **asdict(frame)})
                    f.flush()
                    frames += 1
            except KeyboardInterrupt:
                pass
    typer.echo(f"wrote {out} ({frames} frame(s) in {time.monotonic() - start:.1f} s)")


@app.command()
def run(
    ctx: typer.Context,
    recipe: Path = typer.Argument(..., help="Path to recipe JSON"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="CSV file for telemetry"),
) -> None:
    """Play a recipe; optionally log telemetry to CSV."""
    r = Recipe.from_json(recipe)
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        Player(fth, r, out_csv=out).run()
    typer.echo(f"finished recipe '{r.name}'")


def _capture_until_quiet(
    fth: Controller,
    csv_path: Path,
    quiet_timeout_s: float = 2.0,
    first_frame_grace_s: float = 30.0,
) -> int:
    """Log telemetry to CSV until `quiet_timeout_s` of silence (after at least
    one frame has arrived), or `first_frame_grace_s` of silence if nothing ever
    arrives. Returns the number of telemetry frames captured.

    Also tees status / function-info frames (non-'B' opcodes) to stderr so we
    can see anything the firmware emits that isn't pure telemetry, and reports
    invalid-frame count from the framer at the end.
    """
    import sys
    import time
    with csv_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TELEMETRY_CSV_COLUMNS)
        w.writeheader()
        start = time.monotonic()
        frames = 0
        status_count = 0
        last_activity_at = start
        invalid_at_start = fth._transport.invalid_frame_count  # type: ignore[attr-defined]
        try:
            while True:
                # Drain any non-telemetry frames first.
                while True:
                    other = fth._transport.poll_response()  # type: ignore[attr-defined]
                    if other is None:
                        break
                    status_count += 1
                    t = time.monotonic() - start
                    if other[0:1] == b"S":
                        try:
                            decoded = decode_status(other)
                            print(
                                f"t={t:6.2f}s  STATUS [{decoded.category}] {decoded.label}",
                                file=sys.stderr,
                                flush=True,
                            )
                        except FrameError as e:
                            print(
                                f"t={t:6.2f}s  STATUS (undecodable: {e}) raw={other!r}",
                                file=sys.stderr,
                                flush=True,
                            )
                    else:
                        print(
                            f"t={t:6.2f}s  FRAME opcode={other[0:1]!r:>4}  raw={other!r}",
                            file=sys.stderr,
                            flush=True,
                        )
                    last_activity_at = time.monotonic()

                frame = fth.poll_telemetry(timeout=0.25)
                now = time.monotonic()
                if frame is None:
                    if frames + status_count > 0 and (now - last_activity_at) >= quiet_timeout_s:
                        break
                    if frames + status_count == 0 and (now - start) >= first_frame_grace_s:
                        break
                    continue
                t = now - start
                w.writerow({"t_s": f"{t:.3f}", **asdict(frame)})
                f.flush()
                frames += 1
                last_activity_at = now
                print(
                    f"t={t:6.2f}s  pump {frame.pump_intensity_pct:5.1f}%  "
                    f"vol {frame.volume_dosed_ml:3d} mL  "
                    f"T_out {frame.output_temperature_c:5.1f} C  "
                    f"I {frame.mains_current_ma:4d} mA  "
                    f"P {frame.mains_power_w:4d} W",
                    file=sys.stderr,
                    flush=True,
                )
        except KeyboardInterrupt:
            print("interrupted; sending stop", file=sys.stderr)
            try:
                fth.stop()
            except Exception:
                pass
    invalid_total = fth._transport.invalid_frame_count - invalid_at_start  # type: ignore[attr-defined]
    print(
        f"summary: {frames} telemetry frame(s), {status_count} status frame(s), "
        f"{invalid_total} invalid frame(s)",
        file=sys.stderr,
        flush=True,
    )
    return frames


@app.command()
def stop(ctx: typer.Context) -> None:
    """Send abort to the controller."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        fth.stop()


_LOG_OPT = typer.Option(None, "--log", help="CSV file to log telemetry to until the function ends")


@app.command()
def pump(
    ctx: typer.Context,
    intensity: int = typer.Argument(..., help="0..1000 (1000 = 100 %)"),
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Run the pump ad-hoc at a fixed intensity."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        fth.set_pump(intensity)
        typer.echo(f"pump {intensity}/1000 ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


@app.command()
def drink(
    ctx: typer.Context,
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Start a drink using the controller's current persisted config."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        fth.start_drink()
        typer.echo("drink ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


@app.command("cold-fill")
def cold_fill(
    ctx: typer.Context,
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Run the pump for several seconds with the heating element off.

    Useful for priming the line on a cold start. Self-terminates; use
    `fth stop` from another invocation if you need to abort early. With
    `--log` the command stays open and writes telemetry to CSV until the
    function ends (telemetry stream goes quiet).
    """
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        fth.cold_fill()
        typer.echo("cold fill ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


@app.command("short-fill")
def short_fill(
    ctx: typer.Context,
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Run the pump for ~1 second with the heating element off."""
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        fth.short_fill()
        typer.echo("short fill ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


_STEAM_SAFETY_CHECKLIST = """\
=== STEAM SAFETY CHECKLIST — read before running ===

  1. STEAM OUTLET MUST BE UNRESTRICTED. No brewer, no narrow nozzle, no cap.
     The eval kit's open PEF tube (without the supplied nozzle) is correct.
     Restricted outputs build dangerous pressure: 1 mL water → 1.6 L steam.

  2. Steam exits at ~130 °C (default) with possible superheated water spit.
     Keep skin and face clear. Direct the outlet downward into a heat-safe
     vessel placed at least 20 cm away.

  3. The duration is set by the `steam_timer` config field (default 60 s).
     For a first test set it to 10 s first:
         fth config set --steam-timer-s 10

  4. Cold-fill before steaming if the boiler may be empty:
         fth cold-fill

  5. Abort at any time: Ctrl+C in this terminal, or `fth stop` from another.

Re-run with --yes once you have verified all five points.
"""


def _confirm_steam(yes: bool) -> None:
    if not yes:
        typer.echo(_STEAM_SAFETY_CHECKLIST, err=True)
        raise typer.Exit(code=1)


_TRACK_OPT = typer.Option(
    None,
    "--track",
    help="One-shot heater-track override for this run: low (min), mid, high (max). Writes config and runs in a single step.",
)


def _apply_track_override(fth: Controller, track: Optional[str]) -> None:
    if track is None:
        return
    current = fth.read_config()
    new_byte = set_steam_power_track(current.config_byte_1, SteamPowerTrack.from_name(track))
    if new_byte == current.config_byte_1:
        return
    fth.update_config(config_byte_1=new_byte)
    typer.echo(f"track set to {track} (config_byte_1 → {new_byte})")


@app.command("steam-pump")
def steam_pump(
    ctx: typer.Context,
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm you've read the safety checklist"),
    track: Optional[str] = _TRACK_OPT,
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Start steam in PUMP-CONTROL mode (`'E'`): heater power constant, pump pulses modulated.

    The firmware holds the steam temperature setpoint by adjusting the time
    between pump pulses. Lower mechanical stress on the heater than power
    control. Recommended for first steam tests.

    With `--track low/mid/high` the heater track is set before triggering
    steam (persists to EEPROM). Use to scan steam power without two
    commands.

    SAFETY: Read the checklist with `fth steam-pump --help` and pass --yes.
    """
    _confirm_steam(yes)
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        _apply_track_override(fth, track)
        fth.steam_pump_control()
        typer.echo("steam (pump-control) ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


@app.command("steam-power")
def steam_power(
    ctx: typer.Context,
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm you've read the safety checklist"),
    track: Optional[str] = _TRACK_OPT,
    log_csv: Optional[Path] = _LOG_OPT,
) -> None:
    """Start steam in POWER-CONTROL mode (`'G'`): pump pulse time constant, heater power modulated.

    The firmware holds the steam temperature setpoint by adjusting element
    power. Faster response than pump control but with more E-fast / thermal
    excursion. Try pump-control (`fth steam-pump`) first.

    With `--track low/mid/high` the heater track is set before triggering
    steam (persists to EEPROM).

    SAFETY: Read the checklist with `fth steam-power --help` and pass --yes.
    """
    _confirm_steam(yes)
    with _make_controller(_require_port(ctx), ctx.obj["baud"]) as fth:
        _apply_track_override(fth, track)
        fth.steam_power_control()
        typer.echo("steam (power-control) ACKed")
        if log_csv:
            frames = _capture_until_quiet(fth, log_csv)
            typer.echo(f"wrote {log_csv} ({frames} frame(s))")


if __name__ == "__main__":
    app()
