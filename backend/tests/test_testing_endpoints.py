import uuid
from datetime import timedelta

import pytest
from sqlalchemy import Engine, text

from cashflow.config import Mode
from cashflow.sources.fake import CHECKING, LOAN
from cashflow.statement_pdf import parse
from tests.conftest import APP, FrozenClock, client_for, runtime_of

STATEMENT = {"iban": CHECKING.iban, "period": "2026-10"}


@pytest.mark.parametrize("mode", [Mode.PROD, Mode.DEV])
def test_testing_endpoints_do_not_exist_outside_e2e_mode(migrated: None, mode: Mode) -> None:
    with client_for(APP.model_copy(update={"mode": mode})) as client:
        assert client.post("/api/_test/reset").status_code == 404
        assert client.get("/api/_test/reset").status_code == 404
        assert client.put("/api/_test/bank", json={"scenario": "ok"}).status_code == 404
        assert client.get("/api/_test/bank").status_code == 404
        assert client.put("/api/_test/clock", json={"today": None}).status_code == 404
        assert client.post("/api/_test/bank/bookings", json={}).status_code == 404
        assert client.post("/api/_test/age", json={"days": 100}).status_code == 404
        assert client.get("/api/_test/statement", params=STATEMENT).status_code == 404


def test_reset_empties_all_tables_in_e2e_mode(app_engine: Engine) -> None:
    with app_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO account (id, iban, name, bank_code, product_name, owner_name,"
                " supports_transactions) VALUES (:id, 'DE00RESET', 'Test', '12345678',"
                " 'Girokonto', 'Test', true)"
            ),
            {"id": uuid.uuid4()},
        )

    with client_for(APP.model_copy(update={"mode": Mode.E2E})) as client:
        assert client.post("/api/_test/reset").status_code == 204

    with app_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM account")) == 0


def test_statement_of_the_fake_bank(migrated: None, clock: FrozenClock) -> None:
    with client_for(APP.model_copy(update={"mode": Mode.E2E}), clock) as client:
        response = client.get("/api/_test/statement", params=STATEMENT)
        broken = client.get("/api/_test/statement", params={**STATEMENT, "unbalanced": True})
        foreign = client.get("/api/_test/statement", params={**STATEMENT, "foreign": True})
        current = client.get("/api/_test/statement", params={**STATEMENT, "period": "2026-11"})
        this_year = client.get("/api/_test/statement", params={**STATEMENT, "period": "2026"})
        loan = client.get("/api/_test/statement", params={**STATEMENT, "iban": LOAN.iban})

    assert response.headers["content-type"] == "application/pdf"
    statement = parse(response.content)
    assert (statement.iban, statement.month, statement.balanced) == (CHECKING.iban, 10, True)
    assert not parse(broken.content).balanced
    assert parse(foreign.content).iban != CHECKING.iban
    assert current.status_code == this_year.status_code == 422
    assert loan.status_code == 404


def test_clock_moves_the_day_of_backend_and_fake_bank(migrated: None, clock: FrozenClock) -> None:
    with client_for(APP.model_copy(update={"mode": Mode.E2E}), clock) as client:
        runtime = runtime_of(client)
        assert client.put("/api/_test/clock", json={"today": "2026-12-24"}).status_code == 204
        moved = runtime.clock()
        client.put("/api/_test/clock", json={"today": None})
        back = runtime.clock()

    assert moved - clock() == timedelta(days=37)
    assert back == clock()


def test_bookings_are_added_to_the_fake_checking_account(migrated: None) -> None:
    booking = {"booking_date": "2026-11-03", "amount": "-50.00", "name": "Moebelhaus"}
    with client_for(APP.model_copy(update={"mode": Mode.E2E})) as client:
        assert client.post("/api/_test/bank/bookings", json=booking).status_code == 204
        added = runtime_of(client).fake_control.bookings
        assert client.post("/api/_test/reset").status_code == 204
        after_reset = runtime_of(client).fake_control.bookings

    assert [(b.booking_date.isoformat(), str(b.amount), b.counterparty_name) for b in added] == [
        ("2026-11-03", "-50.00", "Moebelhaus")
    ]
    assert after_reset == []
