"""Recognition of fixed and variable transactions, against hand-made histories."""

from collections.abc import Hashable
from datetime import date
from decimal import Decimal

from cashflow.counterparty import Counterparty
from cashflow.fixvar import (
    Booking,
    Confidence,
    Fixvar,
    Suggestion,
    group_keys,
    recurrence,
    suggest,
)

RENT = Counterparty.of(None, None, "DE89370400440532013000", "Hausverwaltung Beispiel")
POWER = Counterparty.of("DE98ZZZ09999999999", "SW-1", None, "Stadtwerke Beispielstadt")
SHOP = Counterparty.of(None, None, None, "VISA REWE MARKT GMBH")


def booking(
    day: str, amount: str, who: Counterparty = RENT, posting_text: str = "", id_: Hashable = None
) -> Booking:
    return Booking(
        id_ or f"{day}{who.key}{amount}",
        date.fromisoformat(day),
        Decimal(amount),
        who,
        posting_text,
    )


def suggestions(bookings: list[Booking]) -> list[Suggestion | None]:
    result = suggest(bookings)
    return [result[b.id] for b in bookings]


FIXED_HIGH = Suggestion(Fixvar.FIXED, Confidence.HIGH)
FIXED_MEDIUM = Suggestion(Fixvar.FIXED, Confidence.MEDIUM)
VARIABLE = Suggestion(Fixvar.VARIABLE)


def test_same_day_and_amount_in_consecutive_months_is_fixed_with_high_confidence() -> None:
    assert suggestions([booking("2026-09-01", "-950"), booking("2026-10-01", "-950")]) == [
        FIXED_HIGH,
        FIXED_HIGH,
    ]


def test_day_within_three_days_alone_gives_medium_confidence() -> None:
    history = [
        booking("2026-09-10", "-84.00", POWER),
        booking("2026-10-13", "-120.00", POWER),
    ]
    assert suggestions(history) == [FIXED_MEDIUM, FIXED_MEDIUM]


def test_amount_within_ten_percent_alone_gives_medium_confidence() -> None:
    history = [booking("2026-09-02", "-100.00", POWER), booking("2026-10-20", "-109.99", POWER)]
    assert suggestions(history) == [FIXED_MEDIUM, FIXED_MEDIUM]


def test_neither_day_nor_amount_fits_is_variable() -> None:
    history = [booking("2026-09-02", "-100.00", POWER), booking("2026-10-20", "-111.00", POWER)]
    assert suggestions(history) == [VARIABLE, VARIABLE]


def test_a_gap_of_two_months_is_no_pattern() -> None:
    history = [booking("2026-08-01", "-950"), booking("2026-10-01", "-950")]
    assert suggestions(history) == [VARIABLE, VARIABLE]


def test_frequent_bookings_are_variable_even_if_some_fit() -> None:
    history = [
        booking("2026-09-03", "-20.00", SHOP),
        booking("2026-09-12", "-35.10", SHOP),
        booking("2026-10-03", "-20.00", SHOP),
        booking("2026-10-25", "-48.00", SHOP),
    ]
    assert suggestions(history) == [VARIABLE] * 4


def test_a_single_booking_stays_uncategorised() -> None:
    assert suggestions([booking("2026-10-05", "-30", SHOP)]) == [None]


def test_standing_order_executed_before_a_weekend_still_fits() -> None:
    history = [
        booking("2026-12-01", "-950"),
        booking("2026-12-30", "-950"),  # due Friday 1 January
        booking("2027-02-01", "-950"),
    ]
    assert suggestions(history) == [FIXED_HIGH] * 3


def test_quarterly_and_yearly_patterns() -> None:
    broadcast = Counterparty.of("DE77ZZZ1", "RB-1", None, "Rundfunk Beitragsservice")
    insurance = Counterparty.of("DE44ZZZ1", "MV-1", None, "Muster Versicherung AG")
    history = [
        booking("2026-01-15", "-55.08", broadcast),
        booking("2026-04-15", "-55.08", broadcast),
        booking("2025-03-15", "-389.40", insurance),
        booking("2026-03-16", "-402.10", insurance),
    ]
    assert suggestions(history) == [FIXED_HIGH, FIXED_HIGH, FIXED_HIGH, FIXED_HIGH]
    assert recurrence(history[0], history[1]) == (3, Confidence.HIGH)
    assert recurrence(history[2], history[3]) == (12, Confidence.HIGH)


def test_salary_is_fixed_by_posting_text_even_six_days_apart() -> None:
    employer = Counterparty.of(None, None, None, "Muster Software GmbH")
    history = [
        booking("2026-09-24", "3245.67", employer, "Gehalt/Rente"),
        booking("2026-10-30", "3900.00", employer, "Gehalt/Rente"),
    ]
    assert suggestions(history) == [FIXED_HIGH, FIXED_HIGH]


def test_salary_raise_without_posting_text_is_fixed_by_day() -> None:
    employer = Counterparty.of(None, None, None, "Muster Software GmbH")
    history = [
        booking("2026-09-28", "3245.67", employer),
        booking("2026-10-28", "3900.00", employer),
    ]
    assert suggestions(history) == [FIXED_MEDIUM, FIXED_MEDIUM]


def test_income_and_expense_of_one_counterparty_are_recognised_apart() -> None:
    history = [
        booking("2026-09-01", "-950"),
        booking("2026-10-01", "-950"),
        booking("2026-10-07", "120"),  # refund of the deposit
    ]
    assert suggestions(history) == [FIXED_HIGH, FIXED_HIGH, None]


def test_imported_bookings_without_creditor_join_the_fetched_counterparty() -> None:
    imported = Counterparty.of(None, None, None, "Stadtwerke Beispielstad")
    history = [booking("2026-08-10", "-84.00", imported), booking("2026-09-10", "-84.00", POWER)]

    assert group_keys([imported, POWER]) == {imported: POWER.key, POWER: POWER.key}
    assert suggestions(history) == [FIXED_HIGH, FIXED_HIGH]


def test_a_name_shared_by_two_contracts_stays_on_its_own() -> None:
    second = Counterparty.of("DE98ZZZ09999999999", "SW-2", None, "Stadtwerke Beispielstadt")
    imported = Counterparty.of(None, None, None, "Stadtwerke Beispielstadt")

    assert group_keys([imported, POWER, second])[imported] == "name:STADTWERKEBEISPIELSTADT"


def test_two_contracts_of_one_creditor_are_recognised_apart() -> None:
    second = Counterparty.of("DE98ZZZ09999999999", "SW-2", None, "Stadtwerke Beispielstadt")
    history = [
        booking("2026-09-10", "-84.00", POWER),
        booking("2026-09-12", "-30.00", second),
        booking("2026-10-10", "-84.00", POWER),
        booking("2026-10-12", "-30.00", second),
    ]
    assert suggestions(history) == [FIXED_HIGH] * 4
