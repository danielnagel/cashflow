"""Reads account statements (PDF with a text layer) of the supported table layout.

Each booking in the table looks like this, the columns found by the position of the table head:

    Buchung     Buchungstext Name                               Betrag
    Valuta      purpose (first line)
                purpose (more lines), Mandat: …, Referenz: …

Anything that does not look exactly like a known layout is rejected rather than guessed.
"""

import calendar
import io
import logging
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

import pdfplumber
from pdfplumber.page import Page

logger = logging.getLogger(__name__)

LAYOUT = "table-v1"
"""Stored with every statement, so that a later layout can be told apart."""

MONTH_NAMES = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)

DATE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
AMOUNT = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d{2}$")
HEADER_AMOUNT = r"(-?\d{1,3}(?:\.\d{3})*,\d{2}) Euro"
TITLE = re.compile(r"Kontoauszug (?:(" + "|".join(MONTH_NAMES) + r") )?(\d{4})\b")

# Smaller than the distance of two lines (~12 pt), larger than rounding within one line.
LINE_TOLERANCE = 2
# At 3 pt real spaces disappear, at 1 pt words fall apart.
X_TOLERANCE = 1.5
# Body text is 8-10 pt. Smaller are the footnote marker directly behind some amounts, the page
# marker at the left edge and the footer; left in, the marker would merge with the amount.
MIN_FONT_SIZE = 7
# Amounts end at the right edge of the amount column; a little slack for rounding.
AMOUNT_SLACK = 20
COLUMN_SLACK = 5


class StatementKind(StrEnum):
    MONTH = "month"
    YEAR = "year"


