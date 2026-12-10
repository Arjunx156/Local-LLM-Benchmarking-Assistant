"""A stand-in for Ollama, so tests need no models and no network."""

from __future__ import annotations

import json

import httpx

from llmbench.ollama import Ollama


class FakeOllama:
    """Answers requests from a function: reply(model, prompt, body) -> text, or an Exception."""

    def __init__(self, reply, models=("alpha", "beta")):
        self.reply = reply
        self.models = list(models)
        self.prompts: list[tuple[str, str]] = []
        self.calls: list[str] = []
        self.done_reason = "stop"

    def client(self) -> Ollama:
        return Ollama(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "test"})
        if path == "/api/tags":
            listed = [
                {
                    "name": f"{m}:latest",
                    "digest": f"sha-{m}",
                    "size": 2**30,
                    "details": {"parameter_size": "1B", "quantization_level": "Q4"},
                }
                for m in self.models
            ]
            return httpx.Response(200, json={"models": listed})
        if path == "/api/ps":
            return httpx.Response(
                200, json={"models": [{"name": f"{m}:latest", "size": 2**30} for m in self.models]}
            )
        body = json.loads(request.content)
        if "prompt" not in body:
            self.calls.append("unload" if body.get("keep_alive") == 0 else "load")
            return httpx.Response(200, json={"done": True})
        self.prompts.append((body["model"], body["prompt"]))
        text = self.reply(body["model"], body["prompt"], body)
        if isinstance(text, Exception):
            return httpx.Response(500, json={"error": str(text)})
        lines = [{"response": text, "done": False}]
        lines.append(
            {
                "response": "",
                "done": True,
                "done_reason": self.done_reason,
                "prompt_eval_count": 10,
                "eval_count": 20,
                "eval_duration": 2_000_000_000,
            }
        )
        return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
