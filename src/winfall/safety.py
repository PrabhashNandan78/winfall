"""Safety gate: every command passes here before any executor sees it."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from .commands import Command


class Mode(str, Enum):
    DRY_RUN = "dry-run"   # default: plan and log, execute nothing
    GUIDE = "guide"       # point/say/done only, never acts
    DRIVE = "drive"       # real mouse/keyboard (requires --live + confirmation)


_GUIDE_ALLOWED = {"point", "say", "done", "wait"}
_NON_ACTING = {"point", "say", "done", "wait", "move"}
_CREDENTIAL_RE = re.compile(
    r"\b(password|passcode|otp|one[- ]time (code|password|pin)|2fa code|"
    r"verification code|cvv|card number)\b", re.IGNORECASE)
_RISKY_RE = re.compile(
    r"\b(send|delete|remove|erase|pay|payment|purchase|buy|checkout|transfer|"
    r"submit|confirm order|place order|empty (the )?trash|uninstall)\b",
    re.IGNORECASE)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    simulated: bool = False  # allowed, but nothing will actually happen


class SafetyGate:
    def __init__(self, mode: Mode = Mode.DRY_RUN,
                 confirm: Callable[[str], bool] | None = None) -> None:
        self.mode = Mode(mode)
        self.confirm = confirm

    def check(self, command: Command, task_text: str = "") -> Decision:
        # Credentials are never typed, in any mode, even with confirmation.
        if command.verb == "type" and (
                _CREDENTIAL_RE.search(command.text or "")
                or _CREDENTIAL_RE.search(task_text)):
            return Decision(False, "refused: typing credentials/OTP is never allowed")

        if self.mode is Mode.GUIDE and command.verb not in _GUIDE_ALLOWED:
            return Decision(False, f"guide mode never acts: {command.verb} blocked")

        risky_text = " ".join(filter(None, [task_text, command.text or ""]))
        if command.verb not in _NON_ACTING and _RISKY_RE.search(risky_text):
            if self.mode is Mode.DRY_RUN:
                return Decision(True, "risky action (dry-run: would ask first)",
                                simulated=True)
            prompt = (f"Risky action requested: {command}\n"
                      f"Task: {task_text or '(none)'}\nAllow it?")
            if self.confirm is None:
                return Decision(False, "risky action needs confirmation; none available")
            if not self.confirm(prompt):
                return Decision(False, "confirmation denied by user")
            return Decision(True, "risky action confirmed by user")

        if self.mode is Mode.DRY_RUN:
            return Decision(True, "dry-run", simulated=True)
        return Decision(True, "ok")
