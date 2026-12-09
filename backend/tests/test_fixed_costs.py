"""The fixed income and expenses that currently apply, per month."""

from datetime import date
from decimal import Decimal

from cashflow.fixed_costs import fixed_costs
from tests.test_expected import history, planned

TODAY = date(2026, 12, 8)


def test_monthly_fixed_income_and_expenses_with_their_difference() -> None:
    salary = planned(history("Arbeitgeber", "3245.67", "2026-10-28", "2026-11-27"))
    rent = planned(history("Hausverwaltung", "-950.00", "2026-10-01", "2026-11-01", "2026-12-01"))
    phone = planned(history("Mobilfunk", "-19.99", "2026-10-03", "2026-11-03"))

    costs = fixed_costs([salary, rent, phone], TODAY)

    assert [(c.counterparty_name, c.amount, c.monthly) for c in costs.items] == [
        ("Arbeitgeber", Decimal("3245.67"), Decimal("3245.67")),
        ("Hausverwaltung", Decimal("-950.00"), Decimal("-950.00")),
        ("Mobilfunk", Decimal("-19.99"), Decimal("-19.99")),
    ]
    assert costs.income == Decimal("3245.67")
    assert costs.expense == Decimal("969.99")
    assert costs.difference == Decimal("2275.68")


def test_quarterly_and_yearly_count_with_their_monthly_share() -> None:
    insurance = planned(history("Versicherung", "-389.40", "2025-03-15", "2026-03-15"))
    broadcast = planned(history("Rundfunk", "-55.08", "2026-07-15", "2026-10-15"))

    costs = fixed_costs([insurance, broadcast], TODAY)

    assert [(c.counterparty_name, c.interval, c.monthly, c.next_due) for c in costs.items] == [
        ("Versicherung", 12, Decimal("-32.45"), date(2027, 3, 15)),
        ("Rundfunk", 3, Decimal("-18.36"), date(2027, 1, 15)),
    ]
    assert costs.expense == Decimal("50.81")
    assert costs.difference == Decimal("-50.81")


def test_stopped_and_variable_counterparties_are_left_out() -> None:
    old_insurance = planned(history("Alte Versicherung", "-120.00", "2021-11-30", "2022-11-30"))
    gym = planned(history("Fitness", "-29.90", "2026-08-05", "2026-09-05"))
    supermarket = planned(history("REWE", "-60.00", "2026-10-02", "2026-11-02"), "variable")
    late_gym = planned(history("Sportverein", "-15.00", "2026-09-10", "2026-10-10"))

    costs = fixed_costs([old_insurance, gym, supermarket, late_gym], TODAY)

    # Sportverein missed 10 November, but is still within one interval of it.
    assert [c.counterparty_name for c in costs.items] == ["Sportverein"]


def test_without_fixed_costs_everything_is_zero() -> None:
    costs = fixed_costs([], TODAY)

    assert costs.items == []
    assert (costs.income, costs.expense, costs.difference) == (Decimal(0),) * 3
    assert str(costs.expense) == "0"
