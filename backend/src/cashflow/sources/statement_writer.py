"""Renders account statements as PDF in the table layout the statement parser reads.

A deliberately small PDF writer: standard fonts, absolutely positioned text, no compression.
Used by the fake bank and the tests to produce statements with made-up data.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

PAGE_WIDTH = 595.2
PAGE_HEIGHT = 841.8
LEFT = 70.8
TEXT_X = 141.6
RIGHT_BLOCK_X = 311.7
VALUE_X = 470.0
AMOUNT_RIGHT = 556.0
LINE_HEIGHT = 12.3
BODY_SIZE = 10.0
SMALL_SIZE = 6.0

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

# Advance widths of Helvetica (1/1000 em) for the characters of amounts; enough to right-align.
_AMOUNT_WIDTHS = {**dict.fromkeys("0123456789", 556), ",": 278, ".": 278, "-": 333}


@dataclass(frozen=True)
class Booking:
    booking_date: date
    value_date: date
    amount: Decimal
    posting_text: str
    name: str
    purpose: tuple[str, ...] = ()
    """The first line stands next to the value date, the others below it."""
    mandate: str | None = None
    reference: str | None = None
    footnote: bool = False
    """Adds the small footnote marker the bank prints behind some amounts."""


@dataclass(frozen=True)
class StatementDocument:
    account_label: str
    account_number: str
    iban: str
    bic: str
    year: int
    month: int | None
    """None for a yearly statement."""
    number: int
    issued: date
    opening: Decimal
    closing: Decimal
    bookings: tuple[Booking, ...]
    table_closing: Decimal | None = None
    """The closing balance below the table; the header's closing balance if not given."""
    lines_per_page: int = 30
    header_title: str = "Kontoauszug"


def german_amount(value: Decimal) -> str:
    sign = "-" if value < 0 else ""
    whole, cents = f"{abs(value):.2f}".split(".")
    groups: list[str] = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return f"{sign}{'.'.join(groups)},{cents}"


def german_date(value: date) -> str:
    return f"{value:%d.%m.%Y}"


