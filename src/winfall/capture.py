"""Screen capture with a frame-change gate (unchanged frames are not resent)."""
from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass


class CaptureUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Frame:
    jpeg: bytes
    width: int           # screenshot pixels (what planner coordinates use)
    height: int
    screen_width: int    # real screen pixels
    screen_height: int

    @property
    def base64(self) -> str:
        return base64.b64encode(self.jpeg).decode("ascii")

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.jpeg).hexdigest()

    @property
    def scale(self) -> float:
        return self.screen_width / self.width if self.width else 1.0


class ChangeGate:
    """True only when the frame differs from the last one sent."""

    def __init__(self) -> None:
        self._last_digest: str | None = None

    def should_send(self, frame: Frame) -> bool:
        if frame.digest == self._last_digest:
            return False
        self._last_digest = frame.digest
        return True

    def reset(self) -> None:
        self._last_digest = None


def capture_screen(max_width: int = 1280, quality: int = 70) -> Frame:
    """Grab the primary screen as downscaled JPEG. Needs Pillow (extra: capture)."""
    try:
        from PIL import ImageGrab
    except ImportError:
        raise CaptureUnavailable(
            "Screen capture needs Pillow: pip install \"winfall[capture]\"") from None
    image = ImageGrab.grab()
    screen_width, screen_height = image.size
    if image.width > max_width:
        ratio = max_width / image.width
        image = image.resize((max_width, round(image.height * ratio)))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return Frame(buffer.getvalue(), image.width, image.height,
                 screen_width, screen_height)


def fake_frame(width: int = 1280, height: int = 720, marker: bytes = b"demo") -> Frame:
    """Placeholder frame for demo/tests — never sent anywhere."""
    return Frame(b"\xff\xd8fake-" + marker, width, height, width, height)
