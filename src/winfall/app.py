"""Tray app: floating orb + Settings window (Freefall/Skydive parity).

``winfall app`` puts Winfall in the system tray (optional ``pystray``
extra; without it, the orb + Settings window still run), shows the
floating companion orb (click to talk/stop, right-click stop), and
opens Settings: mode (background default), separate drive-enable
toggle (off by default), vendor:model planner/decider, cursor speed,
overlay colours, text-vs-spoken replies, private target app,
confirmations. Esc twice stops a running session.

All decisions live in :class:`AppController` + settings.py and are
headless-testable; tkinter/pystray are lazy, optional shells.
"""
from __future__ import annotations

import threading

from .overlay import AnnotationState, Orb, show_annotation, show_text_reply
from .safety import Mode, SafetyGate
from .settings import Settings, load_settings, save_settings


class AppController:
    """Session state machine behind the tray app."""

    def __init__(self, settings: Settings | None = None,
                 settings_path=None, run_task_fn=None,
                 orb: Orb | None = None) -> None:
        self.settings = settings or load_settings(settings_path)
        self.settings_path = settings_path
        self.run_task_fn = run_task_fn
        self.orb = orb or Orb(on_click=self.toggle_talk,
                              on_stop=self.stop_session,
                              color=self.settings.companion_color)
        self.annotations = AnnotationState(color=self.settings.overlay_color)
        self.state = "idle"
        self.session_running = False
        self._stop = threading.Event()
        self._esc_presses: list[float] = []

    # -- settings ---------------------------------------------------------
    def update_settings(self, **changes) -> Settings:
        data = {**self.settings.to_dict(), **changes}
        self.settings = Settings.from_dict(data)  # validates; raises cleanly
        self.orb.color = self.settings.companion_color
        self.annotations.color = self.settings.overlay_color
        save_settings(self.settings, self.settings_path)
        return self.settings

    def effective_mode(self) -> Mode:
        return self.settings.effective_mode()

    def make_gate(self, confirm=None, foreground_title_fn=None) -> SafetyGate:
        profile = self.settings.profile
        return SafetyGate(
            self.effective_mode(), confirm=confirm, profile=profile,
            foreground_title_fn=foreground_title_fn,
            target_title=self.settings.private_target,
            confirm_risky=self.settings.confirm_risky)

    # -- session ------------------------------------------------------------
    def set_state(self, state: str, label: str = "") -> None:
        self.state = state
        self.orb.set_state(state, label)

    def start_session(self) -> Mode:
        self._stop.clear()
        self.session_running = True
        self.set_state("idle", "hold Ctrl+Space or click the orb")
        return self.effective_mode()

    def stop_session(self) -> None:
        self._stop.set()
        self.session_running = False
        self.set_state("paused", "stopped")

    def toggle_talk(self) -> None:
        """Orb click: start listening, or stop the running session."""
        if self.state in ("listening", "thinking", "working"):
            self.stop_session()
        else:
            if not self.session_running:
                self.start_session()
            self.set_state("listening", "listening…")

    def escape_pressed(self, now: float) -> bool:
        """Esc-twice stop. Returns True when the session was stopped."""
        self._esc_presses = [t for t in self._esc_presses
                             if now - t <= 1.0] + [now]
        if len(self._esc_presses) >= 2:
            self._esc_presses.clear()
            self.stop_session()
            return True
        return False

    def run_task(self, text: str):
        if self.run_task_fn is None:
            raise RuntimeError("no task runner wired into the app")
        self.set_state("working", text)
        try:
            result = self.run_task_fn(text, self)
        except Exception:
            self.set_state("error", text)
            raise
        self.set_state("done", text)
        return result

    # -- replies / annotations ------------------------------------------------
    def reply(self, text: str, speak_fn=None) -> str:
        """Text bubble or spoken reply, per settings. Returns channel."""
        if self.settings.text_replies:
            show_text_reply(text, color=self.settings.companion_color,
                            state=self.annotations)
            return "text"
        if self.settings.spoken_replies and speak_fn is not None:
            speak_fn(text)
            return "voice"
        return "silent"

    def annotate(self, command) -> bool:
        from .overlay import annotation_from_command
        return show_annotation(
            annotation_from_command(command, self.settings.overlay_color),
            state=self.annotations)


def tray_available() -> bool:
    try:
        import pystray  # noqa: F401
        return True
    except ImportError:
        return False