class UnreadableStatementError(Exception):
    """The file is no PDF, has no text layer or is in a layout that is not supported."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ParsedBooking:
    booking_date: date
    value_date: date | None
    amount: Decimal
    posting_text: str
    counterparty_name: str
    """As printed, including a card payment prefix."""
    purpose_lines: tuple[str, ...]
    mandate_ref: str | None
    reference: str | None
    lines: tuple[str, ...]
    """The text lines of the booking as read, kept as raw data."""


@dataclass(frozen=True)
class ParsedStatement:
    layout: str
    iban: str
    kind: StatementKind
    year: int
    month: int | None
    number: int
    issued: date
    opening_balance: Decimal
    closing_balance: Decimal
    table_closing_balance: Decimal
    bookings: tuple[ParsedBooking, ...]

    @property
    def period_start(self) -> date:
        return date(self.year, self.month or 1, 1)

    @property
    def period_end(self) -> date:
        month = self.month or 12
        return date(self.year, month, calendar.monthrange(self.year, month)[1])

    @property
    def total(self) -> Decimal:
        return sum((b.amount for b in self.bookings), Decimal(0))

    @property
    def balanced(self) -> bool:
        """Opening balance plus all bookings gives the closing balance, in the header and
        below the table."""
        return (
            self.opening_balance + self.total == self.closing_balance
            and self.table_closing_balance == self.closing_balance
        )

    @property
    def within_period(self) -> bool:
        return all(b.booking_date <= self.period_end for b in self.bookings)


def parse_amount(text: str) -> Decimal:
    return Decimal(text.replace(".", "").replace(",", "."))


def parse_date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()  # noqa: DTZ007 - a calendar date


Word = dict[str, Any]


def _lines(page: Page) -> list[list[Word]]:
    """The words of a page grouped into lines, each sorted from left to right."""
    filtered = page.filter(
        lambda obj: obj.get("object_type") != "char" or obj.get("size", 0) >= MIN_FONT_SIZE
    )
    words = sorted(
        filtered.extract_words(x_tolerance=X_TOLERANCE), key=lambda w: (w["top"], w["x0"])
    )
    lines: list[list[Word]] = []
    for word in words:
        if lines and abs(lines[-1][0]["top"] - word["top"]) <= LINE_TOLERANCE:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _find(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise UnreadableStatementError("unknown_layout")
    return match.group(1)


@dataclass(frozen=True)
class _Header:
    iban: str
    kind: StatementKind
    year: int
    month: int | None
    number: int
    issued: date
    opening: Decimal
    closing: Decimal


def _header(text: str) -> _Header:
    title = TITLE.search(text)
    if title is None:
        raise UnreadableStatementError("unknown_layout")
    month_name, year = title.groups()
    iban = _find(r"IBAN ([A-Z]{2}\d{2}(?: ?[0-9A-Z]{4}){3,7}(?: ?[0-9A-Z]{1,3})?)\b", text)
    return _Header(
        iban=iban.replace(" ", ""),
        kind=StatementKind.MONTH if month_name else StatementKind.YEAR,
        year=int(year),
        month=MONTH_NAMES.index(month_name) + 1 if month_name else None,
        number=int(_find(r"Auszugsnummer (\d+)", text)),
        issued=parse_date(_find(r"Datum (\d{2}\.\d{2}\.\d{4})", text)),
        opening=parse_amount(_find(r"Alter Saldo " + HEADER_AMOUNT, text)),
        closing=parse_amount(_find(r"Neuer Saldo " + HEADER_AMOUNT, text)),
    )


@dataclass(frozen=True)
class _Columns:
    date_x: float
    text_x: float
    amount_x1: float


def _table_columns(line: list[Word]) -> _Columns | None:
    """Recognises the table head "Buchung | Buchung / Verwendungszweck | Betrag (EUR)"."""
    texts = [w["text"] for w in line]
    if texts != ["Buchung", "Buchung", "/", "Verwendungszweck", "Betrag", "(EUR)"]:
        return None
    return _Columns(date_x=line[0]["x0"], text_x=line[1]["x0"], amount_x1=line[-1]["x1"])


@dataclass(frozen=True)
class _Row:
    day: date | None
    text: str
    amount: Decimal | None


def _rows(pages: Sequence[Page]) -> tuple[list[_Row], Decimal]:
    """The table rows of all pages and the closing balance below the table."""
    rows: list[_Row] = []
    for page in pages:
        columns = None
        for line in _lines(page):
            if columns is None:
                columns = _table_columns(line)
                continue
            line = [w for w in line if w["x0"] >= columns.date_x - COLUMN_SLACK]
            texts = [w["text"] for w in line]
            if not texts or texts == ["Valuta"]:
                continue
            if texts[:2] == ["Neuer", "Saldo"]:
                if len(texts) != 3 or not AMOUNT.match(texts[2]):
                    raise UnreadableStatementError("unknown_layout")
                return rows, parse_amount(texts[2])
            day = None
            if line[0]["x0"] < columns.text_x - COLUMN_SLACK:
                if not DATE.match(texts[0]):
                    # Something other than a date in the date column: the page footer.
                    break
                day = parse_date(texts[0])
                line = line[1:]
            amount = None
            if (
                line
                and AMOUNT.match(line[-1]["text"])
                and line[-1]["x1"] > columns.amount_x1 - AMOUNT_SLACK
            ):
                amount = parse_amount(line[-1]["text"])
                line = line[:-1]
            rows.append(_Row(day, " ".join(w["text"] for w in line), amount))
    raise UnreadableStatementError("unknown_layout")


def _bookings(rows: list[_Row]) -> Iterator[ParsedBooking]:
    """Joins the table rows into bookings (see the module docstring)."""
    current: dict[str, Any] | None = None
    for row in rows:
        if row.day is not None and row.amount is not None:
            if current is not None:
                yield _booking(current)
            posting_text, _, name = row.text.partition(" ")
            current = {
                "booking_date": row.day,
                "value_date": None,
                "amount": row.amount,
                "posting_text": posting_text,
                "name": name,
                "purpose": [],
                "mandate": None,
                "reference": None,
                "lines": [row.text],
            }
            continue
        if current is None or row.amount is not None:
            raise UnreadableStatementError("unknown_layout")
        current["lines"].append(row.text)
        if row.day is not None:
            if current["value_date"] is not None:
                raise UnreadableStatementError("unknown_layout")
            current["value_date"] = row.day
            current["purpose"].append(row.text)
        elif row.text.startswith("Mandat: "):
            current["mandate"] = row.text.removeprefix("Mandat: ")
        elif row.text.startswith("Referenz: "):
            current["reference"] = row.text.removeprefix("Referenz: ")
        else:
            current["purpose"].append(row.text)
    if current is not None:
        yield _booking(current)


def _booking(fields: dict[str, Any]) -> ParsedBooking:
    return ParsedBooking(
        booking_date=fields["booking_date"],
        value_date=fields["value_date"],
        amount=fields["amount"],
        posting_text=fields["posting_text"],
        counterparty_name=fields["name"],
        purpose_lines=tuple(line for line in fields["purpose"] if line),
        mandate_ref=fields["mandate"],
        reference=fields["reference"],
        lines=tuple(fields["lines"]),
    )


def parse(data: bytes) -> ParsedStatement:
    """Reads one statement. Raises UnreadableStatementError if it is not a readable statement
    of a known layout; whether it balances is up to the caller."""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if not pdf.pages:
                raise UnreadableStatementError("unreadable")
            header = _header(pdf.pages[0].extract_text(x_tolerance=X_TOLERANCE) or "")
            rows, table_closing = _rows(pdf.pages)
    except UnreadableStatementError:
        raise
    except Exception as error:
        # pdfminer raises a wide range of errors for broken files; none of them is ours.
        logger.info("Unreadable PDF: %s", type(error).__name__)
        raise UnreadableStatementError("unreadable") from error

    return ParsedStatement(
        layout=LAYOUT,
        iban=header.iban,
        kind=header.kind,
        year=header.year,
        month=header.month,
        number=header.number,
        issued=header.issued,
        opening_balance=header.opening,
        closing_balance=header.closing,
        table_closing_balance=table_closing,
        bookings=tuple(_bookings(rows)),
    )
