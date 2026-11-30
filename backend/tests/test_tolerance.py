from datetime import date
from decimal import Decimal

import pytest

from cashflow.tolerance import Candidate, compact_name, pair, same_counterparty, same_purpose

DAY = date(2026, 3, 4)


def candidate(
    name: str, amount: str = "-3.50", day: date = DAY, purpose: str = "NR XXXX 4321"
) -> Candidate:
    return Candidate(day, Decimal(amount), name, purpose)


def test_compact_name_drops_spaces_case_and_card_prefix() -> None:
    assert compact_name("  VISA Baeckerei Korn  ") == "baeckereikorn"
    assert compact_name("Stadtwerke Bielefel d") == "stadtwerkebielefeld"


@pytest.mark.parametrize(
    ("printed", "fetched"),
    [
        ("BAECKEREI KORN", "VISA BAECKEREI KORN" + " " * 41),
        ("Verkehrsverbund Beispiel", "Verkehrsverbund Beispielstadt Mitte"),
        ("Stadtwerke Beispielstad t GmbH", "Stadtwerke Beispielstadt"),
        ("", "Anything"),
    ],
)
def test_one_name_starting_with_the_other_is_the_same_counterparty(
    printed: str, fetched: str
) -> None:
    assert same_counterparty(printed, fetched)
    assert same_counterparty(fetched, printed)


def test_different_names_are_different_counterparties() -> None:
    assert not same_counterparty("REWE MARKT", "EDEKA CENTER")


def test_pairs_one_to_one_in_order() -> None:
    printed = [candidate("BAECKEREI KORN"), candidate("BAECKEREI KORN")]
    fetched = [candidate("VISA BAECKEREI KORN")]

    assert pair(printed, fetched) == {0: 0}


def test_both_twins_find_their_counterpart() -> None:
    twins = [candidate("BAECKEREI KORN"), candidate("BAECKEREI KORN")]

    assert pair(twins, list(twins)) == {0: 0, 1: 1}


def test_date_and_amount_must_be_exact() -> None:
    printed = [candidate("REWE"), candidate("REWE", amount="-3.51")]
    fetched = [candidate("REWE", day=date(2026, 3, 5)), candidate("REWE", amount="-3.50")]

    assert pair(printed, fetched) == {0: 1}


def test_same_purpose_ignores_spaces_and_needs_text() -> None:
    assert same_purpose(
        "DEBITKARTE 4321 MONATLICHES ENTGELT", "DEBITKARTE 4321 MONATLICHES ENTGELT DEBITKARTE"
    )
    assert same_purpose("MONATLICHES ENT GELT", "monatliches entgelt")
    assert not same_purpose("", "MONATLICHES ENTGELT")
    assert not same_purpose("Abschlag Strom", "Abschlag Gas")


def test_fee_with_the_holder_as_name_pairs_by_purpose() -> None:
    printed = [candidate("Mustermann", "-1.49", purpose="DEBITKARTE 4321 MONATLICHES ENTGELT")]
    fetched = [
        candidate("Beispielbank", "-1.49", purpose="DEBITKARTE 4321 MONATLICHES ENTGELT DEBITKARTE")
    ]

    assert pair(printed, fetched) == {0: 0}


def test_different_name_and_purpose_is_no_match() -> None:
    assert pair([candidate("REWE", purpose="Einkauf")], [candidate("EDEKA", purpose="Pfand")]) == {}


def test_name_matches_are_paired_before_purpose_matches() -> None:
    printed = [candidate("Mustermann", purpose="Sparen"), candidate("REWE", purpose="Sparen")]
    fetched = [candidate("REWE", purpose="Sparen")]

    assert pair(printed, fetched) == {1: 0}
