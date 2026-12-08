"""Who is on the other side of a transaction, as a key that stays the same across bookings.

The creditor ID of a direct debit is the most reliable key, then the counterparty IBAN, then the
name. Names are normalised: account statements insert spaces into words and shorten long names,
card payments carry a prefix, merchants add branch numbers and legal forms.
"""

import re
from dataclasses import dataclass

from cashflow.normalize import CARD_PREFIX

NOT_A_LETTER = re.compile(r"[^A-ZÄÖÜ]")
LEGAL_FORMS = (
    "GMBHCOKG",
    "COKG",
    "GMBH",
    "MBH",
    "SCA",
    "SARL",
    "SAS",
    "LTD",
    "INC",
    "EV",
    "EG",
    "BV",
    "NV",
    "AG",
    "KG",
    "SE",
    "UG",
    "OHG",
    "LLC",
)
MIN_PREFIX = 6
"""Shortest name key that may stand for a longer one, e.g. a name cut off in a statement."""


def name_key(name: str) -> str:
    """Upper case letters only, without the card prefix and trailing legal forms."""
    text = name.strip().upper()
    if text.startswith(CARD_PREFIX):
        text = text[len(CARD_PREFIX) :]
    key = NOT_A_LETTER.sub("", text.replace("ß", "SS"))
    stripped = True
    while stripped:
        stripped = False
        for form in LEGAL_FORMS:
            if key.endswith(form) and len(key) - len(form) >= MIN_PREFIX:
                key = key[: -len(form)]
                stripped = True
    return key


def same_name(a: str, b: str) -> bool:
    """Same name key, or one is the start of the other and long enough to mean something."""
    if a == b:
        return bool(a)
    shorter, longer = sorted((a, b), key=len)
    return len(shorter) >= MIN_PREFIX and longer.startswith(shorter)


@dataclass(frozen=True)
class Counterparty:
    creditor_id: str | None
    mandate_ref: str | None
    iban: str | None
    name: str
    """Name key, see name_key."""

    @classmethod
    def of(
        cls, creditor_id: str | None, mandate_ref: str | None, iban: str | None, name: str
    ) -> "Counterparty":
        return cls(
            creditor_id or None,
            mandate_ref or None,
            (iban or "").replace(" ", "") or None,
            name_key(name),
        )

    @property
    def key(self) -> str:
        """The strongest key available. Creditor and mandate together keep two contracts with
        the same creditor apart."""
        if self.creditor_id:
            return f"creditor:{self.creditor_id}/{self.mandate_ref or ''}"
        if self.iban:
            return f"iban:{self.iban}"
        return f"name:{self.name}"
