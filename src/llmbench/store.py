"""Keep answers and grades in one SQLite file.

Answers are the slow, expensive part, so each is saved the moment it arrives and found again
by what produced it: the exact model weights, the prompt and the settings. Stopping a run
loses nothing, and grades can be recomputed without asking any model again.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

from llmbench import graders, judge, ollama
from llmbench.graders import Grade
from llmbench.ollama import Model, Reply
from llmbench.tasks import Task

_SCHEMA = """
CREATE TABLE IF NOT EXISTS models (name TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS answers (
    key TEXT PRIMARY KEY, model TEXT NOT NULL, task TEXT NOT NULL,
    data TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS grades (
    answer TEXT NOT NULL, grader TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (answer, grader));
CREATE TABLE IF NOT EXISTS facts (name TEXT PRIMARY KEY, data TEXT NOT NULL);
"""


def _hash(*parts) -> str:
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def answer_key(digest: str, task: Task) -> str:
    settings = [ollama.CONTEXT, ollama.TEMPERATURE, ollama.SEED, task.max_tokens]
    return _hash(digest, task.prompt, settings)


def grader_key(task: Task, judge_digest: str | None) -> str:
    """Changes when the grader, its settings or the judge change, which forces a regrade."""
    if task.kind == "checklist":
        return _hash(task.grader, graders.VERSION, judge_digest, judge.PROMPT_VERSION)
    return _hash(task.grader, graders.VERSION)


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _get(self, sql: str, *args) -> dict | None:
        row = self._db.execute(sql, args).fetchone()
        return json.loads(row[0]) if row else None

    def _put(self, sql: str, *args) -> None:
        with self._db:
            self._db.execute(sql, args)

    # Models

    def save_model(self, model: Model, **extra) -> None:
        known = self.model(model.name) or {}
        kept = known if known.get("digest") == model.digest else {}
        data = {**kept, **model.__dict__, **extra}
        self._put("INSERT OR REPLACE INTO models VALUES (?, ?)", model.name, json.dumps(data))

    def model(self, name: str) -> dict | None:
        return self._get("SELECT data FROM models WHERE name = ?", name)

    def models(self) -> list[dict]:
        rows = self._db.execute("SELECT data FROM models ORDER BY name")
        return [json.loads(r[0]) for r in rows]

    # Answers

    def save_answer(self, key: str, model: str, task: str, reply: Reply) -> None:
        data = json.dumps({**reply.__dict__, "tokens_per_s": reply.tokens_per_s})
        self._put(
            "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?)",
            key,
            model,
            task,
            data,
            time.time(),
        )

    def answer(self, key: str) -> dict | None:
        return self._get("SELECT data FROM answers WHERE key = ?", key)

    # Grades

    def save_grade(self, answer: str, grader: str, grade: Grade) -> None:
        self._put(
            "INSERT OR REPLACE INTO grades VALUES (?, ?, ?, ?)",
            answer,
            grader,
            json.dumps(grade.__dict__),
            time.time(),
        )

    def grade(self, answer: str, grader: str) -> Grade | None:
        data = self._get("SELECT data FROM grades WHERE answer = ? AND grader = ?", answer, grader)
        return Grade(**data) if data else None

    # Facts about the run, such as the machine and the judge

    def set_fact(self, name: str, value) -> None:
        self._put("INSERT OR REPLACE INTO facts VALUES (?, ?)", name, json.dumps(value))

    def fact(self, name: str):
        row = self._db.execute("SELECT data FROM facts WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None
