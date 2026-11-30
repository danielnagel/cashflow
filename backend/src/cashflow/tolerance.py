"""Recognises the same transaction in an account statement and in a fetch.

Their texts differ: the statement shortens names and inserts spaces where the bank splits text
into blocks, and card payments may carry a prefix. Same account, same booking date, same amount
and one name being the start of the other is a match. Some bookings carry a different name in
each source, fees for example show the account holder in the statement and the bank in the
fetch: for those, the purpose decides the same way. Matches are paired one to one in order,
so two identical payments on one day need two counterparts.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from cashflow.normalize import CARD_PREFIX

WHITESPACE = re.compile(r"\s+")


def _compact(text: str) -> str:
    return WHITESPACE.sub("", text).casefold()


def compact_name(name: str) -> str:
    stripped = name.strip()
    if stripped.upper().startswith(CARD_PREFIX):
        stripped = stripped[len(CARD_PREFIX) :]
    return _compact(stripped)


def _one_starts_the_other(first: str, second: str) -> bool:
    return first.startswith(second) or second.startswith(first)


def same_counterparty(a: str, b: str) -> bool:
    return _one_starts_the_other(compact_name(a), compact_name(b))


def same_purpose(a: str, b: str) -> bool:
    first, second = _compact(a), _compact(b)
    return bool(first and second) and _one_starts_the_other(first, second)


@dataclass(frozen=True)
class Candidate:
    booking_date: date
    amount: Decimal
    name: str
    purpose: str


def _same_name(a: Candidate, b: Candidate) -> bool:
    return same_counterparty(a.name, b.name)


def _same_purpose(a: Candidate, b: Candidate) -> bool:
    return same_purpose(a.purpose, b.purpose)


def pair(incoming: Sequence[Candidate], existing: Sequence[Candidate]) -> dict[int, int]:
    """Maps the index of each matched incoming candidate to the index of its existing one.

    Names are paired first, so a purpose match never takes the counterpart of a name match."""
    claimed: set[int] = set()
    pairs: dict[int, int] = {}
    for same in (_same_name, _same_purpose):
        for i, new in enumerate(incoming):
            if i in pairs:
                continue
            for j, old in enumerate(existing):
                if (
                    j not in claimed
                    and old.booking_date == new.booking_date
                    and old.amount == new.amount
                    and same(old, new)
                ):
                    claimed.add(j)
                    pairs[i] = j
                    break
    return pairs
