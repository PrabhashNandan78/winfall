"""winfall command line: doctor | demo | run | replay. Default is always dry-run."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import sys
from pathlib import Path

from . import __version__
from .agent import Agent
from .capture import CaptureUnavailable, capture_screen, fake_frame
from .executor_windows import DryRunExecutor, WindowsExecutor
from .overlay import show_point
from .providers import FakeProvider, OpenAICompatProvider, VENDORS, resolve_provider
from .safety import Mode, SafetyGate
from .voice import VoiceUnavailable, speak, transcribe_once


def _confirm(prompt: str) -> bool:
    try:
        answer = input(f"{prompt}\nType yes to allow: ").strip().lower()
    except EOFError:
        return False
    return answer == "yes"


def cmd_doctor(_args) -> int:
    print(f"winfall {__version__}")
    print(f"platform : {platform.system()} {platform.release()} ({sys.platform})")
    print(f"python   : {platform.python_version()}")
    for label, module, extra in (("capture (Pillow)", "PIL", "capture"),
                                 ("voice (SpeechRecognition)",
                                  "speech_recognition", "voice")):
        present = importlib.util.find_spec(module) is not None
        hint = "" if present else f'  -> pip install "winfall[{extra}]"'
        print(f"{label:28}: {'installed' if present else 'missing'}{hint}")
    print("provider keys present (names only, values never shown):")
    for vendor, (_base, key_env, _model) in VENDORS.items():
        if key_env is None:
            print(f"  {vendor:12} no key needed (local)")
        else:
            print(f"  {vendor:12} {key_env}: "
                  f"{'set' if os.environ.get(key_env) else 'not set'}")
    try:
        config = resolve_provider()
        print(f"selected provider: {config.vendor}:{config.model} "
              f"({'ready' if config.has_key else 'key missing'})")
    except ValueError as exc:
        print(f"selected provider: invalid ({exc})")
    if sys.platform != "win32":
        print("note: real input/capture need Windows; dry-run, demo and guide "
              "logic work anywhere.")
    return 0


def cmd_demo(_args) -> int:
    print("winfall demo — scripted fake planner, dry-run, no key, no network, "
          "no input.")
    agent = Agent(provider=FakeProvider(), executor=DryRunExecutor(),
                  gate=SafetyGate(Mode.DRY_RUN),
                  capture_fn=lambda: fake_frame())
    result = agent.run("demo: show what a planned task looks like")
    print(f"summary: {result.summary}")
    if result.log_path:
        print(f"log: {result.log_path}  (winfall replay runs/)")
    return 0


def cmd_run(args) -> int:
    task = args.text
    if args.voice and not task:
        print("Listening… speak your task.")
        try:
            task = transcribe_once()
        except VoiceUnavailable as exc:
            print(f"voice unavailable: {exc}", file=sys.stderr)
            return 2
        print(f"heard: {task!r}")
    if not task:
        print('give a task: winfall run --text "open notepad"  (or --voice)',
              file=sys.stderr)
        return 2

    mode = Mode(args.mode)
    if mode is Mode.DRIVE:
        if not args.live:
            print("drive mode moves your real mouse/keyboard and requires --live.",
                  file=sys.stderr)
            return 2
        print("DRIVE mode: winfall will use your real mouse and keyboard.")
        print("Esc twice stops it. Risky actions still ask first.")
        try:
            typed = input("Type DRIVE to confirm: ").strip()
        except EOFError:
            typed = ""
        if typed != "DRIVE":
            print("not confirmed; nothing was run.")
            return 2
        try:
            executor = WindowsExecutor()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    else:
        executor = DryRunExecutor()

    provider = None
    try:
        config = resolve_provider(args.provider)
        if config.has_key:
            provider = OpenAICompatProvider(config)
        else:
            print(f"note: {config.key_env} is not set; instant commands still "
                  "work, planner tasks will explain what to set.")
    except ValueError as exc:
        print(f"provider error: {exc}", file=sys.stderr)
        return 2

    def capture():
        return capture_screen()

    capture_fn = capture
    if mode is not Mode.DRIVE:
        # Dry-run/guide may proceed blind with a warning if Pillow is missing.
        try:
            import PIL  # noqa: F401
        except ImportError:
            print('note: Pillow missing, planner gets no screenshot. '
                  'pip install "winfall[capture]"')
            capture_fn = None
    agent = Agent(provider=provider, executor=executor,
                  gate=SafetyGate(mode, confirm=_confirm),
                  capture_fn=capture_fn, max_turns=args.max_turns,
                  voice_enabled=args.voice, speak_fn=speak,
                  point_fn=show_point if mode is Mode.GUIDE else None)
    print(f"mode: {mode.value}   task: {task}")
    try:
        result = agent.run(task)
    except CaptureUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nstopped by Ctrl+C")
        return 130
    print(f"summary: {result.summary or '(no done command)'}")
    if result.blocked:
        print(f"blocked commands: {len(result.blocked)}")
    if result.log_path:
        print(f"log: {result.log_path}")
    return 0


def cmd_replay(args) -> int:
    path = Path(args.path)
    files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    entries = []
    for file in files:
        if not file.exists():
            print(f"no such file: {file}", file=sys.stderr)
            return 2
        for line in file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(json.loads(line))
    if not entries:
        print("no run log entries found.")
        return 0
    print(f"{'command':44} {'ok':4} {'capture':>8} {'infer':>8} {'dispatch':>9}")
    totals = {"capture_ms": 0.0, "inference_ms": 0.0, "dispatch_ms": 0.0}
    for entry in entries:
        print(f"{str(entry.get('command', ''))[:44]:44} "
              f"{'yes' if entry.get('allowed') else 'no':4} "
              f"{entry.get('capture_ms', 0):8.1f} "
              f"{entry.get('inference_ms', 0):8.1f} "
              f"{entry.get('dispatch_ms', 0):9.2f}")
        for key in totals:
            totals[key] += float(entry.get(key, 0) or 0)
    print(f"{len(entries)} action(s); total ms — capture {totals['capture_ms']:.1f}, "
          f"inference {totals['inference_ms']:.1f}, "
          f"dispatch {totals['dispatch_ms']:.2f}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="winfall",
        description="Talk, it clicks — voice + screen agent for Windows. "
                    "Dry-run by default.")
    parser.add_argument("--version", action="version",
                        version=f"winfall {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check platform, extras and provider keys")
    sub.add_parser("demo", help="scripted dry-run; no key, network or input")
    run = sub.add_parser("run", help="run a task (dry-run unless told otherwise)")
    run.add_argument("--text", help="the task, e.g. \"open notepad and type hello\"")
    run.add_argument("--voice", action="store_true",
                     help="take the task from the microphone; speak replies")
    run.add_argument("--mode", choices=[m.value for m in Mode],
                     default=Mode.DRY_RUN.value)
    run.add_argument("--live", action="store_true",
                     help="required with --mode drive (real mouse/keyboard)")
    run.add_argument("--provider",
                     help="vendor:model, e.g. openrouter:anthropic/claude-haiku-4.5 "
                          "or ollama:llama3.2-vision")
    run.add_argument("--max-turns", type=int, default=10)
    replay = sub.add_parser("replay", help="timing table from run logs")
    replay.add_argument("path", nargs="?", default="runs/")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"doctor": cmd_doctor, "demo": cmd_demo,
               "run": cmd_run, "replay": cmd_replay}[args.command]
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
