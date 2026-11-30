"""The statement parser against statements in the bank's table layout with made-up data."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from cashflow.sources.statement_writer import Booking, StatementDocument, render
from cashflow.statement_pdf import StatementKind, UnreadableStatementError, parse

IBAN = "DE94123456780000001234"


def booking(day: int, amount: str, name: str = "Stadtwerke Beispielstadt", **kw: object) -> Booking:
    fields: dict[str, object] = {
        "booking_date": date(2026, 3, day),
        "value_date": date(2026, 3, day),
        "amount": Decimal(amount),
        "posting_text": "Lastschrift",
        "name": name,
        "purpose": ("Abschlag Strom 03/2026",),
        **kw,
    }
    return Booking(**fields)  # type: ignore[arg-type]


def document(*bookings: Booking, opening: str = "1000.00", **kw: object) -> StatementDocument:
    total = sum((b.amount for b in bookings), Decimal(0))
    fields: dict[str, object] = {
        "account_label": "Girokonto",
        "account_number": "0000001234",
        "iban": IBAN,
        "bic": "EXMPDEFFXXX",
        "year": 2026,
        "month": 3,
        "number": 3,
        "issued": date(2026, 3, 31),
        "opening": Decimal(opening),
        "closing": Decimal(opening) + total,
        "bookings": bookings,
        **kw,
    }
    return StatementDocument(**fields)  # type: ignore[arg-type]


def test_monthly_statement_with_header_and_bookings() -> None:
    debit = booking(3, "-84.00", mandate="SW-100234", reference="SW-100234-202603")
    salary = booking(
        27,
        "3245.67",
        "Muster Software GmbH",
        posting_text="Gehalt/Rente",
        purpose=("LOHN / GEHALT 03/26", "Personalnummer 4711"),
    )

    statement = parse(render(document(debit, salary)))

    assert statement.iban == IBAN
    assert statement.kind is StatementKind.MONTH
    assert (statement.year, statement.month, statement.number) == (2026, 3, 3)
    assert (statement.period_start, statement.period_end) == (date(2026, 3, 1), date(2026, 3, 31))
    assert statement.issued == date(2026, 3, 31)
    assert statement.opening_balance == Decimal("1000.00")
    assert statement.closing_balance == Decimal("4161.67")
    assert statement.balanced
    first, second = statement.bookings
    assert first.booking_date == first.value_date == date(2026, 3, 3)
    assert first.amount == Decimal("-84.00")
    assert first.posting_text == "Lastschrift"
    assert first.counterparty_name == "Stadtwerke Beispielstadt"
    assert first.purpose_lines == ("Abschlag Strom 03/2026",)
    assert first.mandate_ref == "SW-100234"
    assert first.reference == "SW-100234-202603"
    assert second.posting_text == "Gehalt/Rente"
    assert second.purpose_lines == ("LOHN / GEHALT 03/26", "Personalnummer 4711")
    assert second.mandate_ref is None


def test_yearly_statement() -> None:
    interest = booking(31, "42.17", "Abschluss", posting_text="Abschluss", purpose=("Zinsen",))
    doc = document(interest, month=None, number=1, issued=date(2026, 12, 31))

    statement = parse(render(doc))

    assert statement.kind is StatementKind.YEAR
    assert statement.month is None
    assert (statement.period_start, statement.period_end) == (date(2026, 1, 1), date(2026, 12, 31))
    assert statement.number == 1
    assert statement.balanced


def test_booking_split_by_a_page_break() -> None:
    long_purpose = ("Zeile eins", "Zeile zwei", "Zeile drei", "Zeile vier")
    bookings = [booking(d, "-10.00", purpose=long_purpose, reference=f"R{d}") for d in range(2, 9)]
    # 6 lines per booking, 8 per page: every page break falls inside a booking.
    doc = document(*bookings, lines_per_page=8)

    statement = parse(render(doc))

    assert len(statement.bookings) == 7
    assert all(b.purpose_lines == long_purpose for b in statement.bookings)
    assert [b.reference for b in statement.bookings] == [f"R{d}" for d in range(2, 9)]
    assert statement.balanced


def test_footnote_marker_behind_the_amount_is_ignored() -> None:
    marked = booking(2, "-141.00", value_date=date(2026, 2, 27), footnote=True)

    statement = parse(render(document(marked, booking(5, "-1.00"))))

    assert [b.amount for b in statement.bookings] == [Decimal("-141.00"), Decimal("-1.00")]
    assert statement.bookings[0].value_date == date(2026, 2, 27)
    assert statement.balanced


def test_long_name_continues_in_the_purpose() -> None:
    # The bank breaks long names into the line of the value date.
    wrapped = booking(
        4,
        "-23.90",
        "Verkehrsverbund Beispielstadt Mitte",
        purpose=("lland GmbH Monatskarte 03/2026",),
    )

    statement = parse(render(document(wrapped)))

    only = statement.bookings[0]
    assert only.counterparty_name == "Verkehrsverbund Beispielstadt Mitte"
    assert only.purpose_lines == ("lland GmbH Monatskarte 03/2026",)
    assert only.amount == Decimal("-23.90")


def test_negative_balances() -> None:
    statement = parse(render(document(booking(6, "-250.00"), opening="-120.50")))

    assert statement.opening_balance == Decimal("-120.50")
    assert statement.closing_balance == Decimal("-370.50")
    assert statement.balanced


def test_large_amounts_with_thousands_separator() -> None:
    statement = parse(render(document(booking(6, "12345.67"), opening="-1000000.00")))

    assert statement.bookings[0].amount == Decimal("12345.67")
    assert statement.closing_balance == Decimal("-987654.33")


def test_card_payment_keeps_the_printed_name() -> None:
    card = booking(9, "-15.20", "VISA REWE MARKT GMBH", purpose=("NR XXXX 4321 BEISPIELSTADT",))

    assert parse(render(document(card))).bookings[0].counterparty_name == "VISA REWE MARKT GMBH"


def test_statement_that_does_not_balance() -> None:
    doc = document(booking(3, "-84.00"))

    assert not parse(render(replace(doc, closing=doc.closing + Decimal("0.01")))).balanced
    assert not parse(render(replace(doc, table_closing=Decimal("1.00")))).balanced


def test_booking_after_the_period() -> None:
    late = booking(3, "-5.00", booking_date=date(2026, 4, 1))

    statement = parse(render(document(late)))

    assert statement.balanced
    assert not statement.within_period


def test_empty_statement() -> None:
    statement = parse(render(document()))

    assert statement.bookings == ()
    assert statement.balanced


def test_unknown_layout_is_rejected() -> None:
    with pytest.raises(UnreadableStatementError) as error:
        parse(render(document(booking(3, "-1.00"), header_title="Rechnung")))

    assert error.value.reason == "unknown_layout"


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.4\n%%EOF\n"])
def test_unreadable_file_is_rejected(data: bytes) -> None:
    with pytest.raises(UnreadableStatementError) as error:
        parse(data)

    assert error.value.reason == "unreadable"
