"""AI helpers: other AIs JARVIS may ask for advice, with no say-so needed each time.

A helper is either a model FCC already serves (any provider plugged into FCC: Groq,
Gemini, OpenRouter, GitHub Copilot...) or a direct OpenAI-style API with its own key
(GitHub Models, or any OpenAI-compatible API found on GitHub). Every helper is
advice-only: it gets JARVIS's question and can look up JARVIS's tool list, nothing
else. Questions that look like they carry private details are stopped. Keys stay in
FCC's config folder and are never shown to JARVIS.
"""

import contextlib
import ipaddress
import json
import re
import socket
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from .advisor import Advisor, Sender, ToolCatalog

MAX_HELPERS = 8
PRESETS: dict[str, dict[str, str]] = {
    "github_models": {
        "label": "GitHub Models",
        "base_url": "https://models.github.ai/inference",
        "model": "openai/gpt-4.1-mini",
        "key_url": "https://github.com/settings/personal-access-tokens",
        "key_note": "A GitHub token with the Models: read permission. Free, with daily limits.",
    },
}
_PRIVATE = (
    (re.compile(r"[A-Za-z]:\\|(?:^|\s)/(?:home|Users|mnt|root)/"), "a file path"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "an email address"),
    (re.compile(r"(?:\+?\d[\s().-]?){9,}"), "a phone number"),
    (
        re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|xox[bap]|AIza)[-_A-Za-z0-9]{12,}"),
        "a key or password",
    ),
    (
        re.compile(r"(?i)\b(?:password|passwd|api[_ -]?key|secret|token)\s*[:=]"),
        "a key or password",
    ),
    (re.compile(r"https?://\S*[?&](?:token|key|sig|auth)=", re.I), "a private link"),
)
LOCAL_PREFIXES = ("lmstudio/", "llamacpp/", "ollama/")


class HelperError(RuntimeError):
    """A helper could not answer (or the question was stopped)."""


def privacy_problem(question: str) -> str | None:
    if len(question) > 1500:
        return "the question is too long: ask in general terms, not with pasted notes"
    for pattern, what in _PRIVATE:
        if pattern.search(question):
            return f"the question seems to contain {what}"
    return None


def _addresses(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, 443)]


