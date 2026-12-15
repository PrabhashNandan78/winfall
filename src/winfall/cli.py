"""winfall command line: doctor | demo | run | replay | trading.

Default is always dry-run. The trading profile merges Nandan-style stack
control (start/close apps, connection report, risk settings, journal) with
hard rules: never places/closes trades, broker windows are guide-only.
"""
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
from .trading import (SettingsError, TradingAssistant, foreground_window_title,
                      load_config, parse_trading_command)
from .voice import VoiceUnavailable, speak, transcribe_once


def _confirm(prompt: str) -> bool:
    try:
        answer = input(f"{prompt}\nType yes to allow: ").strip().lower()
    except EOFError:
        return False
    return answer == "yes"


def _load_trading_config(args):
    return load_config(getattr(args, "config", None))


def cmd_doctor(args) -> int:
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
    print("trading profile:")
    try:
        config = _load_trading_config(args)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"  config       : error ({exc})")
        return 0
    print(f"  config       : {config.config_path or 'not found (defaults; copy winfall.example.toml to winfall.toml)'}")
    names = ", ".join(a.name for a in config.apps) or "none"
    print(f"  apps         : {len(config.apps)} configured ({names})")
    print(f"  settings file: {config.settings_file} "
          f"({'exists' if config.settings_file.exists() else 'not created yet'})")
    journal = config.journal_path
    print(f"  journal      : {journal or 'not configured'}"
          + (f" ({'exists' if journal.exists() else 'missing'})" if journal else ""))
    print(f"  status file  : {config.status_file or 'not configured'}")
    print("  safety       : never places/closes trades; broker windows "
          "guide-only; bridges never closed")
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

    trading_assistant = None
    trading_intent = None
    gate = SafetyGate(mode, confirm=_confirm)
    if getattr(args, "profile", "default") == "trading":
        try:
            trading_config = _load_trading_config(args)
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            print(f"trading config error: {exc}", file=sys.stderr)
            return 2
        trading_assistant = TradingAssistant(
            trading_config, dry_run=not args.live)
        gate = SafetyGate(mode, confirm=_confirm, profile="trading",
                          broker_patterns=trading_config.broker_patterns,
                          foreground_title_fn=foreground_window_title)
        intent = trading_intent = parse_trading_command(task, trading_config)
        acting = intent is not None and intent.action in (
            "start_everything", "close_everything", "start_app", "close_app",
            "restart_app", "set_setting", "confirm")
        if args.live and acting and mode is not Mode.DRIVE:
            print("LIVE trading profile: stack/settings changes will really "
                  "happen (trades are still never placed or closed).")
            try:
                typed = input("Type LIVE to confirm: ").strip()
            except EOFError:
                typed = ""
            if typed != "LIVE":
                print("not confirmed; nothing was run.")
                return 2
        elif not args.live and acting:
            print("trading profile: dry-run (add --live to really start/close "
                  "apps or apply settings).")

    provider = None
    if trading_intent is not None:
        pass  # instant trading command: no planner needed
    else:
        try:
            config = resolve_provider(args.provider)
            if config.has_key:
                provider = OpenAICompatProvider(config)
            else:
                print(f"note: {config.key_env} is not set; instant commands "
                      "still work, planner tasks will explain what to set.")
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
                  gate=gate,
                  capture_fn=capture_fn, max_turns=args.max_turns,
                  voice_enabled=args.voice, speak_fn=speak,
                  point_fn=show_point if mode is Mode.GUIDE else None,
                  trading_assistant=trading_assistant,
                  trading_confirm=_confirm if args.live else None)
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
    if not (trading_intent is not None and result.instant):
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


def _trading_assistant(args, live: bool) -> TradingAssistant:
    return TradingAssistant(_load_trading_config(args), dry_run=not live)


def _typed_confirmation(word: str, what: str) -> bool:
    print(what)
    try:
        return input(f"Type {word} to confirm: ").strip() == word
    except EOFError:
        return False


