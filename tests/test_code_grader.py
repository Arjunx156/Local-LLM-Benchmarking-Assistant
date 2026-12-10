import time

import pytest

from llmbench.graders.code import extract, run

DOUBLE = [{"args": [2], "returns": 4}, {"args": [0], "returns": 0}]
RIGHT = "```python\ndef double(x):\n    return x * 2\n```"


def test_right_code_passes():
    assert run(RIGHT, "double", DOUBLE).score == 1


def test_wrong_code_fails_and_says_where():
    grade = run("```python\ndef double(x):\n    return x + 2\n```", "double", DOUBLE)
    assert grade.score == 0
    assert "double(0) gave 2, expected 0" in grade.reason


def test_code_split_over_two_blocks_is_joined():
    """Version 1 ran only the longest block, and marked answers like this wrong."""
    answer = f"Here is the function:\n{RIGHT}\nCall it like this:\n```python\nprint(double(2))\n```"
    assert run(answer, "double", DOUBLE).score == 1


def test_printing_the_answer_is_not_enough():
    """Version 1 compared printed output, so this passed."""
    assert run("```python\nprint(4)\n```", "double", DOUBLE).score == 0


def test_other_languages_and_sample_output_are_skipped():
    answer = f"```bash\npip install x\n```\n{RIGHT}\n```\nOutput: 4 and so on\n```"
    assert run(answer, "double", DOUBLE).score == 1


def test_code_without_a_block_still_runs():
    assert run("def double(x):\n    return x * 2", "double", DOUBLE).score == 1


def test_prose_has_no_code():
    assert extract("You should double the number.") is None
    assert run("You should double the number.", "double", DOUBLE).score == 0


def test_crash_after_the_function_does_not_matter():
    answer = "```python\ndef double(x):\n    return x * 2\n\nprint(undefined)\n```"
    assert run(answer, "double", DOUBLE).score == 1


def test_crash_before_the_function_is_reported():
    grade = run("```python\nimport nothing_like_this\ndef double(x): ...\n```", "double", DOUBLE)
    assert grade.score == 0
    assert "ModuleNotFoundError" in grade.reason


def test_true_is_not_one():
    cases = [{"args": [], "returns": True}]
    assert run("```python\ndef f():\n    return 1\n```", "f", cases).score == 0


def test_tuples_count_as_lists():
    cases = [{"args": [], "returns": [["a", 1]]}]
    assert run("```python\ndef f():\n    return [('a', 1)]\n```", "f", cases).score == 1


def test_endless_loop_is_stopped():
    started = time.time()
    grade = run("```python\ndef f():\n    while True: pass\n```", "f", DOUBLE, timeout=1)
    assert grade.score == 0
    assert time.time() - started < 10


@pytest.mark.parametrize("body", ["exit()", "import os; os._exit(0)", "raise SystemExit"])
def test_quitting_is_not_passing(body):
    assert run(f"```python\n{body}\n```", "f", DOUBLE).score == 0


def test_code_cannot_see_the_environment(monkeypatch):
    monkeypatch.setenv("MY_SECRET", "hunter2")
    cases = [{"args": [], "returns": None}]
    answer = "```python\nimport os\ndef f():\n    return os.environ.get('MY_SECRET')\n```"
    assert run(answer, "f", cases).score == 1
