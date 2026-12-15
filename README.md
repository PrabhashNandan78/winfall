# Winfall

**The open-source Skydive alternative for Windows. Talk, it clicks.**

Winfall is a voice + screen agent for Windows in the style of OpenAI
Skydive: say or type what you want, it looks at your screen, plans one
command per line, passes every command through a safety gate, and acts — or,
by default, only shows you what it *would* do. Unlike Skydive, Winfall is
free and open source (MIT), runs on Windows, and works with any model:
OpenAI, Anthropic-style OpenRouter models, Gemini, NVIDIA, or a local Ollama
model that keeps your screen on your own machine.

> **Status: alpha (v0.3.0).** 123 unit tests pass; v0.2.0 was verified on
> Windows 11 (dry-run/instant/trading), and v0.3.0 adds the MCP server,
> background mode and push-to-talk — those still need their first verified
> run on a real Windows machine and with real MCP clients. Expect rough
> edges; dry-run first, always.

## Winfall vs Skydive vs Freefall

|  | Winfall | OpenAI Skydive | Freefall |
|---|---|---|---|
| Platform | **Windows** | macOS | macOS |
| Open source | Yes, MIT | No | Yes, MIT |
| Models | Any: OpenAI, OpenRouter, Gemini, NVIDIA, local Ollama | OpenAI | Any |
| Price | Free (you pay your model usage, or $0 local) | Paid plan | Free (model usage) |
| Modes | Dry-run, Guide, Background, Drive | — | Dry-run, Background, Drive, Guide |
| Instant no-model commands | Yes | — | Yes |
| Trading profile | Yes (stack control, risk settings, guide-only broker safety) | No | No |
| Background mode / MCP server | Yes | — | Yes |
| Live mode (always-on voice+screen) | Roadmap | — | Preview |

Winfall is not affiliated with OpenAI or Freefall. "Skydive" is used here
only to describe the category of product Winfall is an alternative to.

## Features

- **Dry-run by default.** Nothing is clicked or typed until you explicitly
  choose drive mode with `--live` and type `DRIVE` to confirm.
- **Instant commands, no model.** "scroll down", "next tab", "zoom in",
  "press ctrl+t", "click", "type hello", "open notepad", "again" — matched
  locally, no API key, no network.
- **Any model.** One `vendor:model` string picks the planner: OpenAI,
  OpenRouter, Gemini, NVIDIA, a local Ollama model, or any OpenAI-compatible
  server. No vendor SDKs; the core is Python stdlib only.
- **Commands run as they stream.** The planner writes one command per line and
  each line is dispatched the moment it is complete.
- **Safety gate.** Guide mode only points and explains, never acts. Sending,
  deleting, paying or transferring asks first. Typing passwords/OTPs is
  refused outright. Esc twice stops drive mode.
- **Change-gated screenshots.** Unchanged frames are not resent to the model.
- **Timing logs.** Every action records capture/inference/dispatch
  milliseconds to `runs/*.jsonl`; `winfall replay runs/` prints the table.
- **Voice (optional).** Microphone input via SpeechRecognition; spoken replies
  via Windows SAPI, no key needed.
- **Background mode.** Acts inside one app through its UI Automation
  element table (`press #3`, `type #5 "hello"`) while your pointer stays
  put and another app can stay in front. Password fields are never listed
  or typed into. Needs the `[background]` extra.
- **MCP server.** `winfall mcp` lets Codex, Claude Code or Cursor observe
  the screen, run tasks and act — through the same safety gate. Dry-run
  unless you start it with `--allow-drive`; confirm-required actions are
  refused over MCP (no human confirm channel).
- **Push-to-talk + companion.** `winfall talk`: hold Ctrl+Space, speak,
  release to run; a small on-screen pill shows idle / listening /
  thinking / working / done.
- **Trading profile.** Nandan-style stack control merged in: "start
  everything", connection report, morning brief, risk settings with hard
  ceilings and confirm-before-apply, journal/paper score — all instant, no
  model. Hard rules: Winfall **never places or closes trades**, broker
  windows are guide-only (no drive input, no screenshots), reconnect is
  always your click, bridges are never closed. See
  [docs/TRADING.md](docs/TRADING.md).

## Install (Windows)

Requires Python 3.11+.

```powershell
git clone https://github.com/PrabhashNandan78/winfall
cd winfall
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[capture,voice,background]"
```