def cmd_trading(args) -> int:
    try:
        config = _load_trading_config(args)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"trading config error: {exc}", file=sys.stderr)
        return 2
    action = args.trading_command
    if action in ("status", "brief", "journal", "paper-score"):
        assistant = TradingAssistant(config, dry_run=True)
        text = {"status": "what's connected", "brief": "morning brief",
                "journal": "close the day",
                "paper-score": "paper score"}[action]
        print(assistant.handle(text).text)
        return 0
    if action == "settings":
        assistant = TradingAssistant(config, dry_run=not args.live)
        if not args.set:
            print(assistant.handle("what are my settings").text)
            return 0
        if "=" not in args.set:
            print("use --set risk=50 (keys: risk, loss, target, rr)",
                  file=sys.stderr)
            return 2
        key, _, raw = args.set.partition("=")
        try:
            value = float(raw)
        except ValueError:
            print(f"not a number: {raw!r}", file=sys.stderr)
            return 2
        response = assistant.handle(f"set {key.strip()} to {value:g}")
        if response is None:
            print(f"unknown setting {key!r} (keys: risk, loss, target, rr)",
                  file=sys.stderr)
            return 2
        print(response.text)
        if response.needs_confirmation:
            if not args.live:
                print("dry-run: not applied. Re-run with --live to apply "
                      "after confirmation.")
                assistant.handle("cancel")
                return 0
            if _confirm("Apply this setting change?"):
                print(assistant.handle("confirm").text)
            else:
                print(assistant.handle("cancel").text)
        return 0
    if action in ("start", "close"):
        live = bool(args.live)
        assistant = TradingAssistant(config, dry_run=not live)
        if args.all or not args.app:
            text = "start everything" if action == "start" else "close everything"
        else:
            text = f"{action} {' '.join(args.app)}"
        if live and not _typed_confirmation(
                "LIVE", f"LIVE: really {action} "
                        f"{'the whole stack' if args.all or not args.app else ' '.join(args.app)}? "
                        "Trades are never placed or closed."):
            print("not confirmed; nothing was run.")
            return 2
        response = assistant.handle(text, confirm=_confirm if live else None)
        print(response.text)
        if response.needs_confirmation and not live:
            print("dry-run: confirmation not taken; nothing happened.")
            assistant.handle("cancel")
        return 0
    print(f"unknown trading command: {action}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="winfall",
        description="Talk, it clicks — voice + screen agent for Windows. "
                    "Dry-run by default.")
    parser.add_argument("--version", action="version",
                        version=f"winfall {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor",
                            help="check platform, extras and provider keys")
    doctor.add_argument("--config", help="path to winfall.toml")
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
    run.add_argument("--profile", choices=["default", "trading"],
                     default="default",
                     help="trading: Nandan-style stack/settings/journal "
                          "commands + hard trading safety (never trades)")
    run.add_argument("--config", help="path to winfall.toml (trading profile)")
    replay = sub.add_parser("replay", help="timing table from run logs")
    replay.add_argument("path", nargs="?", default="runs/")
    trading = sub.add_parser(
        "trading", help="trading profile: stack, settings, journal "
                        "(dry-run by default; never places/closes trades)")
    trading.add_argument("--config", help="path to winfall.toml")
    tsub = trading.add_subparsers(dest="trading_command", required=True)
    for name, help_text in (
            ("status", "connection report for the configured stack"),
            ("brief", "morning brief: connections, settings, paper score"),
            ("journal", "close-the-day summary from the journal"),
            ("paper-score", "paper-trading score vs the abort line")):
        cmd = tsub.add_parser(name, help=help_text)
        cmd.add_argument("--config", default=argparse.SUPPRESS,
                         help="path to winfall.toml")
    for name in ("start", "close"):
        cmd = tsub.add_parser(name, help=f"{name} stack app(s); dry-run "
                                         "unless --live")
        cmd.add_argument("app", nargs="*", help="app name (default: whole stack)")
        cmd.add_argument("--all", action="store_true", help="whole stack")
        cmd.add_argument("--live", action="store_true",
                         help="really start/close (typed confirmation)")
        cmd.add_argument("--config", default=argparse.SUPPRESS,
                         help="path to winfall.toml")
    settings = tsub.add_parser("settings", help="show or set risk settings")
    settings.add_argument("--set", metavar="KEY=VALUE",
                          help="e.g. risk=50, loss=200, target=1000, rr=2.5")
    settings.add_argument("--live", action="store_true",
                          help="apply after confirmation (default: dry-run)")
    settings.add_argument("--config", default=argparse.SUPPRESS,
                          help="path to winfall.toml")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"doctor": cmd_doctor, "demo": cmd_demo,
               "run": cmd_run, "replay": cmd_replay,
               "trading": cmd_trading}[args.command]
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
