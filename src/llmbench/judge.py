"""Use a model to grade answers that plain code cannot, such as summaries.

Asking a small model for "a score from 1 to 10" gives numbers that mean little. Here the judge
gets a checklist and says, point by point, whether the answer covers it. Ollama is made to
return matching JSON. If the judge still fails, the answer is left ungraded.

`check` tests the judge itself on answers whose correct verdict is already known.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from llmbench.graders import Grade, graded, ungraded
from llmbench.ollama import Ollama, OllamaError
from llmbench.tasks import Task

PROMPT_VERSION = 1
# Points come before the answer, so Ollama can reuse its work when many answers share them.
PASS_MARK = 0.8
_MAX_CHARS = 4000

_PROMPT = """You are checking whether an answer covers certain points.

For each point, reply true if the answer says it, even in different words. Reply false if the \
answer leaves it out, contradicts it, or is about something else.

POINTS:
{points}

ANSWER:
<<<
{answer}
>>>

Reply with JSON only, one true or false per point."""


def first_words(text: str, count: int) -> str:
    """Keep the first words of a text, so padding or copying the source earns nothing extra."""
    ends = [m.end() for m in re.finditer(r"\S+", text)]
    return text if len(ends) <= count else text[: ends[count - 1]]


class JudgeError(RuntimeError):
    """The judge did not give a usable verdict."""


@dataclass
class Judge:
    client: Ollama
    model: str
    attempts: int = 2

    def verdicts(self, answer: str, points: list[str]) -> list[bool]:
        """One true or false per point. Raises JudgeError rather than guessing."""
        names = [f"p{i}" for i in range(1, len(points) + 1)]
        schema = {
            "type": "object",
            "properties": {n: {"type": "boolean"} for n in names},
            "required": names,
        }
        listed = "\n".join(f"{n}: {p}" for n, p in zip(names, points, strict=True))
        prompt = _PROMPT.format(answer=answer[:_MAX_CHARS], points=listed)

        problem = "no reply"
        for attempt in range(self.attempts):
            try:
                reply = self.client.generate(
                    self.model,
                    prompt,
                    max_tokens=20 * len(points) + 30,
                    seed=attempt + 1,
                    schema=schema,
                )
            except OllamaError as exc:
                problem = str(exc)
                continue
            try:
                data = json.loads(reply.text)
                values = [data[n] for n in names]
            except (ValueError, KeyError, TypeError):
                problem = f"reply was not the JSON asked for: {reply.text[:80]!r}"
                continue
            if all(isinstance(v, bool) for v in values):
                return values
            problem = "a verdict was not true or false"
        raise JudgeError(problem)

    def checklist(self, answer: str, points: list[str], max_words: int | None = None) -> Grade:
        if max_words:
            answer = first_words(answer, max_words)
        if not answer.strip():
            return graded(0, "the answer was empty")
        try:
            verdicts = self.verdicts(answer, points)
        except JudgeError as exc:
            return ungraded(f"the judge failed: {exc}")
        covered = sum(verdicts)
        missed = [p for p, ok in zip(points, verdicts, strict=True) if not ok]
        return graded(
            covered / len(points), f"covers {covered} of {len(points)} points", missed=missed
        )


@dataclass
class JudgeCheck:
    """How often a judge is right on answers with a known verdict."""

    model: str
    covered_right: int  # points that were covered, and it said so
    covered_total: int
    missing_right: int  # points that were missing, and it said so
    missing_total: int
    failures: int
    trials: int

    @property
    def balanced_accuracy(self) -> float:
        """Average of both rates, so a judge that always says yes scores 0.5, not more."""
        if not self.covered_total or not self.missing_total:
            return 0.0
        return (
            self.covered_right / self.covered_total + self.missing_right / self.missing_total
        ) / 2

    @property
    def trusted(self) -> bool:
        return self.failures == 0 and self.balanced_accuracy >= PASS_MARK

    def to_dict(self) -> dict:
        return {
            **self.__dict__,
            "balanced_accuracy": round(self.balanced_accuracy, 4),
            "trusted": self.trusted,
            "pass_mark": PASS_MARK,
        }


def trials(tasks: list[Task]) -> list[tuple[str, list[str], list[bool]]]:
    """Answers whose verdict is known: all points covered, none covered, and half covered."""
    lists = [t.grader["points"] for t in tasks if t.kind == "checklist"]
    made = []
    for i, points in enumerate(lists):
        other = lists[(i + 1) % len(lists)]
        half = len(points) // 2
        made.append(("\n".join(f"- {p}" for p in points), points, [True] * len(points)))
        if len(lists) > 1:
            made.append(("\n".join(f"- {p}" for p in other), points, [False] * len(points)))
        if half:
            made.append(
                (
                    "\n".join(f"- {p}" for p in points[:half]),
                    points,
                    [True] * half + [False] * (len(points) - half),
                )
            )
    return made


def check(judge: Judge, tasks: list[Task], on_trial=None) -> JudgeCheck:
    result = JudgeCheck(judge.model, 0, 0, 0, 0, 0, 0)
    made = trials(tasks)
    for answer, points, truth in made:
        result.trials += 1
        try:
            said = judge.verdicts(answer, points)
        except JudgeError:
            result.failures += 1
            said = [not t for t in truth]  # a failed verdict counts as wrong, not as skipped
        for got, want in zip(said, truth, strict=True):
            if want:
                result.covered_total += 1
                result.covered_right += got
            else:
                result.missing_total += 1
                result.missing_right += not got
        if on_trial:
            on_trial(result.trials, len(made))
    return result
