"""Version 1 of this project marked Llama 3's code 12 out of 30. The answers deserved 27.

These are those 30 answers, saved in June 2026 and unchanged. Keeping them here means the
grader can never quietly go back to its old mistakes.
"""

import json
from pathlib import Path

import pytest

from llmbench.graders.code import run

ANSWERS = json.loads(
    (Path(__file__).parent / "data" / "v1_coding_answers.json").read_text(encoding="utf-8")
)
CASES = {
    "c001": ("fizzbuzz", [([15], "FizzBuzz"), ([9], "Fizz"), ([10], "Buzz"), ([7], "7")]),
    "c002": ("count_vowels", [(["Hello World"], 3), (["AEIOU"], 5), ([""], 0), (["rhythm"], 0)]),
    "c003": ("is_palindrome", [(["A man a plan a canal Panama"], True), (["hello"], False)]),
    "c004": ("fibonacci", [([0], 0), ([1], 1), ([10], 55), ([20], 6765)]),
    "c005": ("binary_search", [([[1, 3, 5, 7], 7], 3), ([[1, 3, 5], 4], -1), ([[], 4], -1)]),
    "c006": ("find_duplicates", [([[1, 2, 3, 2, 4, 3, 5]], [2, 3]), ([[5, 1, 5, 1, 5]], [1, 5])]),
    "c007": ("flatten", [([[[1, 2], [3, [4, 5]], [6]]], [1, 2, 3, 4, 5, 6]), ([[]], [])]),
    "c008": ("sort_by_value", [([{"a": 3, "b": 1, "c": 4}], [["c", 4], ["a", 3], ["b", 1]])]),
    "c009": ("balanced_parens", [(["{[()]}"], True), (["([)]"], False), (["(("], False)]),
    "c010": ("lcs_length", [(["ABCBDAB", "BDCAB"], 4), (["", "ABC"], 0), (["ABC", "DEF"], 0)]),
}
# Two of the three failures got full marks in version 1: code that claims to print a flat list
# but does not, and a list of duplicates that is only sorted by luck.
WRONG = {("28a87230", "c006"), ("8da4b71f", "c006"), ("e55665a6", "c007")}


@pytest.mark.parametrize("saved", ANSWERS, ids=lambda a: f"{a['run']}-{a['question']}")
def test_saved_answer_gets_the_right_mark(saved):
    function, cases = CASES[saved["question"]]
    result = run(saved["text"], function, [{"args": a, "returns": r} for a, r in cases])
    right = (saved["run"], saved["question"]) not in WRONG
    assert result.score == right, result.reason


def test_the_headline_numbers():
    assert len(ANSWERS) == 30
    assert sum(a["old_score"] for a in ANSWERS) == 12
    assert len(ANSWERS) - len(WRONG) == 27
