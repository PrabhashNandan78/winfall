"""Persisted app settings (tray app + Settings window).

All logic lives here, headless-testable: the tkinter Settings window and
the tray icon in :mod:`winfall.app` are thin shells over this module.

Safety invariants that settings can never weaken:

* Drive mode is off by default and needs its own explicit toggle
  (``drive_enabled``) on top of selecting drive mode.
* ``confirm_risky=False`` only skips the *risky-action* prompt in the app;
  credential typing and trading order actions are refused by the safety
  gate regardless of any setting here.
* API keys are never stored in settings; vendor:model strings only.
"""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .safety import Mode

CURSOR_SPEEDS = ("slow", "default", "fast", "instant")
# Pixels per second for animated cursor movement ("instant" = teleport).
CURSOR_SPEED_PX_S = {"slow": 700, "default": 1600, "fast": 3600}
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class SettingsError(ValueError):
    pass


@dataclass
class Settings:
    mode: str = Mode.BACKGROUND.value  # app default, like Freefall
    drive_enabled: bool = False       # separate opt-in, off by default
    planner: str = ""                 # vendor:model, "" = env/default
    decider: str = "local"            # local | off | vendor:model
    cursor_speed: str = "default"
    overlay_color: str = "#ff3355"
    companion_color: str = "#2563eb"
    text_replies: bool = False        # on-screen bubble instead of voice
    spoken_replies: bool = True
    private_target: str = ""          # window-title substring; "" = full screen
    confirm_risky: bool = True
    profile: str = "default"          # default | trading (bonus profile)
    live_provider: str = "openai-realtime"
    mcp_http_bind: str = "127.0.0.1:8770"

    def validate(self) -> "Settings":
        if self.mode not in [m.value for m in Mode]:
            raise SettingsError(f"unknown mode {self.mode!r}")
        if self.cursor_speed not in CURSOR_SPEEDS:
            raise SettingsError(
                f"cursor_speed must be one of {CURSOR_SPEEDS}")
        for name in ("overlay_color", "companion_color"):
            if not _COLOR_RE.match(getattr(self, name) or ""):
                raise SettingsError(f"{name} must be a #rrggbb colour")
        if self.profile not in ("default", "trading"):
            raise SettingsError("profile must be 'default' or 'trading'")
        if self.live_provider not in ("openai-realtime", "gemini-live"):
            raise SettingsError(
                "live_provider must be openai-realtime or gemini-live")
        for name in ("drive_enabled", "text_replies", "spoken_replies",
                     "confirm_risky"):
            if not isinstance(getattr(self, name), bool):
                raise SettingsError(f"{name} must be true or false")
        return self

    def effective_mode(self) -> Mode:
        """Mode the app may actually run in right now.

        Selecting drive without the separate drive toggle falls back to
        dry-run rather than acting: two explicit choices, like Freefall's
        Settings drive switch.
        """
        mode = Mode(self.mode)
        if mode is Mode.DRIVE and not self.drive_enabled:
            return Mode.DRY_RUN
        return mode

    def cursor_px_per_second(self) -> float | None:
        return CURSOR_SPEED_PX_S.get(self.cursor_speed)  # None = instant

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise SettingsError(f"unknown setting(s): {sorted(unknown)}")
        return cls(**data).validate()


def default_settings_path(env=None) -> Path:
    """%APPDATA%\\Winfall\\settings.toml on Windows, ~/.winfall elsewhere.

    A ``winfall.toml`` in the current directory wins when it exists (same
    convention as the trading profile config).
    """
    env = os.environ if env is None else env
    local = Path("winfall.toml")
    if local.exists():
        return local
    appdata = env.get("APPDATA")
    if appdata:
        return Path(appdata) / "Winfall" / "settings.toml"
    return Path.home() / ".winfall" / "settings.toml"


def load_settings(path=None, env=None) -> Settings:
    path = Path(path) if path else default_settings_path(env)
    if not path.exists():
        return Settings().validate()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"cannot read settings {path}: {exc}") from None
    section = data.get("app", data)
    if not isinstance(section, dict):
        raise SettingsError(f"[app] section in {path} must be a table")
    return Settings.from_dict(section)


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_settings(settings: Settings, path=None, env=None) -> Path:
    settings.validate()
    path = Path(path) if path else default_settings_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Winfall app settings. No secrets here: API keys stay in",
             "# environment variables. Credential/order refusals cannot",
             "# be disabled from settings.", "", "[app]"]
    for name, value in settings.to_dict().items():
        lines.append(f"{name} = {_toml_value(value)}")
    # Preserve a [trading] section sharing winfall.toml.
    if path.exists():
        try:
            existing = path.read_text(encoding="utf-8")
        except OSError:
            existing = ""
        marker = existing.find("[trading]")
        if marker != -1:
            lines += ["", existing[marker:].rstrip(), ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
