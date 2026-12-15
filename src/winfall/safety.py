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

# --- Trading profile -------------------------------------------------------
# Order actions are refused outright in the trading profile: the user places
# and closes his own trades; Winfall only guides, reports and controls the
# app stack around the session.
_ORDER_RE = re.compile(
    r"\b(buy|sell|short sell|place (an? |the )?order|order (buy|sell)|"
    r"square ?off|exit (the |my )?trade|close (the |my )?trade|"
    r"close (the |my )?position|exit (the |my )?position|"
    r"arm (the )?executor|disarm|go live|live mode|enable live|"
    r"take (the )?trade|enter (the )?trade|book profit)\b",
    re.IGNORECASE)
# Broker/executor windows: guide-only. No drive input, no screenshots.
DEFAULT_BROKER_PATTERNS = (
    "dhan", "angel", "kite", "zerodha", "upstox", "executor", "broker",
)
# Bridge processes are never closed by stack control.
DEFAULT_BRIDGE_PATTERNS = ("vscode_bridge", "vscode-bridge", "bridge")
_ACTING_VERBS = {"click", "double", "drag", "scroll", "type", "press",
                 "open", "click_at_cursor", "double_at_cursor"}


def is_order_action(text: str) -> bool:
    """True if the text asks to place/modify/close a trade or go live."""
    return bool(text) and bool(_ORDER_RE.search(text))


def is_broker_window(title: str, patterns=DEFAULT_BROKER_PATTERNS) -> bool:
    if not title:
        return False
    low = title.lower()
    return any(p.lower() in low for p in patterns if p)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    simulated: bool = False  # allowed, but nothing will actually happen


class SafetyGate:
    def __init__(self, mode: Mode = Mode.DRY_RUN,
                 confirm: Callable[[str], bool] | None = None,
                 profile: str = "default",
                 broker_patterns=DEFAULT_BROKER_PATTERNS,
                 foreground_title_fn: Callable[[], str] | None = None) -> None:
        self.mode = Mode(mode)
        self.confirm = confirm
        self.profile = profile
        self.broker_patterns = tuple(broker_patterns)
        self.foreground_title_fn = foreground_title_fn

    @property
    def trading(self) -> bool:
        return self.profile == "trading"

    def _foreground_title(self) -> str:
        if self.foreground_title_fn is None:
            return ""
        try:
            return self.foreground_title_fn() or ""
        except Exception:
            return ""

    def broker_foreground(self) -> bool:
        return self.trading and is_broker_window(
            self._foreground_title(), self.broker_patterns)

    def capture_decision(self) -> Decision:
        """May a screenshot be taken/sent to a model right now?"""
        if self.broker_foreground():
            return Decision(
                False, "capture refused: broker/executor window in front "
                       "(privacy); guide mode point/say only")
        return Decision(True, "ok")

    def check(self, command: Command, task_text: str = "") -> Decision:
        if self.trading and command.verb in _ACTING_VERBS:
            # Orders are refused outright, in every mode, even confirmed.
            if is_order_action(task_text) or is_order_action(command.text or ""):
                return Decision(
                    False, "refused: Winfall never places, modifies or "
                           "closes trades; that is always your own action")
            # Broker/executor windows are guide-only.
            if self.broker_foreground():
                if self.mode is Mode.DRIVE:
                    return Decision(
                        False, "refused: broker/executor window in front; "
                               "guide mode (point/say) only, never drive input")
                if self.mode is Mode.DRY_RUN:
                    return Decision(
                        True, "dry-run only: this would be refused live "
                              "(broker/executor window)", simulated=True)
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
