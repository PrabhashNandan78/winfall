"""Voice in (optional SpeechRecognition) and spoken replies (Windows SAPI)."""
from __future__ import annotations

import subprocess
import sys


class VoiceUnavailable(RuntimeError):
    pass


def transcribe_once(timeout: float = 10.0) -> str:
    """Listen once on the microphone and return the transcript.

    Needs the voice extra plus a microphone backend (PyAudio on Windows):
        pip install "winfall[voice]" PyAudio
    """
    try:
        import speech_recognition as sr
    except ImportError:
        raise VoiceUnavailable(
            'Voice input needs SpeechRecognition: pip install "winfall[voice]" '
            "PyAudio") from None
    recogniser = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            recogniser.adjust_for_ambient_noise(source, duration=0.5)
            audio = recogniser.listen(source, timeout=timeout)
    except Exception as exc:  # no mic / no PyAudio / timeout
        raise VoiceUnavailable(f"microphone unavailable: {exc}") from None
    try:
        return recogniser.recognize_google(audio)
    except Exception as exc:
        raise VoiceUnavailable(f"could not transcribe speech: {exc}") from None


def speak(text: str) -> bool:
    """Speak via Windows SAPI. Returns False off Windows (caller prints instead)."""
    if sys.platform != "win32":
        return False
    safe = text.replace("'", "''")
    script = ("Add-Type -AssemblyName System.Speech; "
              f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       check=False, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


# --- Partial transcripts ----------------------------------------------------
# Freefall/Skydive start planning while you are still speaking. The
# recogniser emits partial transcripts; the session hands each stable
# partial to a planner callback early, then the final transcript
# supersedes it (revision). Planning on a partial is speculative: the
# callback must treat it as a draft, and only the final may act.

from dataclasses import dataclass, field


@dataclass
class PartialEvent:
    text: str
    final: bool = False
    revision: int = 0


class PartialTranscriptSession:
    """Feed partials in; get early-plan + final callbacks out.

    ``on_partial(text)`` fires when a partial grows by at least
    ``min_growth`` characters since the last one sent (so the planner
    is not restarted on every syllable). ``on_final(text)`` fires once.
    """

    def __init__(self, on_partial=None, on_final=None,
                 min_growth: int = 12) -> None:
        self.on_partial = on_partial
        self.on_final = on_final
        self.min_growth = min_growth
        self.events: list[PartialEvent] = []
        self._last_sent = ""
        self._revision = 0
        self.final_text: str | None = None

    def feed_partial(self, text: str) -> bool:
        """Returns True when this partial was sent for early planning."""
        text = (text or "").strip()
        if not text or self.final_text is not None:
            return False
        self._revision += 1
        self.events.append(PartialEvent(text, False, self._revision))
        if len(text) - len(self._last_sent) < self.min_growth \
                and self._last_sent:
            return False
        self._last_sent = text
        if self.on_partial is not None:
            self.on_partial(text)
        return True

    def feed_final(self, text: str) -> str:
        text = (text or "").strip()
        self._revision += 1
        self.events.append(PartialEvent(text, True, self._revision))
        self.final_text = text
        if self.on_final is not None:
            self.on_final(text)
        return text

    @property
    def revised(self) -> bool:
        """True when the final transcript differs from the last partial
        sent for early planning (the draft plan must be discarded)."""
        return bool(self._last_sent and self.final_text is not None
                    and self.final_text != self._last_sent)


class FakeRecognizer:
    """Scripted recogniser for tests/demo: yields partials then final."""

    def __init__(self, partials, final: str) -> None:
        self.partials = list(partials)
        self.final = final

    def run(self, session: PartialTranscriptSession) -> str:
        for partial in self.partials:
            session.feed_partial(partial)
        return session.feed_final(self.final)


def transcribe_with_partials(session: PartialTranscriptSession,
                             timeout: float = 30.0) -> str:
    """Best-effort live partials via SpeechRecognition's background
    listener. Raises VoiceUnavailable with the install hint when the
    voice extra / microphone backend is missing."""
    try:
        import speech_recognition as sr
    except ImportError:
        raise VoiceUnavailable(
            'Voice input needs SpeechRecognition: pip install '
            '"winfall[voice]" PyAudio') from None
    recogniser = sr.Recognizer()
    try:
        source = sr.Microphone()
    except Exception as exc:
        raise VoiceUnavailable(f"microphone unavailable: {exc}") from None

    def _callback(_recogniser, audio):
        try:
            text = recogniser.recognize_google(audio, show_all=False)
        except Exception:
            return
        if text:
            session.feed_partial(text)

    with source as mic:
        recogniser.adjust_for_ambient_noise(mic, duration=0.5)
    stop = recogniser.listen_in_background(source, _callback)
    try:
        import time
        deadline = time.monotonic() + timeout
        while session.final_text is None and time.monotonic() < deadline:
            time.sleep(0.1)
    finally:
        stop(wait_for_stop=False)
    if session.final_text is None:
        # Promote the last partial heard, if any, else fail honestly.
        if session.events:
            return session.feed_final(session.events[-1].text)
        raise VoiceUnavailable("could not transcribe speech: nothing heard")
    return session.final_text
