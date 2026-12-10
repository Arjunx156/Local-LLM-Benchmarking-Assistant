import json

import pytest

from llmbench import tasks
from llmbench.tasks import SuiteError

ALL = tasks.load_many(None)

# A known-good answer for every coding task, to prove each one can be passed.
SOLUTIONS = {
    "fizzbuzz": "def fizzbuzz(n):\n    s = 'Fizz' * (n % 4 == 0) + 'Buzz' * (n % 7 == 0)\n    return s or str(n)",
    "count_runs": "def count_runs(s):\n    return sum(1 for i, c in enumerate(s) if i == 0 or s[i-1] != c)",
    "is_palindrome": "def is_palindrome(s):\n    s = [c.lower() for c in s if c.isalnum()]\n    return s == s[::-1]",
    "tribonacci": "def tribonacci(n):\n    a, b, c = 0, 0, 1\n    for _ in range(n):\n        a, b, c = b, c, a+b+c\n    return a",
    "first_index": "from bisect import bisect_left\ndef first_index(x, t):\n    i = bisect_left(x, t)\n    return i if i < len(x) and x[i] == t else -1",
    "find_duplicates": "def find_duplicates(x):\n    return sorted({v for v in x if x.count(v) > 1})",
    "flatten": "def flatten(x):\n    return [z for y in x for z in (flatten(y) if isinstance(y, list) else [y])]",
    "rank_scores": "def rank_scores(d):\n    return sorted(d, key=lambda k: (-d[k], k))",
    "balanced_brackets": "def balanced_brackets(s):\n    st = []\n    for c in s:\n        if c in '([{':\n            st.append(c)\n        elif c in ')]}' and (not st or st.pop() + c not in ('()', '[]', '{}')):\n            return False\n    return not st",
    "merge_ranges": "def merge_ranges(r):\n    out = []\n    for a, b in sorted(r):\n        if out and a <= out[-1][1]:\n            out[-1][1] = max(b, out[-1][1])\n        else:\n            out.append([a, b])\n    return out",
}


def test_ids_are_unique_across_suites():
    assert len({t.id for t in ALL}) == len(ALL)


@pytest.mark.parametrize("task", [t for t in ALL if t.kind == "code"], ids=lambda t: t.id)
def test_every_coding_task_can_be_passed(task):
    from llmbench.graders import grade

    answer = f"```python\n{SOLUTIONS[task.grader['function']]}\n```"
    result = grade(task.grader, answer)
    assert result.score == 1, result.reason


@pytest.mark.parametrize(
    "task", [t for t in ALL if t.kind in {"number", "choice", "text"}], ids=lambda t: t.id
)
def test_every_short_task_accepts_its_own_answer(task):
    from llmbench.graders import grade

    g = task.grader
    if g["type"] == "choice":
        answers = g["options"][g["answer"]]
    elif g["type"] == "text":
        answers = g["accept"]
    else:
        answers = [f"{g['answer']:g}" if g["answer"] < 1e6 else str(g["answer"])]
    for answer in answers:
        assert grade(g, answer).score == 1, answer


def test_prompts_do_not_contain_their_answers():
    """Version 1 asked about bones in a way that gave the answer away."""
    from llmbench.graders.text import accept

    for t in ALL:
        if t.kind == "text":
            assert accept(t.prompt, t.grader["accept"]).score == 0, t.id


def test_each_language_has_the_same_questions():
    by_lang = {}
    for t in tasks.load("languages"):
        by_lang.setdefault(t.lang, []).append((t.group, t.grader["answer"]))
    assert len(by_lang) == 5
    assert all(group == by_lang["en"] for group in by_lang.values())


@pytest.mark.parametrize(
    "task, problem",
    [
        ({"id": "a", "prompt": "p"}, "missing 'grader'"),
        ({"id": "a", "prompt": "p", "grader": {"type": "vibes"}}, "unknown grader"),
        ({"id": "a", "prompt": "p", "grader": {"type": "number"}}, "needs answer"),
        (
            {"id": "a", "prompt": "p", "grader": {"type": "checklist", "points": []}},
            "nothing to check",
        ),
        (
            {
                "id": "a",
                "prompt": "p",
                "grader": {"type": "choice", "options": {"x": ["x"]}, "answer": "y"},
            },
            "not one of the options",
        ),
    ],
)
def test_bad_suites_are_rejected(tmp_path, task, problem):
    (tmp_path / "bad.json").write_text(json.dumps({"tasks": [task]}))
    with pytest.raises(SuiteError, match=problem):
        tasks.load("bad", tmp_path)


def test_unknown_suite_lists_the_real_ones():
    with pytest.raises(SuiteError, match="languages"):
        tasks.load("nope")
