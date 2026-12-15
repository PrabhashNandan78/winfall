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
