"""Local heuristic decider: typed yes/no questions answered offline.

Transparent keyword rules only — no network, no model. The planner model is
reserved for planning; these bounded judgments stay local and free.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .safety import _CREDENTIAL_RE, _RISKY_RE

_WAKE_RE = re.compile(r"\b(winfall|hey winfall|ok winfall)\b", re.IGNORECASE)
_DONE_RE = re.compile(r"\b(done|finished|complete|success|saved|sent|created)\b",
                      re.IGNORECASE)
_ERROR_RE = re.compile(r"\b(error|failed|not found|denied|invalid|try again)\b",
                       re.IGNORECASE)


@dataclass(frozen=True)
class Answer:
    value: bool
    reason: str


class LocalDecider:
    def is_addressed_to_agent(self, transcript: str) -> Answer:
        if _WAKE_RE.search(transcript):
            return Answer(True, "wake word present")
        return Answer(False, "no wake word; treat as ambient speech")

    def is_risky(self, text: str) -> Answer:
        if _CREDENTIAL_RE.search(text):
            return Answer(True, "mentions credentials/OTP")
        if _RISKY_RE.search(text):
            return Answer(True, "mentions an irreversible action")
        return Answer(False, "no risky keywords")

    def is_done(self, task: str, observation: str) -> Answer:
        if _ERROR_RE.search(observation):
            return Answer(False, "observation shows an error")
        if _DONE_RE.search(observation):
            return Answer(True, "observation reports completion")
        return Answer(False, "no completion signal yet")

    def answer(self, kind: str, text: str, context: str = "") -> Answer:
        if kind == "addressed":
            return self.is_addressed_to_agent(text)
        if kind == "risky":
            return self.is_risky(text)
        if kind == "done":
            return self.is_done(text, context)
        raise ValueError(f"unknown question kind: {kind!r} (addressed|risky|done)")
