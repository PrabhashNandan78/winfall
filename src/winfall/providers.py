"""Any-model planner over OpenAI-compatible chat completions (urllib only).

Pick a planner with one string: ``vendor:model`` — e.g.
``openrouter:anthropic/claude-haiku-4.5``, ``ollama:llama3.2-vision``.
Keys come from environment variables only and are never logged or written.
Command lines are yielded as they stream in, so the first click does not wait
for the model to finish writing the second line.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field

from .commands import GRAMMAR_HELP

SYSTEM_PROMPT = f"""You are Winfall, a Windows screen agent. You see a screenshot
and a task. Reply with ONLY command lines, one per line, no explanations, no
markdown. Coordinates are screenshot pixels. Available commands:
{GRAMMAR_HELP}
Use say for a short spoken update. End with done "summary" when the task is
complete. Never type passwords or one-time codes."""

# vendor -> (base_url, key env var or None, default model)
VENDORS = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
                   "openai/gpt-4o-mini"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai",
               "GEMINI_API_KEY", "gemini-2.0-flash"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY",
               "meta/llama-3.2-90b-vision-instruct"),
    "ollama": ("http://localhost:11434/v1", None, "llama3.2-vision"),
    "lmstudio": ("http://localhost:1234/v1", None, "local-model"),
    "vllm": ("http://localhost:8000/v1", None, None),
    # Anthropic native Messages API (not OpenAI-compatible): handled by
    # AnthropicProvider below.
    "anthropic": ("https://api.anthropic.com", "ANTHROPIC_API_KEY",
                  "claude-haiku-4-5"),
    "custom": (None, "WINFALL_API_KEY", None),  # base URL from WINFALL_BASE_URL
}

# Local servers may be pointed elsewhere without code changes.
_BASE_URL_ENV = {"lmstudio": "LMSTUDIO_BASE_URL", "vllm": "VLLM_BASE_URL",
                 "ollama": "OLLAMA_BASE_URL"}


@dataclass
class ProviderConfig:
    vendor: str
    model: str
    base_url: str
    key_env: str | None
    api_key: str | None = field(default=None, repr=False)  # never printed

    @property
    def has_key(self) -> bool:
        return self.key_env is None or bool(self.api_key)


def resolve_provider(spec: str | None = None, env=None) -> ProviderConfig:
    env = os.environ if env is None else env
    spec = spec or env.get("WINFALL_PROVIDER") or "openrouter"
    vendor, _, model = spec.partition(":")
    vendor = vendor.strip().lower()
    if vendor not in VENDORS:
        raise ValueError(f"unknown vendor {vendor!r}; choose from {sorted(VENDORS)}")
    base_url, key_env, default_model = VENDORS[vendor]
    if vendor in _BASE_URL_ENV and env.get(_BASE_URL_ENV[vendor]):
        base_url = env[_BASE_URL_ENV[vendor]]
    if vendor == "custom":
        base_url = env.get("WINFALL_BASE_URL")
        if not base_url:
            raise ValueError("custom vendor needs WINFALL_BASE_URL in the environment")
    model = model.strip() or env.get("WINFALL_MODEL") or default_model
    if not model:
        raise ValueError(f"no model given for {vendor}; use {vendor}:<model>")
    api_key = env.get(key_env) if key_env else None
    return ProviderConfig(vendor, model, base_url.rstrip("/"), key_env, api_key)


class OpenAICompatProvider:
    def __init__(self, config: ProviderConfig, timeout: float = 120.0) -> None:
        self.config = config
        self.timeout = timeout

    def stream_commands(self, task: str, frame_b64: str | None = None,
                        history: list[str] | None = None,
                        elements_text: str | None = None):
        """Yield command lines as the model streams them."""
        if not self.config.has_key:
            raise RuntimeError(
                f"No API key: set {self.config.key_env} in the environment, "
                "or use a local model with --provider ollama:<model>.")
        user_content: list[dict] = [{"type": "text", "text": f"Task: {task}"}]
        if elements_text:
            user_content[0]["text"] += (
                "\nUI Automation elements of the target window (background "
                "mode: act with press #N / focus #N / type #N \"text\"; "
                "password fields are never listed):\n" + elements_text)
        if history:
            user_content[0]["text"] += "\nAlready done:\n" + "\n".join(history)
        if frame_b64:
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{frame_b64}"},
            })
        payload = {
            "model": self.config.model,
            "stream": True,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.config.api_key}"}
                        if self.config.api_key else {})},
            method="POST",
        )
        buffer = ""
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    delta = chunk["choices"][0]["delta"].get("content") or ""
                except (ValueError, KeyError, IndexError):
                    continue
                buffer += delta
                while "\n" in buffer:
                    complete, buffer = buffer.split("\n", 1)
                    if complete.strip():
                        yield complete.strip()
        if buffer.strip():
            yield buffer.strip()


    def complete_text(self, prompt: str, system: str = "") -> str:
        """One-shot non-streaming completion (fast decider questions)."""
        if not self.config.has_key:
            raise RuntimeError(
                f"No API key: set {self.config.key_env} in the environment.")
        payload = {"model": self.config.model, "stream": False,
                   "messages": ([{"role": "system", "content": system}]
                                if system else [])
                   + [{"role": "user", "content": prompt}]}
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.config.api_key}"}
                        if self.config.api_key else {})},
            method="POST")
        with urllib.request.urlopen(request, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"] or ""


class AnthropicProvider:
    """Anthropic native Messages API planner (urllib, SSE streaming).

    Same stream_commands/complete_text surface as OpenAICompatProvider.
    ``opener`` is injectable for tests (defaults to urllib.request.urlopen).
    """

    def __init__(self, config: ProviderConfig, timeout: float = 120.0,
                 opener=None, max_tokens: int = 1024) -> None:
        self.config = config
        self.timeout = timeout
        self.opener = opener or urllib.request.urlopen
        self.max_tokens = max_tokens

    def _request(self, task, frame_b64, history, elements_text, stream):
        if not self.config.has_key:
            raise RuntimeError(
                "No API key: set ANTHROPIC_API_KEY in the environment.")
        text = f"Task: {task}"
        if elements_text:
            text += ("\nUI Automation elements of the target window "
                     "(background mode: act with press #N / focus #N / "
                     "type #N \"text\"; password fields are never "
                     "listed):\n" + elements_text)
        if history:
            text += "\nAlready done:\n" + "\n".join(history)
        content: list[dict] = [{"type": "text", "text": text}]
        if frame_b64:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": frame_b64}})
        payload = {"model": self.config.model,
                   "max_tokens": self.max_tokens, "stream": stream,
                   "system": SYSTEM_PROMPT,
                   "messages": [{"role": "user", "content": content}]}
        return urllib.request.Request(
            f"{self.config.base_url}/v1/messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "x-api-key": self.config.api_key or "",
                     "anthropic-version": "2023-06-01"},
            method="POST")

    def stream_commands(self, task, frame_b64=None, history=None,
                        elements_text=None):
        request = self._request(task, frame_b64, history, elements_text,
                                 stream=True)
        buffer = ""
        with self.opener(request, timeout=self.timeout) as response:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if event.get("type") != "content_block_delta":
                    continue
                buffer += event.get("delta", {}).get("text") or ""
                while "\n" in buffer:
                    complete, buffer = buffer.split("\n", 1)
                    if complete.strip():
                        yield complete.strip()
        if buffer.strip():
            yield buffer.strip()

    def complete_text(self, prompt: str, system: str = "") -> str:
        if not self.config.has_key:
            raise RuntimeError(
                "No API key: set ANTHROPIC_API_KEY in the environment.")
        payload = {"model": self.config.model, "max_tokens": 256,
                   "messages": [{"role": "user", "content": prompt}]}
        if system:
            payload["system"] = system
        request = urllib.request.Request(
            f"{self.config.base_url}/v1/messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "x-api-key": self.config.api_key or "",
                     "anthropic-version": "2023-06-01"},
            method="POST")
        with self.opener(request, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "".join(block.get("text", "")
                       for block in data.get("content", [])
                       if block.get("type") == "text")


def make_provider(spec: str | None = None, env=None):
    """Resolve vendor:model and return the right provider class."""
    config = resolve_provider(spec, env=env)
    if config.vendor == "anthropic":
        return AnthropicProvider(config)
    return OpenAICompatProvider(config)


class FakeProvider:
    """Scripted planner for demo/tests: no network, no key, no input."""

    DEFAULT_SCRIPT = [
        'say "Demo mode: planning on a fake screen, clicking nothing."',
        'point 640 360 "the centre of the screen"',
        'click 640 360',
        'type "hello from winfall"',
        'done "demo finished"',
    ]

    def __init__(self, script: list[str] | None = None) -> None:
        self.script = list(script or self.DEFAULT_SCRIPT)
        self.calls = 0

    def stream_commands(self, task, frame_b64=None, history=None,
                        elements_text=None):
        self.calls += 1
        self.last_elements_text = elements_text
        yield from self.script

    def complete_text(self, prompt: str, system: str = "") -> str:
        return getattr(self, "decider_reply", "yes")
