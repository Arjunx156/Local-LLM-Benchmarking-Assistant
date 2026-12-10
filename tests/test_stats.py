import pytest

from llmbench import stats


def test_wilson_matches_a_published_value():
    low, high = stats.wilson(15 / 148, 148)  # Newcombe 1998, table I
    assert (round(low, 4), round(high, 4)) == (0.0624, 0.1605)


def test_all_wrong_still_has_a_range():
    low, high = stats.interval([[0.0] * 8])
    assert low == 0
    assert 0.2 < high < 0.4


def test_range_contains_the_average_and_narrows_with_more_tasks():
    few, many = stats.interval([[0, 1] * 5]), stats.interval([[0, 1] * 50])
    assert few[0] < many[0] < 0.5 < many[1] < few[1]


def test_every_suite_counts_the_same():
    low, high = stats.interval([[1.0] * 10, [0.0] * 1000])
    assert low < 0.5 < high


def test_nothing_to_measure():
    assert stats.interval([[], []]) is None


def test_same_answers_are_not_a_difference():
    assert stats.paired_p([1, 0, 1], [1, 0, 1]) == 1


def test_paired_test_is_exact_when_small():
    assert stats.paired_p([1] * 6, [0] * 6) == pytest.approx(2 / 64)


def test_large_gaps_are_detected_and_small_ones_are_not():
    assert stats.paired_p([1] * 40, [0] * 40) < 0.001
    assert stats.paired_p([1, 0] * 20, [0, 1] * 20) > 0.5


def test_holm():
    assert stats.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert stats.holm([]) == []
