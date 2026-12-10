"""A small client for the Ollama HTTP API."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

import httpx

DEFAULT_HOST = "http://localhost:11434"
# The same context size everywhere: changing it makes Ollama reload the model.
CONTEXT = 4096
TEMPERATURE = 0.0
SEED = 7
_THINKING = re.compile(r"<think>.*?(</think>|\Z)", re.DOTALL)


class OllamaError(RuntimeError):
    """Ollama refused or failed a request. The message is safe to show to a person."""


@dataclass
class Model:
    name: str
    digest: str
    size_mb: float
    parameters: str
    quantization: str


@dataclass
class Reply:
    text: str
    finished: bool  # False when the model hit the token limit
    prompt_tokens: int
    output_tokens: int
    ttft_ms: float  # time to first token, measured here
    generate_ms: float  # time spent producing tokens, reported by Ollama
    total_ms: float

    @property
    def tokens_per_s(self) -> float:
        return self.output_tokens / (self.generate_ms / 1000) if self.generate_ms > 0 else 0.0


class Ollama:
    def __init__(self, host: str = DEFAULT_HOST, timeout: float = 600, transport=None):
        self.host = host.rstrip("/")
        self._http = httpx.Client(
            base_url=self.host,
            timeout=httpx.Timeout(timeout, connect=10),
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Ollama:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.ConnectError as exc:
            raise OllamaError(
                f"cannot reach Ollama at {self.host}. Start it with: ollama serve"
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(f"request to Ollama failed: {exc or type(exc).__name__}") from exc
        if response.status_code != 200:
            raise OllamaError(_message(response))
        return response.json()

    def version(self) -> str:
        return self._request("GET", "/api/version").get("version", "unknown")

    def models(self) -> list[Model]:
        found = []
        for m in self._request("GET", "/api/tags").get("models", []):
            details = m.get("details") or {}
            found.append(
                Model(
                    name=m["name"],
                    digest=m.get("digest", ""),
                    size_mb=m.get("size", 0) / 1024**2,
                    parameters=details.get("parameter_size", "?"),
                    quantization=details.get("quantization_level", "?"),
                )
            )
        return found

    def find(self, name: str) -> Model:
        """Match 'llama3' to 'llama3:latest', as Ollama itself does."""
        installed = self.models()
        for candidate in (name, f"{name}:latest"):
            for model in installed:
                if model.name == candidate:
                    return model
        have = ", ".join(sorted(m.name for m in installed)) or "none"
        raise OllamaError(
            f"model '{name}' is not installed. Run: ollama pull {name}  (installed: {have})"
        )

    def warm_up(self, name: str) -> None:
        """Load the model, so load time is not counted against its first answer."""
        self._request(
            "POST",
            "/api/generate",
            json={"model": name, "keep_alive": "15m", "options": {"num_ctx": CONTEXT}},
        )

    def unload(self, name: str) -> None:
        """Free the memory before the next model loads."""
        self._request("POST", "/api/generate", json={"model": name, "keep_alive": 0})

    def memory_mb(self, name: str) -> float | None:
        """Memory the loaded model takes up, not what the whole machine is using."""
        for m in self._request("GET", "/api/ps").get("models", []):
            if m.get("name") == name or m.get("model") == name:
                return m.get("size", 0) / 1024**2
        return None

    def generate(
        self,
        model: str,
        prompt: str,
        *,
        max_tokens: int = 200,
        seed: int = SEED,
        schema: dict | None = None,
    ) -> Reply:
        """Stream one answer. With a schema, Ollama is made to return matching JSON."""
        payload: dict = {
            "model": model,
            "prompt": prompt,
            "stream": True,
            "keep_alive": "15m",
            "options": {
                "temperature": TEMPERATURE,
                "seed": seed,
                "num_predict": max_tokens,
                "num_ctx": CONTEXT,
            },
        }
        if schema is not None:
            payload["format"] = schema

        started = time.perf_counter()
        first: float | None = None
        parts: list[str] = []
        last: dict | None = None
        try:
            with self._http.stream("POST", "/api/generate", json=payload) as response:
                if response.status_code != 200:
                    response.read()
                    raise OllamaError(_message(response))
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise OllamaError(str(chunk["error"]))
                    if chunk.get("response"):
                        if first is None:
                            first = time.perf_counter()
                        parts.append(chunk["response"])
                    if chunk.get("done"):
                        last = chunk
        except httpx.ConnectError as exc:
            raise OllamaError(
                f"cannot reach Ollama at {self.host}. Start it with: ollama serve"
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(
                f"the connection broke mid-answer: {exc or type(exc).__name__}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise OllamaError("Ollama sent a line that is not JSON") from exc

        if last is None:
            raise OllamaError("the answer stopped before Ollama said it was done")

        ended = time.perf_counter()
        return Reply(
            text=_THINKING.sub("", "".join(parts)).strip(),
            finished=last.get("done_reason", "stop") != "length",
            prompt_tokens=last.get("prompt_eval_count", 0),
            output_tokens=last.get("eval_count", 0),
            ttft_ms=((first or ended) - started) * 1000,
            generate_ms=last.get("eval_duration", 0) / 1e6,
            total_ms=(ended - started) * 1000,
        )


def _message(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error") or response.text)
    except ValueError:
        return f"Ollama answered with status {response.status_code}"
