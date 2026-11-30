"""Import of account statements against the fake bank: the account is fetched on 2026-11-17 for
90 days (from 2026-08-20), older months come from statements."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from cashflow.sources.fake import CHECKING, SAVINGS, statement_pdf
from cashflow.sources.statement_writer import StatementDocument, render
from cashflow.statement_pdf import parse
from tests.conftest import (
    FAKE_PIN,
    FrozenClock,
    account_id,
    accounts,
    count,
    login,
    wait_for_fetch,
)

SEED = 1


def pdf(period: str, iban: str = CHECKING.iban, **options: Any) -> tuple[str, bytes]:
    year, _, month = period.partition("-")
    data = statement_pdf(SEED, iban, int(year), int(month) if month else None, **options)
    return f"statement-{period}.pdf", data


def send(client: TestClient, path: str, *files: tuple[str, bytes]) -> list[dict[str, Any]]:
    response = client.post(
        path, files=[("files", (name, data, "application/pdf")) for name, data in files]
    )
    assert response.status_code == 200, response.text
    result: list[dict[str, Any]] = response.json()
    return result


def preview(client: TestClient, *files: tuple[str, bytes]) -> list[dict[str, Any]]:
    return send(client, "/api/statements/preview", *files)


def import_(client: TestClient, *files: tuple[str, bytes]) -> list[dict[str, Any]]:
    return send(client, "/api/statements", *files)


def checking(client: TestClient) -> dict[str, Any]:
    return next(a for a in accounts(client)["accounts"] if a["iban"] == CHECKING.iban)


def gaps(client: TestClient, iban: str = CHECKING.iban) -> list[tuple[str, str]]:
    account = next(a for a in accounts(client)["accounts"] if a["iban"] == iban)
    return [(g["start"], g["end"]) for g in account["gaps"]]


def booked_in(
    engine: Engine, start: str, end: str, source: str | None = None, iban: str = CHECKING.iban
) -> int:
    sql = (
        "SELECT count(*) FROM transaction t JOIN account a ON a.id = t.account_id"
        " WHERE a.iban = :iban AND t.booking_date BETWEEN :start AND :end"
    )
    if source:
        sql += " AND t.source = :source"
    return count(engine, sql, start=start, end=end, source=source, iban=iban)


def bookings(period: str) -> int:
    return len(parse(pdf(period)[1]).bookings)


def test_preview_shows_each_statement_without_storing_it(
    fetched: TestClient, clean: Engine
) -> None:
    (result,) = preview(fetched, pdf("2026-05"))

    assert result["status"] == "new"
    assert result["reason"] is None
    assert result["file_name"] == "statement-2026-05.pdf"
    assert result["account_name"] == "Girokonto"
    assert result["iban"] == CHECKING.iban
    assert result["kind"] == "month"
    assert result["number"] == 5
    assert (result["period_start"], result["period_end"]) == ("2026-05-01", "2026-05-31")
    assert result["balanced"] is True
    assert result["transaction_count"] == result["new_count"] == bookings("2026-05")
    assert result["known_count"] == 0
    assert result["matches"] == []
    assert booked_in(clean, "2026-05-01", "2026-05-31") == 0


def test_import_stores_the_transactions_and_reports_the_gap_to_the_fetch(
    fetched: TestClient, clean: Engine
) -> None:
    (result,) = import_(fetched, pdf("2026-05"))

    assert result["status"] == "imported"
    assert booked_in(clean, "2026-05-01", "2026-05-31", "pdf") == bookings("2026-05")
    assert checking(fetched)["covered_from"] == "2026-05-01"
    assert gaps(fetched) == [("2026-06-01", "2026-08-19")]
    (stored,) = fetched.get(
        "/api/statements", params={"account_id": account_id(fetched, CHECKING.iban)}
    ).json()
    assert stored["number"] == 5
    assert stored["transaction_count"] == bookings("2026-05")
    assert stored["chain_broken"] is False


def test_same_statement_again_adds_nothing(fetched: TestClient, clean: Engine) -> None:
    name, data = pdf("2026-05")
    import_(fetched, (name, data))

    again, same_period = import_(fetched, (name, data), ("copy.pdf", data + b"\n"))

    assert again["status"] == same_period["status"] == "already_imported"
    assert booked_in(clean, "2026-05-01", "2026-05-31") == bookings("2026-05")
    assert preview(fetched, (name, data))[0]["status"] == "already_imported"


def test_statement_overlapping_the_fetch_links_instead_of_duplicating(
    fetched: TestClient, clean: Engine
) -> None:
    fetched_since_20th = booked_in(clean, "2026-08-20", "2026-08-31")
    assert fetched_since_20th > 0

    (shown,) = preview(fetched, pdf("2026-08"))
    (result,) = import_(fetched, pdf("2026-08"))

    assert len(shown["matches"]) == fetched_since_20th
    assert result["new_count"] == bookings("2026-08") - fetched_since_20th
    twins = [m for m in shown["matches"] if m["statement_name"] == "VISA BAECKEREI KORN"]
    assert len(twins) == 2, "both identical payments find their fetched counterpart"
    assert twins[0]["fetched_name"] == "BAECKEREI KORN"
    assert booked_in(clean, "2026-08-01", "2026-08-31") == bookings("2026-08")
    assert booked_in(clean, "2026-08-20", "2026-08-31", "fake") == fetched_since_20th
    assert (
        count(
            clean,
            "SELECT count(*) FROM transaction WHERE source = 'fake' AND statement_id IS NOT NULL",
        )
        == fetched_since_20th
    )


def test_fee_printed_with_the_holder_matches_the_fetched_fee(
    fetched: TestClient, clean: Engine
) -> None:
    before = booked_in(clean, "2026-09-01", "2026-09-30")

    (shown,) = preview(fetched, pdf("2026-09"))
    (result,) = import_(fetched, pdf("2026-09"))

    (fee,) = [m for m in shown["matches"] if m["amount"] == "-1.49"]
    assert (fee["statement_name"], fee["fetched_name"]) == ("Mustermann", "Beispielbank")
    assert result["new_count"] == 0
    assert booked_in(clean, "2026-09-01", "2026-09-30") == before == bookings("2026-09")


def test_rejected_statements_do_not_block_the_others(fetched: TestClient, clean: Engine) -> None:
    results = import_(
        fetched,
        ("notes.pdf", b"not a pdf"),
        pdf("2026-06", unbalanced=True),
        pdf("2026-07", shown_iban="DE02123456780000009999"),
        pdf("2026-07"),
    )

    assert [(r["status"], r["reason"]) for r in results] == [
        ("rejected", "unreadable"),
        ("rejected", "not_balanced"),
        ("rejected", "unknown_account"),
        ("imported", None),
    ]
    assert results[1]["balanced"] is False
    assert results[2]["iban"] == "DE02123456780000009999"
    assert booked_in(clean, "2026-06-01", "2026-06-30") == 0
    assert booked_in(clean, "2026-07-01", "2026-07-31") == bookings("2026-07")


def test_missing_statement_is_a_gap_until_it_is_imported(fetched: TestClient) -> None:
    import_(fetched, pdf("2026-07"), pdf("2026-05"))
    assert gaps(fetched) == [("2026-06-01", "2026-06-30"), ("2026-08-01", "2026-08-19")]

    import_(fetched, pdf("2026-06"))
    assert gaps(fetched) == [("2026-08-01", "2026-08-19")]

    import_(fetched, pdf("2026-08"))
    assert gaps(fetched) == []
    assert checking(fetched)["covered_from"] == "2026-05-01"


def test_broken_balance_chain_is_reported_but_imported(fetched: TestClient) -> None:
    april = StatementDocument(
        account_label="Girokonto",
        account_number=CHECKING.account_number,
        iban=CHECKING.iban,
        bic=CHECKING.bic,
        year=2026,
        month=4,
        number=4,
        issued=date(2026, 4, 30),
        opening=Decimal("123.45"),
        closing=Decimal("123.45"),
        bookings=(),
    )

    results = import_(fetched, ("april.pdf", render(april)), pdf("2026-05"))

    assert [r["status"] for r in results] == ["imported", "imported"]
    stored = fetched.get(
        "/api/statements", params={"account_id": account_id(fetched, CHECKING.iban)}
    ).json()
    assert [(s["number"], s["chain_broken"]) for s in stored] == [(4, False), (5, True)]


def test_yearly_statement_of_the_savings_account(fetched: TestClient, clean: Engine) -> None:
    (result,) = import_(fetched, pdf("2025", iban=SAVINGS.iban))

    assert result["status"] == "imported"
    assert result["kind"] == "year"
    assert (result["period_start"], result["period_end"]) == ("2025-01-01", "2025-12-31")
    assert gaps(fetched, SAVINGS.iban) == [("2026-01-01", "2026-08-19")]


def test_balance_of_an_older_section_comes_from_its_statement(
    fetched: TestClient,
) -> None:
    _, data = pdf("2026-05")
    statement = parse(data)
    import_(fetched, ("may.pdf", data))
    account = account_id(fetched, CHECKING.iban)

    may = fetched.get(
        "/api/transactions",
        params={"account_id": account, "month": "2026-05", "order": "asc", "page_size": 200},
    ).json()["items"]
    newest = fetched.get("/api/transactions", params={"account_id": account}).json()["items"][0]

    assert Decimal(may[-1]["balance_after"]) == statement.closing_balance
    first = statement.bookings[0].amount
    assert Decimal(may[0]["balance_after"]) == statement.opening_balance + first
    assert Decimal(newest["balance_after"]) == Decimal(checking(fetched)["balance"]["amount"])


def test_month_of_a_statement_is_complete(fetched: TestClient) -> None:
    import_(fetched, pdf("2026-05"))

    summary = fetched.get(
        "/api/summary/monthly",
        params={
            "account_id": account_id(fetched, CHECKING.iban),
            "from": "2026-05",
            "to": "2026-06",
        },
    ).json()

    assert [m["complete"] for m in summary] == [True, False]


def test_fetch_after_the_import_takes_over_the_imported_transactions(
    fetched: TestClient, clean: Engine, clock: FrozenClock
) -> None:
    assert fetched.post("/api/bank/lock").status_code == 204
    clock.advance(timedelta(days=100))  # 2027-02-25: the bank no longer has November
    assert login(fetched, clock).status_code == 204
    import_(fetched, pdf("2026-11"), pdf("2026-12"), pdf("2027-01"))
    with clean.connect() as connection:
        salary_id = connection.scalar(
            text(
                "SELECT id FROM transaction WHERE posting_text = 'Gehalt/Rente'"
                " AND booking_date BETWEEN '2027-01-17' AND '2027-01-31'"
            )
        )
    in_overlap = booked_in(clean, "2027-01-17", "2027-01-31", "pdf")
    assert gaps(fetched) == []
    assert salary_id is not None
    assert in_overlap > 0

    assert fetched.post("/api/bank/unlock", json={"pin": FAKE_PIN}).status_code == 202
    wait_for_fetch(fetched)

    assert booked_in(clean, "2027-01-17", "2027-01-31", "pdf") == 0
    assert booked_in(clean, "2027-01-17", "2027-01-31") == in_overlap
    linked = count(
        clean,
        "SELECT count(*) FROM transaction WHERE source = 'fake' AND statement_id IS NOT NULL"
        " AND booking_date BETWEEN '2027-01-17' AND '2027-01-31'",
    )
    assert linked == in_overlap, "the fetched data replaces the imported, the link stays"
    salary = "SELECT count(*) FROM transaction WHERE id = :id AND source = 'fake'"
    assert count(clean, salary, id=salary_id) == 1, "same row, now with the fetched data"
    assert gaps(fetched) == []
    new_in_february = booked_in(clean, "2027-02-01", "2027-02-25")
    assert checking(fetched)["last_run"]["new_count"] == new_in_february


def test_needs_a_login(api: TestClient) -> None:
    response = api.post(
        "/api/statements/preview", files=[("files", ("a.pdf", b"x", "application/pdf"))]
    )

    assert response.status_code == 401


@pytest.mark.parametrize("path", ["/api/statements/preview", "/api/statements"])
def test_needs_at_least_one_file(fetched: TestClient, path: str) -> None:
    assert fetched.post(path, files=[]).status_code == 422
