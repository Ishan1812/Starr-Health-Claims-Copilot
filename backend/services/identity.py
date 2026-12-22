"""Name and age comparison between documents, tolerant of OCR drift but not of a different person."""

import re
from datetime import date

from .hindi import has_devanagari, phonetic, transliterate

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "kumari", "master", "baby"}


def edit_distance(left: str, right: str) -> int:
    row = list(range(len(right) + 1))
    for i in range(1, len(left) + 1):
        previous, row[0] = row[0], i
        for j in range(1, len(right) + 1):
            current = row[j]
            row[j] = min(row[j] + 1, row[j - 1] + 1, previous + (left[i - 1] != right[j - 1]))
            previous = current
    return row[-1]


def fold(value: str) -> str:
    """Collapse glyphs that OCR confuses (I/l/1, 0/O, 5/S, rn/m, c/e) so they never count as a difference."""
    value = value.lower()
    for source, target in (("0", "o"), ("1", "l"), ("|", "l"), ("5", "s"), ("$", "s"), ("i", "l"), ("j", "l"), ("rn", "m"), ("c", "e")):
        value = value.replace(source, target)
    return re.sub(r"[^a-z]", "", value)


def tokens(name: str) -> list[str]:
    return [token for token in re.split(r"[^A-Za-z0-9|$]+", name) if token and token.lower() not in _TITLES]


def _same_token(left: str, right: str, slack: int) -> bool:
    if len(left) == 1 or len(right) == 1:
        return left[0].lower() == right[0].lower()
    a, b = fold(left), fold(right)
    allowed = (1 if min(len(a), len(b)) >= 4 else 0) + slack
    return edit_distance(a, b) <= allowed


def names_differ(left: str, right: str, slack: int = 0) -> bool:
    """True only when the two names cannot plausibly be the same person.

    `slack` allows extra character errors per word for low quality sources (phone photos, handwriting).
    """
    if has_devanagari(left) or has_devanagari(right):
        a, b = phonetic(transliterate(left)), phonetic(transliterate(right))
        return bool(a and b) and edit_distance(a, b) > max(1, len(max(a, b, key=len)) // 4) + slack
    a_tokens, b_tokens = tokens(left), tokens(right)
    if not a_tokens or not b_tokens:
        return False
    if edit_distance(fold("".join(a_tokens)), fold("".join(b_tokens))) <= 1:
        return False
    shorter, longer = sorted((a_tokens, b_tokens), key=len)
    remaining = list(longer)
    for token in shorter:
        match = next((item for item in remaining if _same_token(token, item, slack)), None)
        if match is None:
            return True
        remaining.remove(match)
    return False


def age_at(date_of_birth: str, at_date: str) -> int:
    try:
        born, at = date.fromisoformat(date_of_birth), date.fromisoformat(at_date)
    except ValueError:
        return 0
    return at.year - born.year - ((at.month, at.day) < (born.month, born.day))
