"""On-screen overlays: guide-mode marker and the companion pill.

``show_point`` draws a transparent topmost circle + label that
auto-dismisses. ``Companion`` is a small always-on-top status pill
(idle / listening / thinking / working / paused / done / error) shown
while Winfall is talking or working in the background.

Import-safe anywhere; both return False when no GUI is available so the
caller can fall back to printing instead.
"""
from __future__ import annotations


def show_point(x: int, y: int, label: str, duration_ms: int = 2500) -> bool:
    try:
        import tkinter as tk
    except ImportError:
        return False
    try:
        root = tk.Tk()
    except Exception:  # headless / no display
        return False
    try:
        size = 90
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-transparentcolor", "magenta")
            background = "magenta"
        except tk.TclError:  # transparency unsupported on this platform
            background = "black"
        root.geometry(f"{size}x{size + 30}+{max(0, x - size // 2)}+{max(0, y - size // 2)}")
        canvas = tk.Canvas(root, width=size, height=size + 30,
                           bg=background, highlightthickness=0)
        canvas.pack()
        canvas.create_oval(5, 5, size - 5, size - 5, outline="#ff3355", width=4)
        canvas.create_oval(size // 2 - 4, size // 2 - 4, size // 2 + 4,
                           size // 2 + 4, fill="#ff3355", outline="")
        if label:
            canvas.create_text(size // 2, size + 14, text=label, fill="#ff3355",
                               font=("Segoe UI", 10, "bold"))
        root.after(duration_ms, root.destroy)
        root.mainloop()
        return True
    except Exception:
        try:
            root.destroy()
        except Exception:
            pass
        return False


COMPANION_STATES = ("idle", "listening", "thinking", "working",
                    "paused", "done", "error")

# state -> (background, foreground) for the pill
_COMPANION_COLORS = {
    "idle": ("#6b7280", "#ffffff"),
    "listening": ("#16a34a", "#ffffff"),
    "thinking": ("#eab308", "#111827"),
    "working": ("#2563eb", "#ffffff"),
    "paused": ("#ea580c", "#ffffff"),
    "done": ("#15803d", "#ffffff"),
    "error": ("#dc2626", "#ffffff"),
}


class Companion:
    """A small always-on-top status pill, headless-safe.

    Constructing a Companion and calling :meth:`set_state` always works:
    state and history are tracked in memory, and tkinter is imported
    lazily only when the pill is first shown. Any GUI failure (no
    tkinter, no display, ...) sets ``available`` to False and makes
    ``set_state`` a no-op returning False -- it never raises for GUI
    reasons. With ``enabled=False`` the pill is never shown at all.

    Threading: tkinter is not thread-safe, so GUI updates are
    best-effort. In real use, create and drive the Companion from the
    talk loop's own thread; other threads should hand state changes to
    that loop rather than calling ``set_state`` directly.
    """

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.state = "idle"
        self.label = ""
        self.history: list[tuple[str, str]] = []
        self.available = False
        self._root = None
        self._widget = None
        self._gui_failed = False

    def set_state(self, state: str, label: str = "") -> bool:
        """Record a state transition and update the pill if possible.

        Returns True when the pill is shown, False when headless or
        disabled. Raises ValueError for an unknown state.
        """
        if state not in COMPANION_STATES:
            raise ValueError(
                f"unknown companion state {state!r}; "
                f"expected one of {COMPANION_STATES}")
        self.state = state
        self.label = label
        self.history.append((state, label))
        if not self.enabled or self._gui_failed:
            return False
        return self._show()

    def _show(self) -> bool:
        try:
            if self._root is None:
                import tkinter as tk

                root = tk.Tk()
                root.overrideredirect(True)  # borderless
                root.attributes("-topmost", True)
                widget = tk.Label(root, font=("Segoe UI", 11, "bold"),
                                  padx=14, pady=6)
                widget.pack()
                self._root, self._widget = root, widget
            background, foreground = _COMPANION_COLORS[self.state]
            text = self.state if not self.label else f"{self.state}: {self.label}"
            self._widget.configure(text=text, bg=background, fg=foreground)
            self._root.configure(bg=background)
            # Bottom-center-ish: centred horizontally, clear of the taskbar.
            self._root.update_idletasks()
            width = self._root.winfo_reqwidth()
            height = self._root.winfo_reqheight()
            x = max(0, (self._root.winfo_screenwidth() - width) // 2)
            y = max(0, self._root.winfo_screenheight() - height - 64)
            self._root.geometry(f"+{x}+{y}")
            self._root.deiconify()
            self._root.lift()
            self._root.update()  # paint without entering mainloop
            self.available = True
            return True
        except Exception:  # no tkinter / no display / window gone
            self.available = False
            self._gui_failed = True
            self._destroy()
            return False

    def _destroy(self) -> None:
        root, self._root, self._widget = self._root, None, None
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass

    def close(self) -> None:
        """Destroy the pill window if one exists. Safe to call anytime."""
        self._destroy()
        self.available = False