def public_https(url: str, resolve: Callable[[str], list[str]] | None = None) -> str:
    """An https URL whose host is on the public internet (no localhost or private networks)."""
    parts = urlsplit(url.strip())
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise ValueError("Use an https:// web address.")
    try:
        addresses = (resolve or _addresses)(parts.hostname)
    except OSError as exc:
        raise ValueError(f"{parts.hostname} could not be found.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise ValueError(f"{parts.hostname} is not a public internet address.")
    return url.strip().rstrip("/")


def openai_sender(base_url: str, key: str, http: httpx.Client | None = None) -> Sender:
    """Let the advisor talk to any OpenAI-style chat API (GitHub Models...).

    The advisor speaks the Anthropic messages format; this translates both ways.
    """
    client = http or httpx.Client(timeout=httpx.Timeout(120.0, connect=5.0))

    def send(body: Mapping[str, Any]) -> Mapping[str, Any]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": str(body.get("system", ""))}
        ]
        for m in body.get("messages", []):
            content = m.get("content")
            if isinstance(content, str):
                messages.append({"role": m["role"], "content": content})
                continue
            blocks = [b for b in content or [] if isinstance(b, dict)]
            if m["role"] == "assistant":
                calls = [
                    {
                        "id": b.get("id"),
                        "type": "function",
                        "function": {
                            "name": b.get("name"),
                            "arguments": json.dumps(b.get("input") or {}),
                        },
                    }
                    for b in blocks
                    if b.get("type") == "tool_use"
                ]
                text = "\n".join(
                    str(b.get("text", "")) for b in blocks if b.get("type") == "text"
                )
                messages.append(
                    {
                        "role": "assistant",
                        "content": text,
                        **({"tool_calls": calls} if calls else {}),
                    }
                )
            else:
                messages.extend(
                    {
                        "role": "tool",
                        "tool_call_id": b.get("tool_use_id"),
                        "content": str(b.get("content", "")),
                    }
                    for b in blocks
                    if b.get("type") == "tool_result"
                )
        out: dict[str, Any] = {
            "model": body.get("model"),
            "messages": messages,
            "max_tokens": body.get("max_tokens", 1200),
        }
        if body.get("tools"):
            out["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                    },
                }
                for t in body["tools"]
            ]
        try:
            response = client.post(
                f"{base_url}/chat/completions",
                json=out,
                headers={"Authorization": f"Bearer {key}"},
            )
        except httpx.HTTPError as exc:
            raise HelperError(f"could not reach the helper: {exc}") from exc
        if response.status_code >= 400:
            raise HelperError(
                f"the helper answered {response.status_code}: {response.text[:200]}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise HelperError("the helper did not answer in JSON") from exc
        choices = data.get("choices") if isinstance(data, dict) else None
        first = choices[0] if isinstance(choices, list) and choices else None
        message = first.get("message") if isinstance(first, dict) else None
        message = message if isinstance(message, dict) else {}
        content = message.get("content")
        if isinstance(content, list):  # some APIs answer in parts: keep the words
            content = "".join(
                str(p.get("text", "")) for p in content if isinstance(p, dict)
            )
        blocks: list[dict[str, Any]] = []
        if content:
            blocks.append({"type": "text", "text": str(content)})
        calls = message.get("tool_calls")
        for call in calls if isinstance(calls, list) else []:
            if not isinstance(call, dict):
                continue
            function = call.get("function")
            function = function if isinstance(function, dict) else {}
            try:
                args = json.loads(function.get("arguments") or "{}")
            except ValueError:
                args = {}
            blocks.append(
                {
                    "type": "tool_use",
                    "id": call.get("id"),
                    "name": function.get("name"),
                    "input": args,
                }
            )
        return {"content": blocks}

    return send


def _usable_entry(h: Any) -> bool:
    """A saved helper with everything asking it needs (a hand-edited file may lack parts)."""
    if not isinstance(h, dict):
        return False
    if not all(isinstance(h.get(k), str) and h[k].strip() for k in ("name", "model")):
        return False
    if h.get("kind") == "fcc":
        return True
    return h.get("kind") == "openai" and all(
        isinstance(h.get(k), str) and h[k].strip() for k in ("base_url", "key")
    )


class AiHelpers:
    def __init__(
        self,
        folder: Path,
        fcc_sender: Callable[[], Sender] | None = None,
        *,
        http: httpx.Client | None = None,
        resolve: Callable[[str], list[str]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.folder = folder
        self._fcc_sender = fcc_sender
        self._http = http
        self._resolve = resolve
        self._clock = clock
        self._lock = threading.Lock()
        self.helpers: list[dict[str, Any]] = self._read()

    # ---------- storage ----------
    @property
    def _path(self) -> Path:
        return self.folder / "orb_ai_helpers.json"

    def _read(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8-sig"))
            found = data.get("helpers", [])
        except OSError, ValueError, AttributeError:
            return []
        return (
            [h for h in found if _usable_entry(h)][:MAX_HELPERS]
            if isinstance(found, list)
            else []
        )

    def _write(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"helpers": self.helpers}, indent=1), encoding="utf-8"
        )
        with contextlib.suppress(OSError):  # keys: owner only (best effort on Windows)
            tmp.chmod(0o600)
        tmp.replace(self._path)

    def public(self) -> dict[str, Any]:
        return {
            "helpers": [
                {k: v for k, v in h.items() if k != "key"}
                | {"has_key": bool(h.get("key"))}
                for h in self.helpers
            ],
            "presets": PRESETS,
        }

    # ---------- managing ----------
    def add(
        self, name: str, model: str, *, base_url: str = "", key: str = ""
    ) -> dict[str, Any]:
        name = " ".join(str(name).split())[:40]
        model = str(model).strip()[:200]
        if not name or not model:
            raise ValueError("A helper needs a name and a model.")
        helper: dict[str, Any] = {"name": name, "model": model}
        if base_url:
            helper.update(
                kind="openai",
                base_url=public_https(base_url, self._resolve),
                key=str(key).strip(),
            )
            if not helper["key"]:
                raise ValueError("A direct API helper needs its key.")
        else:
            helper["kind"] = (
                "fcc"  # a model FCC serves, e.g. groq/llama-3.3-70b-versatile
            )
        with self._lock:
            self.helpers = [
                h for h in self.helpers if h["name"].casefold() != name.casefold()
            ]
            if len(self.helpers) >= MAX_HELPERS:
                raise ValueError(f"At most {MAX_HELPERS} helpers.")
            self.helpers.append(helper)
            self._write()
        return self.public()

    def remove(self, name: str) -> dict[str, Any]:
        with self._lock:
            self.helpers = [
                h for h in self.helpers if h["name"].casefold() != str(name).casefold()
            ]
            self._write()
        return self.public()

    def usable(self, local_only: bool) -> list[dict[str, Any]]:
        if not local_only:
            return list(self.helpers)
        return [
            h
            for h in self.helpers
            if h["kind"] == "fcc" and h["model"].lower().startswith(LOCAL_PREFIXES)
        ]

    # ---------- asking ----------
    def _sender(self, helper: Mapping[str, Any]) -> Sender:
        if helper["kind"] == "openai":
            return openai_sender(helper["base_url"], helper["key"], self._http)
        if self._fcc_sender is None:
            raise HelperError("FCC's model gateway is not available.")
        return self._fcc_sender()

    def ask(
        self,
        question: str,
        catalog: ToolCatalog,
        *,
        local_only: bool,
        helper: str = "",
        compare: bool = False,
    ) -> dict[str, Any]:
        question = (question or "").strip()
        if not question:
            raise HelperError("Ask a question.")
        problem = privacy_problem(question)
        if problem:
            raise HelperError(f"Not sent: {problem}. Ask in general terms.")
        pool = self.usable(local_only)
        if helper:
            pool = [h for h in pool if h["name"].casefold() == helper.casefold()]
        if not pool:
            raise HelperError(
                "No AI helper is set up"
                + (" that runs on this PC (Local only is on)" if local_only else "")
                + ". The owner adds them in the orb settings (AI helpers)."
            )
        answers, failures = [], []
        for h in pool:
            try:
                advice = Advisor(self._sender(h), model=h["model"]).advise(
                    question, catalog
                )
            except (HelperError, RuntimeError, httpx.HTTPError, ValueError) as exc:
                failures.append(f"{h['name']}: {exc}"[:200])
                continue
            answers.append({"helper": h["name"], "advice": advice})
            if not compare or len(answers) >= 2:
                break
        self._log(question, answers, failures)
        if not answers:
            raise HelperError("No helper could answer: " + "; ".join(failures))
        return {
            "answers": answers,
            "failed": failures,
            "note": "Advice only: you decide. Check facts against real sources.",
        }

    def _log(
        self, question: str, answers: list[dict[str, Any]], failures: list[str]
    ) -> None:
        line = {
            "at": self._clock(),
            "question": question[:500],
            "helpers": [a["helper"] for a in answers],
            "failed": failures,
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / "orb_ai_log.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(line, ensure_ascii=False) + "\n")
