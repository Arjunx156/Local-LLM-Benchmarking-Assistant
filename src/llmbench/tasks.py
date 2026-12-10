"""Load and validate benchmark suites.

A suite is a JSON file. Every task names its grader, so a suite needs no code of its own.
Validation is strict: a typo in a suite should fail loudly before any model runs, not
quietly score every model zero.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

SUITES_DIR = Path(__file__).parent / "suites"

REQUIRED = {
    "number": {"answer"},
    "choice": {"answer", "options"},
    "text": {"accept"},
    "code": {"function", "cases"},
    "checklist": {"points"},
}
MAX_TOKENS = {"number": 200, "choice": 120, "text": 60, "code": 400, "checklist": 320}


class SuiteError(ValueError):
    """A suite file is malformed."""


@dataclass(frozen=True)
class Task:
    id: str
    suite: str
    prompt: str
    grader: dict = field(hash=False)
    lang: str = "en"
    group: str = ""
    max_tokens: int = 200

    @property
    def kind(self) -> str:
        return self.grader["type"]


def _check(task: dict, suite: str, seen: set[str]) -> Task:
    where = f"{suite}/{task.get('id', '?')}"
    for key in ("id", "prompt", "grader"):
        if not task.get(key):
            raise SuiteError(f"{where}: missing '{key}'")
    if task["id"] in seen:
        raise SuiteError(f"{where}: duplicate id")
    seen.add(task["id"])

    grader = task["grader"]
    kind = grader.get("type")
    if kind not in REQUIRED:
        raise SuiteError(f"{where}: unknown grader '{kind}'")
    missing = REQUIRED[kind] - grader.keys()
    if missing:
        raise SuiteError(f"{where}: {kind} grader needs {', '.join(sorted(missing))}")
    if kind == "choice" and grader["answer"] not in grader["options"]:
        raise SuiteError(f"{where}: answer '{grader['answer']}' is not one of the options")
    if kind in {"code", "checklist", "text"}:
        listed = grader[{"code": "cases", "checklist": "points", "text": "accept"}[kind]]
        if not listed:
            raise SuiteError(f"{where}: {kind} grader has nothing to check against")

    return Task(
        id=task["id"],
        suite=suite,
        prompt=task["prompt"],
        grader=grader,
        lang=task.get("lang", "en"),
        group=task.get("group", ""),
        max_tokens=task.get("max_tokens", MAX_TOKENS[kind]),
    )


def available(directory: Path = SUITES_DIR) -> list[str]:
    return sorted(p.stem for p in directory.glob("*.json"))


def load(name: str, directory: Path = SUITES_DIR) -> list[Task]:
    path = directory / f"{name}.json"
    if not path.exists():
        raise SuiteError(f"no suite called '{name}'. Available: {', '.join(available(directory))}")
    data = json.loads(path.read_text(encoding="utf-8"))
    seen: set[str] = set()
    tasks = [_check(t, name, seen) for t in data["tasks"]]
    if not tasks:
        raise SuiteError(f"{name}: no tasks")
    return tasks


def load_many(names: list[str] | None, directory: Path = SUITES_DIR) -> list[Task]:
    chosen = names or available(directory)
    if "all" in chosen:
        chosen = available(directory)
    return [task for name in chosen for task in load(name, directory)]
