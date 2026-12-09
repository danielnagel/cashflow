"""Budget months and the variable allowance, against values calculated by hand."""

from datetime import date
from decimal import Decimal

from cashflow.allowance import (
    Booked,
    BudgetMonth,
    Income,
    allowance,
    deposit_month,
    earliest_salary_day,
    salary_month,
)
from cashflow.expected import ExpectedItem, ExpectedSource

SALARY = "Gehalt/Rente"


def salary(day: str, amount: str = "3000") -> Income:
    return Income(date.fromisoformat(day), Decimal(amount), "employer", SALARY)


def deposit(day: str, key: str = "transfer") -> Income:
    return Income(date.fromisoformat(day), Decimal("600"), key, "Gutschrift")


def d(day: str) -> date:
    return date.fromisoformat(day)


def test_budget_month_starts_with_the_salary_and_ends_before_the_earliest_salary_day() -> None:
    incomes = [salary("2026-08-27"), salary("2026-09-28"), salary("2026-10-28")]

    assert earliest_salary_day([i.date for i in incomes], d("2026-11-10")) == 27
    assert salary_month(incomes, d("2026-11-10")) == BudgetMonth(
        d("2026-10-28"), d("2026-11-26"), end_estimated=True
    )
    assert salary_month(incomes, d("2026-10-01")) == BudgetMonth(
        d("2026-09-28"), d("2026-10-27"), end_estimated=False
    )


def test_salary_before_the_26th_starts_the_budget_month_at_once() -> None:
    incomes = [salary("2026-09-28"), salary("2026-10-28"), salary("2026-11-24")]

    assert salary_month(incomes, d("2026-11-24")) == BudgetMonth(
        d("2026-11-24"), d("2026-12-23"), end_estimated=True
    )
    assert salary_month(incomes, d("2026-11-23")) == BudgetMonth(
        d("2026-10-28"), d("2026-11-23"), end_estimated=False
    )


def test_without_salary_history_the_26th_is_expected() -> None:
    assert salary_month([salary("2026-10-30")], d("2026-11-03")) == BudgetMonth(
        d("2026-10-30"), d("2026-11-29"), end_estimated=True
    )
    assert earliest_salary_day([], d("2026-11-03")) == 26


def test_a_second_salary_in_the_same_month_starts_nothing() -> None:
    incomes = [salary("2026-10-28"), salary("2026-11-05", "500")]
    assert salary_month(incomes, d("2026-11-10")) is not None
    assert salary_month(incomes, d("2026-11-10")).start == d("2026-10-28")  # type: ignore[union-attr]


def test_no_salary_no_budget_month() -> None:
    assert salary_month([], d("2026-11-10")) is None


def test_deposit_on_the_29th_starts_the_new_budget_month_and_leaves_the_old_one() -> None:
    incomes = [deposit("2026-09-01"), deposit("2026-10-01"), deposit("2026-10-29")]
    today = d("2026-11-03")

    assert deposit_month(incomes, d("2026-11-03"), today) == BudgetMonth(
        d("2026-10-29"), d("2026-11-30"), end_estimated=True
    )
    assert deposit_month(incomes, d("2026-10-29"), today).start == d("2026-10-29")
    assert deposit_month(incomes, d("2026-10-15"), today) == BudgetMonth(
        d("2026-10-01"), d("2026-10-28"), end_estimated=False
    )


def test_before_the_deposit_arrived_the_month_runs_to_its_end() -> None:
    incomes = [deposit("2026-09-01"), deposit("2026-10-01")]
    assert deposit_month(incomes, d("2026-10-28"), d("2026-10-28")) == BudgetMonth(
        d("2026-10-01"), d("2026-10-31"), end_estimated=True
    )


def test_without_deposit_by_the_fourth_the_month_starts_on_the_first() -> None:
    incomes = [deposit("2026-09-01"), deposit("2026-10-01")]
    today = d("2026-11-05")

    assert deposit_month(incomes, today, today) == BudgetMonth(
        d("2026-11-01"), d("2026-11-30"), end_estimated=True
    )
    assert deposit_month(incomes, d("2026-10-20"), today).end == d("2026-10-31")


