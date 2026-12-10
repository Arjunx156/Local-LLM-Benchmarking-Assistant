"""Turn an answer into a grade.

Every grader returns a Grade. The rule that shapes this package: a grader that could not do
its job returns `ungraded` with a reason, never a made-up number. Ungraded answers are left
out of the averages and counted in plain sight.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Bump when a grader's behaviour changes, so stored grades are known to be out of date.
VERSION = 1

GRADED = "graded"
UNGRADED = "ungraded"


@dataclass(frozen=True)
class Grade:
    status: str
    score: float | None
    reason: str
    detail: dict = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        if (self.status == GRADED) != (self.score is not None):
            raise ValueError("a graded answer needs a score, and an ungraded one must not have one")
        if self.score is not None and not 0 <= self.score <= 1:
            raise ValueError(f"score {self.score} is outside 0 to 1")


def graded(score: float, reason: str, **detail) -> Grade:
    return Grade(GRADED, float(score), reason, detail)


def ungraded(reason: str, **detail) -> Grade:
    return Grade(UNGRADED, None, reason, detail)


from llmbench.graders import code, text  # noqa: E402  (they use the helpers above)


def grade(spec: dict, answer: str, judge=None) -> Grade:
    """Grade one answer. `judge` is only needed for checklist tasks."""
    kind = spec["type"]
    if kind == "number":
        return text.number(answer, spec["answer"], spec.get("tolerance", 1e-6))
    if kind == "choice":
        return text.choice(answer, spec["options"], spec["answer"])
    if kind == "text":
        return text.accept(answer, spec["accept"])
    if kind == "code":
        return code.run(answer, spec["function"], spec["cases"])
    if kind == "checklist":
        if judge is None:
            return ungraded("needs a judge model, and none was given")
        return judge.checklist(answer, spec["points"], spec.get("max_words"))
    return ungraded(f"no grader called '{kind}'")