def run_app(settings_path=None) -> int:
    """Launch orb + Settings (+ tray icon when pystray is installed)."""
    controller = AppController(settings_path=settings_path)
    controller.start_session()
    tray_thread = _start_tray(controller)
    try:
        _settings_window(controller)  # blocks until closed
    except Exception as exc:
        print(f"winfall app: no display available ({exc}). "
              "Settings logic is in winfall.toml [app]; the CLI, MCP, "
              "talk and live modes work without the tray app.")
        return 2
    finally:
        controller.stop_session()
        controller.orb.close()
    return 0


def _start_tray(controller: AppController):
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        print("winfall app: tray icon needs the [app] extra "
              "(pip install \"winfall[app]\"); orb + Settings still run.")
        return None
    image = Image.new("RGB", (64, 64), controller.settings.companion_color)
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, 56, 56), fill="#ffffff")
    menu = pystray.Menu(
        pystray.MenuItem("Talk / stop",
                         lambda *_: controller.toggle_talk()),
        pystray.MenuItem("Stop session",
                         lambda *_: controller.stop_session()),
        pystray.MenuItem("Quit", lambda icon, *_: icon.stop()))
    icon = pystray.Icon("winfall", image, "Winfall", menu)
    thread = threading.Thread(target=icon.run, daemon=True)
    thread.start()
    return thread


def _settings_window(controller: AppController) -> None:
    import tkinter as tk
    from tkinter import ttk

    settings = controller.settings
    root = tk.Tk()
    root.title("Winfall Settings")
    root.attributes("-topmost", True)
    frame = ttk.Frame(root, padding=14)
    frame.pack(fill="both", expand=True)

    vars_: dict = {}

    def row(label, widget):
        ttk.Label(frame, text=label).pack(anchor="w", pady=(8, 2))
        widget.pack(fill="x")
        return widget

    mode_var = tk.StringVar(value=settings.mode)
    vars_["mode"] = mode_var
    row("Mode (background is the app default)",
        ttk.Combobox(frame, textvariable=mode_var, state="readonly",
                     values=[m.value for m in Mode]))
    drive_var = tk.BooleanVar(value=settings.drive_enabled)
    vars_["drive_enabled"] = drive_var
    ttk.Checkbutton(
        frame, variable=drive_var,
        text="Enable drive mode (real mouse/keyboard) — off by default"
    ).pack(anchor="w", pady=(10, 2))
    for name, label in (("planner", "Planner vendor:model"),
                        ("decider", "Decider (local | off | vendor:model)"),
                        ("private_target",
                         "Private target app (window title; blank = "
                         "full screen)"),
                        ("overlay_color", "Overlay colour (#rrggbb)"),
                        ("companion_color", "Companion colour (#rrggbb)")):
        var = tk.StringVar(value=getattr(settings, name))
        vars_[name] = var
        row(label, ttk.Entry(frame, textvariable=var))
    speed_var = tk.StringVar(value=settings.cursor_speed)
    vars_["cursor_speed"] = speed_var
    row("Cursor speed",
        ttk.Combobox(frame, textvariable=speed_var, state="readonly",
                     values=["slow", "default", "fast", "instant"]))
    for name, label in (("text_replies", "On-screen text replies"),
                        ("spoken_replies", "Spoken replies"),
                        ("confirm_risky",
                         "Ask before send/delete/pay (credential and "
                         "order refusals always apply)")):
        var = tk.BooleanVar(value=getattr(settings, name))
        vars_[name] = var
        ttk.Checkbutton(frame, variable=var, text=label).pack(
            anchor="w", pady=(8, 2))

    status = ttk.Label(frame, text=f"Effective mode: "
                                   f"{controller.effective_mode().value}")
    status.pack(anchor="w", pady=(12, 4))

    def save():
        try:
            controller.update_settings(
                **{name: var.get() for name, var in vars_.items()})
        except Exception as exc:
            status.configure(text=f"Not saved: {exc}")
            return
        status.configure(
            text=f"Saved. Effective mode: "
                 f"{controller.effective_mode().value}")

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(8, 0))
    ttk.Button(buttons, text="Save", command=save).pack(side="left")
    ttk.Button(buttons, text="Stop session",
               command=controller.stop_session).pack(side="left", padx=6)
    ttk.Button(buttons, text="Close", command=root.destroy).pack(side="left")
    root.bind("<Escape>",
              lambda _e: controller.escape_pressed(
                  __import__("time").monotonic()))
    controller.orb.set_state("idle", "Winfall app")
    root.mainloop()