def test_one_off_income_around_the_first_is_no_deposit() -> None:
    incomes = [
        deposit("2026-09-01"),
        deposit("2026-10-01"),
        deposit("2026-10-30", key="interest"),
        deposit("2026-11-02"),
    ]
    assert deposit_month(incomes, d("2026-11-05"), d("2026-11-05")).start == d("2026-11-02")


def booked(day: str, amount: str, fixvar: str | None) -> Booked:
    return Booked(d(day), Decimal(amount), fixvar)


def rule_item(day: str, amount: str) -> ExpectedItem:
    return ExpectedItem(d(day), "Kita", Decimal(amount), ExpectedSource.RULE, fixed=True)


def test_allowance_by_hand() -> None:
    month = BudgetMonth(d("2026-10-28"), d("2026-11-26"), end_estimated=True)
    history = [
        booked("2026-10-20", "-500.00", "variable"),  # before the budget month
        booked("2026-10-28", "3000.00", "fixed"),
        booked("2026-11-01", "-950.00", "fixed"),
        booked("2026-11-02", "-60.00", "variable"),
        booked("2026-11-09", "-40.00", None),  # uncategorised counts as variable
        booked("2026-11-10", "15.00", "variable"),  # refund
        booked("2026-11-11", "-30.00", "variable"),
    ]
    expected = [
        rule_item("2026-11-25", "-180.00"),
        ExpectedItem(d("2026-11-14"), "REWE", Decimal("-25.00"), ExpectedSource.BANK, fixed=False),
    ]

    result = allowance(month, d("2026-11-12"), history, expected)

    assert result.fixed_income == Decimal("3000.00")
    assert result.fixed_expense == Decimal("1130.00")
    assert result.available == Decimal("1870.00")
    assert result.spent == Decimal("140.00")  # 60 + 40 - 15 + 30 + 25 pending
    assert result.remaining == Decimal("1730.00")
    assert result.days_left == 15  # 12 to 26 November
    assert result.weekly == Decimal("807.33")  # 1730 / 15 * 7
    assert result.spent_this_week == Decimal("55.00")  # since Monday 9 November


def test_variable_spending_lowers_the_allowance_a_planned_fixed_one_does_not() -> None:
    month = BudgetMonth(d("2026-10-28"), d("2026-11-26"), end_estimated=True)
    base = [booked("2026-10-28", "3000.00", "fixed")]
    planned = [rule_item("2026-11-25", "-180.00")]
    today = d("2026-11-12")

    before = allowance(month, today, base, planned)
    variable = allowance(month, today, [*base, booked("2026-11-12", "-50.00", "variable")], planned)
    fixed = allowance(month, today, [*base, booked("2026-11-12", "-180.00", "fixed")], [])

    assert variable.remaining == before.remaining - 50
    assert fixed.remaining == before.remaining


def test_past_budget_month_has_no_weekly_allowance() -> None:
    month = BudgetMonth(d("2026-09-28"), d("2026-10-27"), end_estimated=False)
    result = allowance(month, d("2026-11-12"), [booked("2026-09-28", "3000", "fixed")], [])
    assert result.days_left == 0
    assert result.weekly is None
    assert result.remaining == Decimal(3000)


def test_the_balance_at_the_start_is_carried_over() -> None:
    month = BudgetMonth(d("2026-10-28"), d("2026-11-26"), end_estimated=True)
    history = [booked("2026-10-28", "3000.00", "fixed"), booked("2026-11-02", "-60", "variable")]

    fresh = allowance(month, d("2026-11-12"), history, [])
    overdrawn = allowance(month, d("2026-11-12"), history, [], carried_over=Decimal("-120.50"))

    assert overdrawn.carried_over == Decimal("-120.50")
    assert overdrawn.available == fresh.available - Decimal("120.50")
    assert overdrawn.remaining == Decimal("2819.50")
