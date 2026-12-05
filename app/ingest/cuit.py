"""CUIT helpers: check digit, validation and the fictitious prefix used for demo producers.

Format: `PP-NNNNNNNN-D`, where D is the mod-11 check digit over the first ten digits with
weights 5,4,3,2,7,6,5,4,3,2 (11 -> 0; 10 has no valid digit and that number is skipped).

Fictitious prefix: no officially *reserved* "test" prefix could be found. Demo CUITs use
prefix 99, which is not among the prefixes assigned to people (20, 23, 24, 27) or legal
entities (30, 33, 34) described with RG Conjunta 5007/2021. That is a scenario assumption
("supuesto del escenario"): a 99-prefixed number has a valid format and check digit but is
not expected to belong to anyone. See docs/DECISIONS.md (ADR-007).
"""

import re

FICTITIOUS_PREFIX = "99"
_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_FORMAT = re.compile(r"^(\d{2})-(\d{8})-(\d)$")


def check_digit(first_ten: str) -> int | None:
    """Check digit for 10 digits, or None when the remainder makes the number unusable."""
    if len(first_ten) != 10 or not first_ten.isdigit():
        raise ValueError("expected exactly 10 digits")
    remainder = sum(int(d) * w for d, w in zip(first_ten, _WEIGHTS, strict=True)) % 11
    digit = 11 - remainder
    if digit == 11:
        return 0
    if digit == 10:
        return None
    return digit


def is_valid(cuit: str) -> bool:
    """True when `cuit` is `PP-NNNNNNNN-D` with a correct check digit."""
    match = _FORMAT.match(cuit)
    if match is None:
        return False
    prefix, body, digit = match.groups()
    return check_digit(prefix + body) == int(digit)


def fictitious_cuit(body: int) -> str | None:
    """Fictitious CUIT `99-<body:08d>-D`, or None when that body has no valid check digit."""
    if not 0 <= body <= 99_999_999:
        raise ValueError("body must have at most 8 digits")
    first_ten = f"{FICTITIOUS_PREFIX}{body:08d}"
    digit = check_digit(first_ten)
    if digit is None:
        return None
    return f"{FICTITIOUS_PREFIX}-{body:08d}-{digit}"


def is_fictitious(cuit: str) -> bool:
    return is_valid(cuit) and cuit.startswith(f"{FICTITIOUS_PREFIX}-")
