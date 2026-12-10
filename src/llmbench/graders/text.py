"""Graders for short answers: a number, a choice, or a name."""

from __future__ import annotations

import re
import unicodedata

from llmbench.graders import Grade, graded

_NUMBER_WORDS = """
zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
sixteen seventeen eighteen nineteen twenty
"""
_WORDS = {word: value for value, word in enumerate(_NUMBER_WORDS.split())}
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?")
_ANSWER_WORDS = "answer|result|total|उत्तर|जवाब|ഉത്തരം|సమాధానం|జవాబు|விடை|பதில்"
_STATED = re.compile(rf"(?:{_ANSWER_WORDS})[^\d\n]{{0,25}}$|=\s*\D{{0,3}}$", re.IGNORECASE)


def _plain(text: str) -> str:
    """Fold case, width and subscripts, and turn digits of any script into 0-9."""
    text = unicodedata.normalize("NFKC", text).replace("‍", "").replace("‌", "")
    text = "".join(
        str(unicodedata.decimal(c)) if not c.isascii() and c.isdecimal() else c for c in text
    )
    return text.casefold().replace("−", "-").strip()


def read_number(answer: str) -> float | None:
    """Find the number an answer settles on.

    Models are asked for a bare number but often explain first, so this prefers a number that
    is stated as the answer ("= 65", "the answer is 65"), and otherwise takes the last one.
    """
    text = re.sub(r"[*_`$]|\\boxed|[{}]", " ", _plain(answer))
    found = list(_NUMBER.finditer(text))
    if not found:
        words = [w for w in re.findall(r"[a-z]+", text) if w in _WORDS]
        return float(_WORDS[words[-1]]) if words else None

    first_line = text.splitlines()[0].strip()
    if len(_NUMBER.findall(first_line)) == 1 and len(first_line) <= 25:
        return _to_float(_NUMBER.search(first_line).group())
    stated = [m for m in found if _STATED.search(text[max(0, m.start() - 40) : m.start()])]
    return _to_float((stated or found)[-1].group())


def _to_float(digits: str) -> float:
    return float(digits.replace(",", ""))


def number(answer: str, expected: float, tolerance: float = 1e-6) -> Grade:
    if not answer.strip():
        return graded(0, "the answer was empty")
    got = read_number(answer)
    if got is None:
        return graded(0, "no number in the answer")
    right = abs(got - expected) <= max(tolerance, abs(expected) * 1e-9)
    return graded(right, f"read {got:g}, expected {expected:g}")


def _tokens(text: str) -> list[str]:
    """Words, keeping the vowel signs that Indian scripts attach to letters."""
    words, current = [], ""
    for char in _plain(text):
        if char.isalnum() or unicodedata.category(char).startswith("M"):
            current += char
        elif current:
            words.append(current)
            current = ""
    return [*words, current] if current else words


def _starts_with(words: list[str], at: int, phrase: list[str]) -> bool:
    """Match a phrase at a position. The last word may carry a suffix in non-Latin scripts."""
    part = words[at : at + len(phrase)]
    if len(part) < len(phrase) or part[:-1] != phrase[:-1]:
        return False
    if part[-1] == phrase[-1]:
        return True
    return not phrase[-1].isascii() and part[-1].startswith(phrase[-1])


def _mentions(words: list[str], phrases: list[str]) -> int | None:
    """Position of the first phrase that appears as whole words, or None."""
    wanted = [p for p in (_tokens(x) for x in phrases) if p]
    for at in range(len(words)):
        if any(_starts_with(words, at, p) for p in wanted):
            return at
    return None


def choice(answer: str, options: dict[str, list[str]], expected: str) -> Grade:
    """The answer must settle on one option. Naming several without leading with one is wrong."""
    words = _tokens(answer)
    if not words:
        return graded(0, "the answer was empty")
    named = {
        key: at for key, forms in options.items() if (at := _mentions(words, forms)) is not None
    }
    if not named:
        return graded(0, "named none of the options")
    leading = [key for key, at in named.items() if at == 0]
    picked = list(named) if len(named) == 1 else leading
    if len(picked) != 1:
        return graded(0, f"named several options: {', '.join(sorted(named))}")
    return graded(picked[0] == expected, f"picked '{picked[0]}', expected '{expected}'")


def accept(answer: str, accepted: list[str]) -> Grade:
    """Right if an accepted form appears as whole words, so '6' is not found inside '16'."""
    words = _tokens(answer)
    if not words:
        return graded(0, "the answer was empty")
    if _mentions(words, accepted) is not None:
        return graded(1, f"contains '{accepted[0]}'")
    return graded(0, f"does not contain '{accepted[0]}'")
