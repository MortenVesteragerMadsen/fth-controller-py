"""Python control of the Sysko FTH MkII coffee-machine evaluation board."""

from .commands import CommandError, Controller
from .decode import (
    ConfigBlock,
    StatusFrame,
    SteamPowerTrack,
    TelemetryFrame,
    VolumeMode,
    decode_status,
    get_preheat,
    get_steam_power_track,
    get_volume_mode,
    set_preheat,
    set_steam_power_track,
    set_volume_mode,
)
from .protocol import FrameError
from .recipe import Recipe, Segment

__all__ = [
    "CommandError",
    "ConfigBlock",
    "Controller",
    "FrameError",
    "Recipe",
    "Segment",
    "StatusFrame",
    "TelemetryFrame",
    "VolumeMode",
    "SteamPowerTrack",
    "decode_status",
    "get_preheat",
    "get_steam_power_track",
    "get_volume_mode",
    "set_preheat",
    "set_steam_power_track",
    "set_volume_mode",
]

__version__ = "0.0.1"