The core has zero required dependencies; `[capture]` adds Pillow for
screenshots, `[voice]` adds SpeechRecognition (microphone input also needs
PyAudio: `pip install PyAudio`), and `[background]` adds uiautomation for
background mode.

## Quickstart

```powershell
winfall doctor   # platform, extras, which provider keys are set (names only)
winfall demo     # scripted fake planner, dry-run: no key, no network, no input
```

Instant commands need no key at all:

```powershell
winfall run --text "scroll down"
winfall run --text "open notepad"
```

Planner tasks need a model. Set one key in your environment (never commit it):

```powershell
$env:OPENROUTER_API_KEY = "..."
winfall run --text "open notepad and type hello"                 # dry-run plan
winfall run --text "show me the save button" --mode guide        # points, never acts
winfall run --text "open notepad and type hello" --mode drive --live
```

Or keep everything on your machine with a local vision model:

```powershell
winfall run --text "open notepad and type hello" --provider ollama:llama3.2-vision
```

Voice:

```powershell
winfall run --voice            # speak the task; replies are spoken back
winfall talk                   # push-to-talk: hold Ctrl+Space, release to run
```

Background mode (act inside one app, pointer stays put):

```powershell
winfall run --mode background --live --target "Notepad" --text "type hello in the editor"
```

Trading profile (copy `winfall.example.toml` to `winfall.toml` first):

```powershell
winfall trading status                                   # connection report
winfall run --profile trading --text "start everything"  # dry-run plan
winfall run --profile trading --text "set risk to 50"    # confirm to apply
winfall trading brief                                    # morning brief
```

## Modes

| Mode | What it does | Your mouse/keyboard |
|---|---|---|
| `dry-run` (default) | Plans, logs, prints every command | untouched |
| `guide` | Points with an on-screen marker and explains; acting commands are blocked | untouched |
| `background` | Acts inside the target app via UI Automation elements (`press #N`); needs `--live` + typed `BACKGROUND` | never moves |
| `drive` | Real input via `SendInput`; needs `--live` + typed `DRIVE` confirmation | moves — Esc twice stops |

## Command grammar

The planner (and the logs) speak one command per line; coordinates are
screenshot pixels:

```
click X Y [left|right|middle]   double X Y        move X Y
drag X1 Y1 X2 Y2                scroll X Y DX DY  (DY negative = down)
type "text"                     press KEY[+KEY]   wait MS
open "app name"                 say "short reply" point X Y "label"
press #N                        focus #N          type #N "text"
done "summary"
```

## Use it from other agents (MCP)

`winfall mcp` serves MCP over stdio: `winfall_observe`, `winfall_run_task`,
`winfall_task_status`, `winfall_tasks`, `winfall_act`, `winfall_decide`,
`winfall_point`, `winfall_stop`, `winfall_set_mode`. It starts in dry-run;
drive/background acting needs `--allow-drive`. Trading safety always applies
over MCP: order actions refused, broker windows guide-only (no screenshot,
no input), confirm-required actions refused.

Claude Code:

```powershell
claude mcp add winfall -- winfall mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.winfall]
command = "winfall"
args = ["mcp"]
```

Cursor (`.cursor/mcp.json`):

```json
{ "mcpServers": { "winfall": { "command": "winfall", "args": ["mcp"] } } }
```

Add `"--allow-drive"` to `args` only when you want the other agent to really
act; add `"--profile", "trading"` for the trading profile.

## Privacy

While a planner task runs, a downscaled screenshot and your task text are sent
to the model provider you picked — that is how screen agents work. Instant
commands send nothing. A local Ollama model keeps everything on your machine.
API keys are read from environment variables only and are never logged or
written to disk. Do not run planner tasks while banking, trading or password
managers are on screen. See [SECURITY.md](SECURITY.md).

## Roadmap

- Live mode: always-on voice + screen session with a realtime model
- Private mode: capture only one app's window, mask everything else
- Packaged Windows installer (no Python needed)
- Signed releases and published latency benchmarks

Architecture notes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

## Credit

Inspired by [Freefall](https://github.com/walidboulanouar/freefall), the
open-source voice + screen agent for macOS, and built as a Windows
alternative to OpenAI Skydive. Winfall is an original, independent
implementation and is not affiliated with Freefall or OpenAI.

## License

MIT — see [LICENSE](LICENSE).