def _iban_groups(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def _amount_width(text: str, size: float) -> float:
    return sum(_AMOUNT_WIDTHS[c] for c in text) * size / 1000


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


_Line = tuple[str, date | None, str, Booking | None]
"""A table line: kind, date column, text column, booking for the amount."""


class _Page:
    def __init__(self) -> None:
        self.ops: list[bytes] = []

    def runs(self, x: float, top: float, runs: list[tuple[str, bool]], size: float) -> None:
        """Text pieces in a row, each in regular or bold type; the PDF viewer advances them."""
        baseline = PAGE_HEIGHT - top - size * 0.8
        shown = b" ".join(
            b"/%s %.1f Tf (%s) Tj" % (b"F2" if bold else b"F1", size, _escape(text))
            for text, bold in runs
        )
        self.ops.append(b"BT %.2f %.2f Td %s ET" % (x, baseline, shown))

    def text(
        self, x: float, top: float, text: str, size: float = BODY_SIZE, bold: bool = False
    ) -> None:
        self.runs(x, top, [(text, bold)], size)

    def amount(self, top: float, value: Decimal, footnote: bool = False) -> None:
        text = german_amount(value)
        x = AMOUNT_RIGHT - _amount_width(text, BODY_SIZE)
        self.text(x, top, text)
        if footnote:
            self.text(AMOUNT_RIGHT + 0.3, top - 1.5, "1", size=SMALL_SIZE)


def _title(doc: StatementDocument) -> str:
    if doc.month is None:
        return f"{doc.header_title} {doc.year}"
    return f"{doc.header_title} {MONTH_NAMES[doc.month - 1]} {doc.year}"


def _rows(doc: StatementDocument) -> list[_Line]:
    rows: list[_Line] = []
    for booking in doc.bookings:
        rows.append(
            ("first", booking.booking_date, f"{booking.posting_text} {booking.name}", booking)
        )
        purpose = booking.purpose or ("",)
        rows.append(("text", booking.value_date, purpose[0], None))
        rows.extend(("text", None, line, None) for line in purpose[1:])
        if booking.mandate:
            rows.append(("text", None, f"Mandat: {booking.mandate}", None))
        if booking.reference:
            rows.append(("text", None, f"Referenz: {booking.reference}", None))
    return rows


def _page_header(
    page: _Page, doc: StatementDocument, number: int, total: int, first: bool
) -> float:
    top = 304.1 if first else 85.7
    page.text(LEFT, top, f"{doc.account_label} Nummer {doc.account_number}", bold=True)
    page.text(LEFT, top + LINE_HEIGHT, _title(doc), bold=True)
    if first:
        page.text(LEFT, 131.3, "Example Bank AG · 12345 Beispielstadt", size=SMALL_SIZE)
        page.text(LEFT, 179.3, "Frau")
        page.text(LEFT, 191.0, "Erika Mustermann")
        rows = [
            ("Datum", german_date(doc.issued)),
            ("Auszugsnummer", str(doc.number)),
            ("Eingeräumte Kontoüberziehung", "0,00 Euro"),
            ("Alter Saldo", f"{german_amount(doc.opening)} Euro"),
            ("Neuer Saldo", f"{german_amount(doc.closing)} Euro"),
            ("IBAN", _iban_groups(doc.iban)),
            ("BIC", doc.bic),
            ("Seite", f"{number} von {total}"),
        ]
        for i, (label, value) in enumerate(rows):
            page.text(RIGHT_BLOCK_X, 163.7 + i * LINE_HEIGHT, label, bold=True)
            page.text(VALUE_X, 163.7 + i * LINE_HEIGHT, value, bold=True)
        table_top = 340.7
    else:
        page.text(425.1, 134.0, "Datum", bold=True)
        page.text(VALUE_X + 30, 134.0, german_date(doc.issued), bold=True)
        page.text(425.1, 146.6, "Seite", bold=True)
        page.text(VALUE_X + 30, 146.6, f"{number} von {total}", bold=True)
        table_top = 170.0
    page.text(LEFT, table_top, "Buchung", bold=True)
    page.text(TEXT_X, table_top, "Buchung / Verwendungszweck", bold=True)
    page.text(493.8, table_top, "Betrag (EUR)", bold=True)
    page.text(LEFT, table_top + LINE_HEIGHT, "Valuta", bold=True)
    # Page marker in tiny print at the left edge, as printed by the bank's mail system.
    page.text(19.2, 715.8, f"{number:04d}ORIG", size=5.5)
    footer = "Example Bank AG · Musterstraße 1 · 12345 Beispielstadt"
    page.text(LEFT, 796.1, footer, size=SMALL_SIZE)
    return table_top + 2 * LINE_HEIGHT + 8


def _page_chunks(doc: StatementDocument) -> list[list[_Line]]:
    rows = _rows(doc)
    # The closing line and the customer information after it stay together on the last page.
    rows.append(("closing", None, "", None))
    return [rows[i : i + doc.lines_per_page] for i in range(0, len(rows), doc.lines_per_page)]


def render(doc: StatementDocument) -> bytes:
    chunks = _page_chunks(doc)
    pages = []
    for index, chunk in enumerate(chunks):
        page = _Page()
        top = _page_header(page, doc, index + 1, len(chunks), first=index == 0)
        for kind, day, text, booking in chunk:
            if kind == "closing":
                closing = doc.closing if doc.table_closing is None else doc.table_closing
                top += 6
                page.text(TEXT_X, top, "Neuer Saldo", bold=True)
                page.amount(top, closing)
                page.text(LEFT, top + 2 * LINE_HEIGHT, "Kunden-Information", bold=True)
                page.text(LEFT, top + 3 * LINE_HEIGHT, "Vorliegender Freistellungsauftrag")
                page.amount(top + 3 * LINE_HEIGHT, Decimal(0))
                continue
            if kind == "first" and booking is not None:
                top += 6
                page.text(LEFT, top, german_date(booking.booking_date))
                posting_text, _, name = text.partition(" ")
                runs = [(posting_text, True)] + ([(f" {name}", False)] if name else [])
                page.runs(TEXT_X, top, runs, BODY_SIZE)
                page.amount(top, booking.amount, booking.footnote)
            else:
                if day is not None:
                    page.text(LEFT, top, german_date(day))
                if text:
                    page.text(TEXT_X, top, text)
            top += LINE_HEIGHT
        pages.append(page)
    return _document(pages)


def _document(pages: list[_Page]) -> bytes:
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # page tree, filled in below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    kids = []
    for page in pages:
        content = b"\n".join(page.ops)
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.1f %.1f] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents %d 0 R >>"
            % (PAGE_WIDTH, PAGE_HEIGHT, len(objects))
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)
