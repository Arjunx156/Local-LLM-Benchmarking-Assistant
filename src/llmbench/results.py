"""Turn saved answers and grades into the numbers people read."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from llmbench import stats
from llmbench.graders import Grade, ungraded
from llmbench.store import Store, answer_key, grader_key
from llmbench.tasks import Task

LANGUAGES = {"en": "English", "hi": "Hindi", "ml": "Malayalam", "te": "Telugu", "ta": "Tamil"}


@dataclass
class Row:
    """One model's answer to one task."""

    task: Task
    grade: Grade
    answer: dict | None

    @property
    def score(self) -> float | None:
        return self.grade.score


@dataclass
class ModelResult:
    name: str
    info: dict
    rows: list[Row] = field(default_factory=list)

    @property
    def graded(self) -> list[Row]:
        return [r for r in self.rows if r.score is not None]

    @property
    def ungraded(self) -> list[Row]:
        return [r for r in self.rows if r.score is None]

    def by_suite(self) -> dict[str, list[Row]]:
        groups: dict[str, list[Row]] = {}
        for row in self.rows:
            groups.setdefault(row.task.suite, []).append(row)
        return groups

    def suite_scores(self) -> dict[str, float | None]:
        out = {}
        for suite, rows in self.by_suite().items():
            scores = [r.score for r in rows if r.score is not None]
            out[suite] = stats.mean(scores) if scores else None
        return out

    @property
    def overall(self) -> float | None:
        """Average of the suite scores, so every suite counts the same."""
        scores = [s for s in self.suite_scores().values() if s is not None]
        return stats.mean(scores) if scores else None

    @property
    def interval(self) -> tuple[float, float] | None:
        groups = [
            [r.score for r in rows if r.score is not None] for rows in self.by_suite().values()
        ]
        return stats.interval(groups)

    def language_scores(self) -> dict[str, float | None]:
        groups: dict[str, list[float]] = {}
        for row in self.rows:
            if row.task.suite == "languages" and row.score is not None:
                groups.setdefault(row.task.lang, []).append(row.score)
        return {code: stats.mean(s) for code, s in groups.items()}

    def _median(self, name: str) -> float | None:
        values = [r.answer[name] for r in self.rows if r.answer and r.answer[name] > 0]
        return median(values) if values else None

    @property
    def tokens_per_s(self) -> float | None:
        return self._median("tokens_per_s")

    @property
    def ttft_ms(self) -> float | None:
        return self._median("ttft_ms")


@dataclass
class Comparison:
    better: str
    worse: str
    gap: float
    p: float
    shared: int

    @property
    def clear(self) -> bool:
        return self.p < 0.05


@dataclass
class Results:
    models: list[ModelResult]
    comparisons: list[Comparison]
    facts: dict

    @property
    def suites(self) -> list[str]:
        return list(dict.fromkeys(r.task.suite for m in self.models for r in m.rows))

    @property
    def languages(self) -> list[str]:
        used = {r.task.lang for m in self.models for r in m.rows if r.task.suite == "languages"}
        return [code for code in LANGUAGES if code in used]


def gather(store: Store, names: list[str], tasks: list[Task]) -> Results:
    judge = store.fact("judge")
    digest = judge["digest"] if judge else None
    models = []
    for name in names:
        info = store.model(name)
        if info is None:
            continue
        rows = []
        for task in tasks:
            key = answer_key(info["digest"], task)
            answer = store.answer(key)
            if answer is None:
                grade = ungraded("no answer saved")
            else:
                grade = store.grade(key, grader_key(task, digest)) or ungraded(
                    "needs a judge model" if task.kind == "checklist" else "not graded yet"
                )
            rows.append(Row(task, grade, answer))
        models.append(ModelResult(name, info, rows))
    models.sort(key=lambda m: (m.overall is None, -(m.overall or 0), m.name))
    facts = {"machine": store.fact("machine"), "ollama": store.fact("ollama"), "judge": judge}
    return Results(models, compare(models), facts)


def compare(models: list[ModelResult]) -> list[Comparison]:
    """Every pair, on the tasks both were graded on, corrected for making many comparisons."""
    found = []
    for i, first in enumerate(models):
        for second in models[i + 1 :]:
            theirs = {r.task.id: r.score for r in second.graded}
            pairs = [(r.score, theirs[r.task.id]) for r in first.graded if r.task.id in theirs]
            if not pairs:
                continue
            a, b = [x for x, _ in pairs], [y for _, y in pairs]
            gap, names = stats.mean(a) - stats.mean(b), (first.name, second.name)
            if gap < 0:
                gap, names = -gap, names[::-1]
            found.append(Comparison(*names, gap, stats.paired_p(a, b), len(pairs)))
    for item, p in zip(found, stats.holm([c.p for c in found]), strict=True):
        item.p = p
    return found
