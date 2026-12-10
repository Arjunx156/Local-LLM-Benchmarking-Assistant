import pytest

from llmbench.graders import graded, ungraded
from llmbench.graders.text import accept, choice, number, read_number

YES_NO = {"yes": ["yes", "अच्छी"], "no": ["no"]}


@pytest.mark.parametrize(
    "answer, value",
    [
        ("65", 65),
        ("**1.5**", 1.5),
        ("1.5 hours", 1.5),
        ("299,792,458", 299792458),
        ("2,99,792 रुपये", 299792),  # Indian digit grouping
        ("6.022e23", 6.022e23),
        ("-4", -4),
        ("\u22124", -4),  # a real minus sign
        ("₹65", 65),
        ("६५", 65),  # Hindi digits
        ("൬൫", 65),  # Malayalam digits
        ("౬౫ రూపాయలు", 65),  # Telugu digits
        ("௬௫", 65),  # Tamil digits
        ("eight", 8),
        (r"\boxed{42}", 42),
        ("3 x 45 = 135, and 200 - 135 = 65", 65),
        ("The answer is 65. He started with 200 rupees.", 65),
        ("135 - 200 = -65, so he gets 65 back.\nவிடை: 65", 65),  # Tamil for "answer"
        ("8 hens are left, because 23 - 15 = 8", 8),
    ],
)
def test_reads_numbers(answer, value):
    assert read_number(answer) == pytest.approx(value)


def test_no_number_is_wrong_not_ungraded():
    assert number("I am not sure.", 5) == graded(0, "no number in the answer")


def test_six_is_not_found_inside_sixteen():
    assert number("16", 6).score == 0
    assert accept("16", ["6"]).score == 0


def test_empty_answers_score_zero():
    for grade in (number("", 1), choice(" ", YES_NO, "yes"), accept("", ["x"])):
        assert grade.score == 0


@pytest.mark.parametrize(
    "answer, score",
    [
        ("No", 1),
        ("no.", 1),
        ("No, it is not. Yes would be wrong.", 1),  # leads with its choice
        ("Yes", 0),
        ("I know this one", 0),  # 'no' inside 'know' does not count
        ("It could be yes or no", 0),
    ],
)
def test_choice(answer, score):
    assert choice(answer, YES_NO, "no").score == score


def test_choice_allows_a_suffix_only_outside_latin_script():
    options = {"bad": ["മോശ"], "good": ["good"]}
    assert choice("മോശമാണ്", options, "bad").score == 1
    assert choice("goodness", options, "good").score == 0


def test_vowel_signs_stay_attached_to_their_letters():
    assert choice("हाँ", {"yes": ["हाँ"], "no": ["नहीं"]}, "yes").score == 1
    assert choice("ह", {"yes": ["हाँ"], "no": ["नहीं"]}, "yes").score == 0


def test_accept_takes_any_listed_form():
    assert accept("It was written by Jane Austen.", ["Jane Austen", "Austen"]).score == 1
    assert accept("H₂O", ["H2O"]).score == 1
    assert accept("Charlotte Brontë", ["Jane Austen"]).score == 0


def test_a_grade_cannot_be_both_ungraded_and_scored():
    assert ungraded("why").score is None
    with pytest.raises(ValueError):
        graded(1.2, "out of range")
