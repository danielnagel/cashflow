import uuid

from alembic import command
from sqlalchemy import Engine, inspect, text

from tests.conftest import alembic_config


def table_names(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def test_upgrade_and_downgrade_run_through(owner_engine: Engine) -> None:
    config = alembic_config()

    command.downgrade(config, "base")
    assert table_names(owner_engine) <= {"alembic_version"}

    command.upgrade(config, "head")
    assert "account" in table_names(owner_engine)


def test_models_match_migrations(owner_engine: Engine) -> None:
    command.check(alembic_config())


def test_coverage_of_earlier_fetches_becomes_fetch_periods(owner_engine: Engine) -> None:
    config = alembic_config()
    command.downgrade(config, "0002")
    account = uuid.uuid4()
    with owner_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO account (id, iban, name, bank_code, product_name, owner_name,"
                " supports_transactions, covered_from, covered_to) VALUES (:id,"
                " 'DE94123456780000001234', 'Girokonto', '12345678', 'Girokonto', 'Erika',"
                " true, '2026-08-20', '2026-11-17')"
            ),
            {"id": account},
        )
        # A gap from a long pause moved the start of the coverage behind the gap.
        connection.execute(
            text(
                "INSERT INTO coverage_gap (id, account_id, gap_from, gap_to, detected_at)"
                " VALUES (:id, :account, '2026-06-02', '2026-08-19', now())"
            ),
            {"id": uuid.uuid4(), "account": account},
        )
        connection.execute(
            text(
                "INSERT INTO transaction (id, account_id, booking_date, amount, currency,"
                " counterparty_name, purpose, posting_text, card_payment, raw, hash, source,"
                " imported_at) VALUES (:id, :account, '2026-03-04', -1, 'EUR', 'X', '',"
                " 'Lastschrift', false, '{}', 'h', 'fake', now())"
            ),
            {"id": uuid.uuid4(), "account": account},
        )

    command.upgrade(config, "head")

    with owner_engine.connect() as connection:
        periods = connection.execute(
            text("SELECT period_start, period_end FROM fetch_period ORDER BY period_start")
        ).all()
        covered_from = connection.scalar(text("SELECT covered_from FROM account"))
    with owner_engine.begin() as connection:
        for table in ("transaction", "fetch_period", "coverage_gap", "account"):
            connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    assert [(str(a), str(b)) for a, b in periods] == [
        ("2026-03-04", "2026-06-01"),
        ("2026-08-20", "2026-11-17"),
    ]
    assert str(covered_from) == "2026-03-04"
