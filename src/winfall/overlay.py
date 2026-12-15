"""Guide-mode marker: a transparent topmost circle + label that auto-dismisses.

Import-safe anywhere; returns False when no GUI is available so the caller can
fall back to printing the point.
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
