"""Get answers, then grade them. The two steps are separate so either can be repeated alone."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field

from llmbench import graders, machine
from llmbench.judge import Judge, JudgeCheck
from llmbench.judge import check as check_judge
from llmbench.ollama import Ollama, OllamaError
from llmbench.store import Store, answer_key, grader_key
from llmbench.tasks import Task

Say = Callable[[str], None]


@dataclass
class Progress:
    new: int = 0
    reused: int = 0
    failures: list[str] = field(default_factory=list)


def collect_answers(
    client: Ollama, store: Store, names: list[str], tasks: list[Task], say: Say = print
) -> Progress:
    """Ask every model every task it has not answered yet.

    One model is loaded at a time and one question is asked at a time. That is slower than
    sending questions in parallel, but a queue would count waiting as thinking time.
    """
    models = [client.find(n) for n in names]  # fail before any work if one is missing
    store.set_fact("machine", machine.describe())
    store.set_fact("ollama", client.version())

    progress = Progress()
    for model in models:
        store.save_model(model)
        todo = [t for t in tasks if store.answer(answer_key(model.digest, t)) is None]
        progress.reused += len(tasks) - len(todo)
        if not todo:
            say(f"{model.name}: all {len(tasks)} answers already saved")
            continue
        say(f"{model.name}: {len(todo)} to answer, {len(tasks) - len(todo)} already saved")
        try:
            client.warm_up(model.name)
            for i, task in enumerate(todo, 1):
                reply = _ask(client, model.name, task, progress)
                if reply is None:
                    say(f"  [{i}/{len(todo)}] {task.id}: failed")
                    continue
                store.save_answer(answer_key(model.digest, task), model.name, task.id, reply)
                progress.new += 1
                say(f"  [{i}/{len(todo)}] {task.id}: {reply.tokens_per_s:.1f} tokens/s")
            store.save_model(model, memory_mb=client.memory_mb(model.name))
        finally:
            quietly(client.unload, model.name)
    return progress


def _ask(client: Ollama, model: str, task: Task, progress: Progress):
    for attempt in (1, 2):
        try:
            return client.generate(model, task.prompt, max_tokens=task.max_tokens)
        except OllamaError as exc:
            if attempt == 2:
                progress.failures.append(f"{model} {task.id}: {exc}")
    return None


def quietly(call, *args) -> None:
    with contextlib.suppress(OllamaError):
        call(*args)


def qualify(
    client: Ollama, store: Store, name: str, tasks: list[Task], say: Say = print
) -> JudgeCheck:
    """Test a judge on answers with known verdicts. The result is saved per judge."""
    digest = client.find(name).digest
    fact = f"judge-check:{digest}:{grader_key(_fingerprint(tasks), digest)}"
    if saved := store.fact(fact):
        return JudgeCheck(**{k: saved[k] for k in JudgeCheck.__dataclass_fields__})
    say(f"checking whether {name} can judge")
    result = check_judge(
        Judge(client, name),
        tasks,
        lambda done, total: say(f"  [{done}/{total}]"),
    )
    store.set_fact(fact, result.to_dict())
    return result


def _fingerprint(tasks: list[Task]) -> Task:
    points = [t.grader["points"] for t in tasks if t.kind == "checklist"]
    return Task("check", "check", "check", {"type": "checklist", "points": points})


def grade_all(
    store: Store,
    names: list[str],
    tasks: list[Task],
    judge: Judge | None = None,
    judge_digest: str | None = None,
    say: Say = print,
) -> Progress:
    """Grade every saved answer that has no current grade. Grouped by task, not by model."""
    progress = Progress()
    models = [m for n in names if (m := store.model(n))]
    for task in tasks:
        if task.kind == "checklist" and judge is None:
            continue
        for model in models:
            key = answer_key(model["digest"], task)
            answer = store.answer(key)
            if answer is None:
                continue
            fingerprint = grader_key(task, judge_digest)
            if store.grade(key, fingerprint):
                progress.reused += 1
                continue
            result = graders.grade(task.grader, answer["text"], judge)
            store.save_grade(key, fingerprint, result)
            progress.new += 1
            if task.kind == "checklist":
                say(f"  {task.id} {model['name']}: {result.reason}")
            if result.status == graders.UNGRADED:
                progress.failures.append(f"{model['name']} {task.id}: {result.reason}")
    return progress
