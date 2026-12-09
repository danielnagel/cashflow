"""What is still expected in a period: bank-pending transactions and fixed rules due."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from cashflow.expected import (
    ExpectedItem,
    ExpectedSource,
    Occurrence,
    PendingEntry,
    Schedule,
    outstanding,
    schedule,
    series_schedules,
)
from cashflow.models import Rule

NOVEMBER = (date(2026, 11, 1), date(2026, 11, 30))


def rule(value: str = "fixed") -> Rule:
    return Rule(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        type="fixvar",
        value=value,
        direction="out",
        match_name="X",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def history(name: str, amount: str, *days: str) -> list[Occurrence]:
    return [Occurrence(date.fromisoformat(d), Decimal(amount), name) for d in days]


def planned(occurrences: list[Occurrence], value: str = "fixed") -> tuple[Rule, Schedule]:
    plan = schedule(occurrences)
    assert plan is not None
    return rule(value), plan


def expected(
    plans: list[tuple[Rule, Schedule]],
    pending: list[PendingEntry] | None = None,
    period: tuple[date, date] = NOVEMBER,
) -> list[ExpectedItem]:
    return outstanding(plans, pending or [], *period)


def summary(items: list[ExpectedItem]) -> list[tuple[str, str, str, ExpectedSource]]:
    return [(i.date.isoformat(), i.counterparty_name, str(i.amount), i.source) for i in items]


def test_standing_order_without_pending_comes_from_its_rule() -> None:
    childcare = planned(history("Kita", "-180.00", "2026-08-31", "2026-09-30", "2026-10-30"))

    items = expected([childcare])

    assert summary(items) == [("2026-11-30", "Kita", "-180.00", ExpectedSource.RULE)]
    assert items[0].interval == 1
    assert items[0].fixed


def test_usual_day_wins_over_a_booking_before_a_weekend() -> None:
    rent = planned(history("Miete", "-950", "2026-08-01", "2026-09-01", "2026-10-01", "2026-10-30"))

    # 30 October was the rent due on Sunday 1 November.
    assert expected([rent]) == []
    assert rent[1].next_due == date(2026, 12, 1)


def test_bank_pending_and_rule_are_not_counted_twice() -> None:
    power = planned(history("Stadtwerke", "-84.00", "2026-09-10", "2026-10-10"))
    pending = [
        PendingEntry(date(2026, 11, 10), Decimal("-91.00"), "Stadtwerke", power[0]),
        PendingEntry(date(2026, 11, 12), Decimal("-23.45"), "REWE", None),
        PendingEntry(date(2026, 12, 2), Decimal("-5.00"), "REWE", None),
    ]

    items = expected([power], pending)

    assert summary(items) == [
        ("2026-11-10", "Stadtwerke", "-91.00", ExpectedSource.BANK),
        ("2026-11-12", "REWE", "-23.45", ExpectedSource.BANK),
    ]
    assert [i.fixed for i in items] == [True, False]


def test_variable_rules_expect_nothing() -> None:
    shop = planned(history("REWE", "-20", "2026-09-10", "2026-10-10"), value="variable")
    assert expected([shop]) == []


def test_booked_a_few_days_early_drops_out() -> None:
    salary = planned(history("Gehalt", "3245.67", "2026-09-28", "2026-10-28", "2026-11-24"))
    assert expected([salary]) == []


def test_still_open_salary_is_expected() -> None:
    salary = planned(history("Gehalt", "3245.67", "2026-08-27", "2026-09-28", "2026-10-28"))
    assert summary(expected([salary])) == [("2026-11-28", "Gehalt", "3245.67", ExpectedSource.RULE)]


def test_quarterly_and_yearly_only_in_their_month() -> None:
    broadcast = planned(history("Rundfunk", "-55.08", "2026-04-15", "2026-07-15"))
    insurance = planned(history("Versicherung", "-389.40", "2025-11-14", "2026-11-16"))

    assert summary(
        expected([broadcast, insurance], period=(date(2026, 10, 1), date(2026, 10, 31)))
    ) == [("2026-10-15", "Rundfunk", "-55.08", ExpectedSource.RULE)]
    assert expected([broadcast, insurance]) == []
    assert summary(expected([insurance], period=(date(2027, 11, 1), date(2027, 11, 30)))) == [
        ("2027-11-16", "Versicherung", "-389.40", ExpectedSource.RULE)
    ]


def test_due_on_the_last_day_belongs_to_its_month_even_if_booked_later() -> None:
    childcare = planned(history("Kita", "-180.00", "2026-09-30", "2026-10-31"))
    assert summary(expected([childcare])) == [
        ("2026-11-30", "Kita", "-180.00", ExpectedSource.RULE)
    ]

    # Booked on 1 December instead: it was November's, so December expects nothing yet.
    late = planned(history("Kita", "-180.00", "2026-09-30", "2026-10-31", "2026-12-01"))
    assert late[1].next_due == date(2026, 12, 31)


def test_a_missed_due_date_means_the_counterparty_stopped() -> None:
    gym = planned(history("Fitness", "-29.90", "2026-08-05", "2026-09-05"))
    assert expected([gym]) == []


def test_a_schedule_ends_one_interval_after_its_missed_due_date() -> None:
    _, insurance = planned(history("Versicherung", "-389.40", "2021-11-30", "2022-11-30"))

    assert insurance.next_due == date(2023, 11, 30)
    assert insurance.ends == date(2024, 11, 30)
    assert insurance.active(date(2024, 11, 30))
    assert not insurance.active(date(2024, 12, 1))


def amounts(occurrences: list[Occurrence]) -> list[tuple[str, str, date]]:
    return sorted(
        (str(s.last.amount), s.last.date.isoformat(), s.next_due)
        for s in series_schedules(occurrences)
    )


def by_date(*groups: list[Occurrence]) -> list[Occurrence]:
    return sorted((o for g in groups for o in g), key=lambda o: o.date)


def test_two_standing_orders_to_one_counterparty_are_two_schedules() -> None:
    month_end = history("Muster", "-1685.00", "2026-08-31", "2026-09-30", "2026-10-30")
    first = history("Muster", "-400.00", "2026-09-01", "2026-10-01", "2026-11-02")

    assert amounts(by_date(month_end, first)) == [
        ("-1685.00", "2026-10-30", date(2026, 11, 30)),
        ("-400.00", "2026-11-02", date(2026, 12, 1)),
    ]


def test_a_changed_amount_replaces_the_old_schedule() -> None:
    old = history("Muster", "-400.00", "2026-08-03", "2026-09-01", "2026-10-01")
    new = history("Muster", "-500.00", "2026-11-02", "2026-12-01")

    assert amounts(by_date(old, new)) == [("-500.00", "2026-12-01", date(2027, 1, 1))]


def test_a_changed_amount_booked_once_already_replaces_the_old_schedule() -> None:
    old = history("Hausverwaltung", "-950.00", "2026-09-01", "2026-10-01", "2026-11-02")
    new = history("Hausverwaltung", "-1100.00", "2026-12-01")

    assert amounts(by_date(old, new)) == [("-1100.00", "2026-12-01", date(2027, 1, 1))]


def test_a_one_off_booking_beside_a_schedule_is_no_schedule() -> None:
    monthly = history("Muster", "-400.00", "2026-09-01", "2026-10-01", "2026-11-02")
    extra = history("Muster", "-250.00", "2026-10-17")

    assert amounts(by_date(monthly, extra)) == [("-400.00", "2026-11-02", date(2026, 12, 1))]


def test_a_single_booking_alone_is_a_monthly_schedule() -> None:
    assert amounts(history("Neu", "-30.00", "2026-11-10")) == [
        ("-30.00", "2026-11-10", date(2026, 12, 10))
    ]


def test_both_standing_orders_of_one_rule_are_expected() -> None:
    month_end = history("Muster", "-1685.00", "2026-08-31", "2026-09-30", "2026-10-30")
    first = history("Muster", "-400.00", "2026-09-01", "2026-10-01")
    one_rule = rule()
    plans = [(one_rule, s) for s in series_schedules(by_date(month_end, first))]
    pending = [PendingEntry(date(2026, 11, 3), Decimal("-400.00"), "Muster", one_rule)]

    items = expected(plans, pending)

    assert summary(items) == [
        ("2026-11-03", "Muster", "-400.00", ExpectedSource.BANK),
        ("2026-11-30", "Muster", "-1685.00", ExpectedSource.RULE),
    ]


def test_equal_amounts_at_irregular_days_are_no_schedule() -> None:
    monthly = history("Muster", "-400.00", "2026-09-01", "2026-10-01", "2026-11-02")
    transfers = history("Muster", "-700.00", "2026-02-11", "2026-07-23")

    assert amounts(by_date(monthly, transfers)) == [("-400.00", "2026-11-02", date(2026, 12, 1))]
