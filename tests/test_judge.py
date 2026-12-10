import json

import pytest
from fake_ollama import FakeOllama

from llmbench import tasks
from llmbench.judge import Judge, JudgeError, check, trials

POINTS = ["it rains", "it pours"]
TASKS = [t for t in tasks.load_many(["summaries", "reasoning"]) if t.kind == "checklist"]


def judge(reply):
    fake = FakeOllama(lambda model, prompt, body: reply)
    return Judge(fake.client(), "alpha"), fake


def test_score_is_the_share_of_points_covered():
    j, _ = judge('{"p1": true, "p2": false}')
    grade = j.checklist("It is raining.", POINTS)
    assert grade.score == 0.5
    assert grade.detail["missed"] == ["it pours"]


@pytest.mark.parametrize(
    "reply", ["", "Score: 7/10", '{"p1": true}', '{"p1": 1, "p2": "yes"}', "[]"]
)
def test_a_broken_judge_leaves_the_answer_ungraded(reply):
    """Version 1 turned all of these into a score of 0.5."""
    j, fake = judge(reply)
    grade = j.checklist("It is raining.", POINTS)
    assert grade.status == "ungraded"
    assert grade.score is None
    assert len(fake.prompts) == 2  # it tried again first


def test_ollama_failing_leaves_the_answer_ungraded():
    j, _ = judge(RuntimeError("out of memory"))
    assert "out of memory" in j.checklist("text", POINTS).reason


def test_words_past_the_limit_are_not_shown_to_the_judge():
    j, fake = judge('{"p1": true, "p2": true}')
    j.checklist("one two\nthree four", POINTS, max_words=3)
    assert "one two\nthree\n>>>" in fake.prompts[0][1]


def test_retries_use_a_new_seed():
    seeds = []
    fake = FakeOllama(lambda m, p, body: seeds.append(body["options"]["seed"]) or "nonsense")
    with pytest.raises(JudgeError):
        Judge(fake.client(), "alpha").verdicts("text", POINTS)
    assert len(set(seeds)) == 2


def test_an_empty_answer_needs_no_judge():
    j, fake = judge("unused")
    assert j.checklist("  ", POINTS).score == 0
    assert fake.prompts == []


def says(verdict):
    """A judge that decides each point with verdict(point, answer)."""

    def reply(model, prompt, body):
        points, answer = prompt.split("ANSWER:\n<<<\n")
        wanted = body["format"]["required"]
        found = dict(line.split(": ", 1) for line in points.splitlines() if line.startswith("p"))
        return json.dumps({n: verdict(found[n], answer) for n in wanted})

    return Judge(FakeOllama(reply).client(), "alpha")


def test_a_perfect_judge_is_trusted():
    result = check(says(lambda point, answer: point in answer), TASKS)
    assert result.balanced_accuracy == 1
    assert result.trusted


@pytest.mark.parametrize("always", [True, False])
def test_a_judge_that_always_says_the_same_is_not_trusted(always):
    result = check(says(lambda point, answer: always), TASKS)
    assert result.balanced_accuracy == 0.5
    assert not result.trusted


def test_a_judge_that_fails_is_not_trusted():
    j, _ = judge("nonsense")
    result = check(j, TASKS)
    assert result.failures == result.trials
    assert result.balanced_accuracy == 0
    assert not result.trusted


def test_trials_cover_all_none_and_some():
    made = trials(TASKS)
    assert len(made) == 3 * len(TASKS)
    assert {tuple(sorted(set(truth))) for _, _, truth in made} == {(True,), (False,), (False, True)}
