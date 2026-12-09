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


def test_fixed_rules_get_a_direction_and_release_the_other_one(owner_engine: Engine) -> None:
    config = alembic_config()
    command.downgrade(config, "0004")
    account, fixed, variable = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    standing_order, transfer_in, purchase, refund = (uuid.uuid4() for _ in range(4))
    with owner_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO account (id, iban, name, bank_code, product_name, owner_name,"
                " supports_transactions) VALUES (:id, 'DE94123456780000001234', 'Girokonto',"
                " '12345678', 'Girokonto', 'Erika', true)"
            ),
            {"id": account},
        )
        for rule, value, origin in ((fixed, "fixed", standing_order), (variable, "variable", None)):
            connection.execute(
                text(
                    "INSERT INTO rule (id, account_id, type, value, match_name,"
                    " created_from_transaction_id, created_at) VALUES (:id, :account, 'fixvar',"
                    " :value, 'MUSTER', :tx, now())"
                ),
                {"id": rule, "account": account, "value": value, "tx": origin},
            )
        for tx, amount, rule, value in (
            (standing_order, -1685, fixed, "fixed"),
            (transfer_in, 700, fixed, "fixed"),
            (purchase, -40, variable, "variable"),
            (refund, 40, variable, "variable"),
        ):
            connection.execute(
                text(
                    "INSERT INTO transaction (id, account_id, booking_date, amount, currency,"
                    " counterparty_name, purpose, posting_text, card_payment, raw, hash, source,"
                    " imported_at, fixvar, fixvar_status, rule_id) VALUES (:id, :account,"
                    " '2026-11-30', :amount, 'EUR', 'Muster', '', 'Dauerauftrag', false, '{}',"
                    " :hash, 'fake', now(), :value, 'confirmed', :rule)"
                ),
                {
                    "id": tx,
                    "account": account,
                    "amount": amount,
                    "hash": str(tx),
                    "rule": rule,
                    "value": value,
                },
            )

    command.upgrade(config, "head")

    with owner_engine.connect() as connection:
        directions = {
            value: direction
            for value, direction in connection.execute(
                text("SELECT value, direction FROM rule")
            ).all()
        }
        linked = {
            tx: (rule, status)
            for tx, rule, status in connection.execute(
                text("SELECT id, rule_id, fixvar_status FROM transaction")
            ).all()
        }
    with owner_engine.begin() as connection:
        for table in ("transaction", "rule", "account"):
            connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    # The variable rule has no origin: most of its transactions decide, a tie is outgoing.
    assert directions == {"fixed": "out", "variable": "out"}
    assert linked == {
        standing_order: (fixed, "confirmed"),
        transfer_in: (None, "uncategorized"),
        purchase: (variable, "confirmed"),
        refund: (variable, "confirmed"),
    }
