"""Review, rules, expected transactions and the allowance against the fake bank.

The clock stands on 17 November 2026, the fetch covers 20 August to 17 November."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from cashflow.sources.fake import CHECKING, SAVINGS, extra_booking
from tests.conftest import (
    FrozenClock,
    account_id,
    accounts,
    runtime_of,
    select,
    unlock,
    wait_for_fetch,
)
from tests.test_statements_api import import_, pdf

RENT = "Hausverwaltung Beispiel"
SALARY = "Muster Software GmbH"
CHILDCARE = "Kita Sonnenschein e.V."


def checking_id(client: TestClient) -> str:
    return account_id(client, CHECKING.iban)


def review(client: TestClient, iban: str = CHECKING.iban) -> dict[str, Any]:
    response = client.get("/api/review", params={"account_id": account_id(client, iban)})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def group(client: TestClient, name: str) -> dict[str, Any] | None:
    return next((g for g in review(client)["groups"] if g["counterparty_name"] == name), None)


def decide(client: TestClient, decision: str, *names: str) -> int:
    groups = review(client)["groups"]
    keys = [g["key"] for g in groups if not names or g["counterparty_name"] in names]
    response = client.post(
        "/api/review/decide",
        json={"account_id": checking_id(client), "keys": keys, "decision": decision},
    )
    assert response.status_code == 200, response.text
    decided: int = response.json()["decided"]
    return decided


def transactions_of(client: TestClient, name: str) -> list[dict[str, Any]]:
    response = client.get(
        "/api/transactions",
        params={"account_id": checking_id(client), "q": name, "page_size": 200},
    )
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def rules(client: TestClient) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = client.get(
        "/api/rules", params={"account_id": checking_id(client)}
    ).json()
    return result


def rule_of(client: TestClient, name: str) -> dict[str, Any]:
    return next(r for r in rules(client) if r["counterparty_name"] == name)


def fetch_days_ahead(client: TestClient, days: int) -> None:
    runtime_of(client).fake_control.days_ahead = days
    assert client.post("/api/fetch").status_code == 202
    wait_for_fetch(client)


def test_fetch_suggests_fixed_and_variable(fetched: TestClient) -> None:
    result = review(fetched)
    suggestions = {g["counterparty_name"]: g["suggestion"] for g in result["groups"]}

    assert suggestions[RENT] == "fixed"
    assert suggestions[SALARY] == "fixed"
    assert suggestions["Streamingdienst Europe B.V."] == "fixed"
    assert suggestions[CHILDCARE] == "fixed"
    assert suggestions["REWE MARKT GMBH"] == "variable"
    assert suggestions["ARAL STATION"] == "variable"
    # One booking in the fetched period: nothing to recognise yet.
    assert suggestions["Rundfunk Beitragsservice"] is None

    total = sum(g["count"] for g in result["groups"])
    assert result["count"] == total == len(transactions_of(fetched, ""))
    checking = next(a for a in accounts(fetched)["accounts"] if a["iban"] == CHECKING.iban)
    assert checking["review_count"] == total
    rent = group(fetched, RENT)
    assert rent is not None
    assert rent["confidence"] == "high"
    assert rent["items"][0]["booking_date"] > rent["items"][-1]["booking_date"]


def test_decisions_empty_the_review(fetched: TestClient) -> None:
    open_groups = len(review(fetched)["groups"])
    accepted = decide(fetched, "accept")
    assert 0 < accepted < open_groups

    remaining = review(fetched)
    assert {g["suggestion"] for g in remaining["groups"]} == {None}
    assert {r["counterparty_name"]: r["value"] for r in rules(fetched)}[RENT] == "fixed"
    assert all(t["fixvar_status"] == "confirmed" for t in transactions_of(fetched, RENT))

    assert decide(fetched, "none") == len(remaining["groups"])
    assert review(fetched) == {"count": 0, "groups": []}
    # Left uncategorised: reviewed, but without a rule.
    broadcast = transactions_of(fetched, "Rundfunk")
    assert [(t["fixvar"], t["fixvar_status"]) for t in broadcast] == [(None, "confirmed")]
    assert "Rundfunk Beitragsservice" not in {r["counterparty_name"] for r in rules(fetched)}


def test_deciding_against_the_suggestion(fetched: TestClient) -> None:
    assert decide(fetched, "variable", RENT) == 1
    assert decide(fetched, "fixed", "ARAL STATION") == 1

    assert {t["fixvar"] for t in transactions_of(fetched, RENT)} == {"variable"}
    assert {t["fixvar"] for t in transactions_of(fetched, "ARAL")} == {"fixed"}
    assert group(fetched, RENT) is None


def test_rule_confirms_the_next_transaction_without_review(fetched: TestClient) -> None:
    decide(fetched, "accept", RENT)

    fetch_days_ahead(fetched, 15)  # the bank books the rent of December

    rent = transactions_of(fetched, RENT)
    assert rent[0]["booking_date"] == "2026-12-01"
    assert (rent[0]["fixvar"], rent[0]["fixvar_status"]) == ("fixed", "confirmed")
    assert rent[0]["rule_id"] == rule_of(fetched, RENT)["id"]
    assert group(fetched, RENT) is None


def test_change_of_a_single_transaction_survives_the_next_fetch(fetched: TestClient) -> None:
    decide(fetched, "accept", RENT)
    single = transactions_of(fetched, RENT)[1]
    response = fetched.put(
        f"/api/transactions/{single['id']}/fixvar", json={"value": "variable", "scope": "single"}
    )
    assert response.status_code == 204

    fetch_days_ahead(fetched, 15)

    after = {t["id"]: t for t in transactions_of(fetched, RENT)}
    assert (after[single["id"]]["fixvar"], after[single["id"]]["manual_override"]) == (
        "variable",
        True,
    )
    assert rule_of(fetched, RENT)["value"] == "fixed"
    assert sorted(t["fixvar"] for t in after.values()) == ["fixed"] * (len(after) - 1) + [
        "variable"
    ]


@pytest.mark.parametrize(("scope", "older"), [("future", "fixed"), ("all", "variable")])
def test_changing_the_rule_for_future_or_also_past_transactions(
    fetched: TestClient, scope: str, older: str
) -> None:
    decide(fetched, "accept", RENT)
    newest = transactions_of(fetched, RENT)[0]

    response = fetched.put(
        f"/api/transactions/{newest['id']}/fixvar", json={"value": "variable", "scope": scope}
    )

    assert response.status_code == 204
    assert rule_of(fetched, RENT)["value"] == "variable"
    after = transactions_of(fetched, RENT)
    assert after[0]["fixvar"] == "variable"
    assert {t["fixvar"] for t in after[1:]} == {older}
    fetch_days_ahead(fetched, 15)
    assert transactions_of(fetched, RENT)[0]["fixvar"] == "variable"


def test_rules_page_changes_and_deletes(fetched: TestClient) -> None:
    decide(fetched, "accept", RENT, "REWE MARKT GMBH")
    rent = rule_of(fetched, RENT)
    assert rent["transaction_count"] == len(transactions_of(fetched, RENT))
    assert rent["match_iban"] == "DE89370400440532013000"
    assert rent["match_name"] == "HAUSVERWALTUNGBEISPIEL"

    response = fetched.patch(f"/api/rules/{rent['id']}", json={"value": "variable", "scope": "all"})
    assert response.status_code == 204
    assert {t["fixvar"] for t in transactions_of(fetched, RENT)} == {"variable"}

    assert fetched.delete(f"/api/rules/{rent['id']}").status_code == 204
    assert RENT not in {r["counterparty_name"] for r in rules(fetched)}
    # What the rule decided stays, the next one is reviewed again.
    assert {t["fixvar_status"] for t in transactions_of(fetched, RENT)} == {"confirmed"}
    fetch_days_ahead(fetched, 15)
    rent_group = group(fetched, RENT)
    assert rent_group is not None
    assert [i["booking_date"] for i in rent_group["items"]] == ["2026-12-01"]
    assert fetched.delete(f"/api/rules/{rent['id']}").status_code == 404


def test_rule_from_a_fetched_transaction_applies_to_imported_ones(fetched: TestClient) -> None:
    decide(fetched, "accept", "Stadtwerke Beispielstadt")
    import_(fetched, pdf("2026-06"))

    imported = [t for t in transactions_of(fetched, "Stadtwerke") if t["booking_date"] < "2026-07"]
    assert len(imported) == 1
    assert (imported[0]["fixvar"], imported[0]["fixvar_status"]) == ("fixed", "confirmed")
    assert imported[0]["rule_id"] == rule_of(fetched, "Stadtwerke Beispielstadt")["id"]


def summary(client: TestClient, month: str) -> dict[str, Any]:
    response = client.get(
        "/api/summary/monthly",
        params={"account_id": checking_id(client), "from": month, "to": month},
    )
    result: dict[str, Any] = response.json()[0]
    return result


def test_current_month_shows_what_is_still_expected(fetched: TestClient) -> None:
    decide(fetched, "accept")
    november = summary(fetched, "2026-11")
    items = november["pending_items"]

    by_rule = [
        (i["date"], i["counterparty_name"], i["amount"]) for i in items if i["source"] == "rule"
    ]
    assert by_rule == [
        ("2026-11-28", SALARY, "3245.67"),
        ("2026-11-30", CHILDCARE, "-180.00"),
    ]
    bank = [i for i in items if i["source"] == "bank"]
    assert bank
    assert all("2026-11-18" <= i["date"] <= "2026-11-30" for i in bank)
    # Pending at the bank with a rule: counted once, as pending.
    bank_rules = {i["rule_id"] for i in bank if i["rule_id"]}
    assert bank_rules
    assert not bank_rules & {i["rule_id"] for i in items if i["source"] == "rule"}

    income = sum(Decimal(i["amount"]) for i in items if Decimal(i["amount"]) > 0)
    expense = -sum(Decimal(i["amount"]) for i in items if Decimal(i["amount"]) < 0)
    assert Decimal(november["pending_income"]) == income
    assert Decimal(november["pending_expense"]) == expense
    assert Decimal(november["forecast"]) == Decimal(november["diff"]) + income - expense
    assert summary(fetched, "2026-10")["pending_items"] is None


def test_booked_standing_order_leaves_the_expected(fetched: TestClient) -> None:
    decide(fetched, "accept")
    before = summary(fetched, "2026-11")

    fetch_days_ahead(fetched, 13)  # books 30 November

    after = summary(fetched, "2026-11")
    assert CHILDCARE not in [i["counterparty_name"] for i in after["pending_items"]]
    assert Decimal(after["expense"]) >= Decimal(before["expense"]) + 180
    assert Decimal(after["pending_expense"]) < Decimal(before["pending_expense"])


def allowance(client: TestClient, iban: str = CHECKING.iban, **params: str) -> dict[str, Any]:
    response = client.get(
        "/api/allowance", params={"account_id": account_id(client, iban), **params}
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def set_anchor(client: TestClient, anchor: str, iban: str = CHECKING.iban) -> None:
    response = client.put(
        f"/api/accounts/{account_id(client, iban)}/budget-anchor", json={"anchor": anchor}
    )
    assert response.status_code == 204, response.text


def test_allowance_needs_an_anchor(fetched: TestClient) -> None:
    result = allowance(fetched)
    assert (result["anchor"], result["start"], result["remaining"]) == ("none", None, None)
    response = fetched.put(
        f"/api/accounts/{checking_id(fetched)}/budget-anchor", json={"anchor": "weekly"}
    )
    assert response.status_code == 422


def test_allowance_of_the_salary_month(fetched: TestClient) -> None:
    decide(fetched, "accept")
    set_anchor(fetched, "salary")

    result = allowance(fetched)

    salary = next(t for t in transactions_of(fetched, SALARY) if t["booking_date"] < "2026-11")
    assert result["start"] == salary["booking_date"]
    assert result["end_estimated"] is True
    assert result["end"] < "2026-11-30"
    assert Decimal(result["available"]) == Decimal(result["carried_over"]) + Decimal(
        result["fixed_income"]
    ) - Decimal(result["fixed_expense"])
    assert Decimal(result["remaining"]) == Decimal(result["available"]) - Decimal(result["spent"])
    # What remains is what is left on the account once everything expected in the budget month,
    # pending at the bank or planned by a rule, has been booked.
    balance = next(a for a in accounts(fetched)["accounts"] if a["iban"] == CHECKING.iban)[
        "balance"
    ]
    expected = sum((Decimal(e["amount"]) for e in result["expected"]), Decimal(0))
    assert Decimal(result["remaining"]) == Decimal(balance["amount"]) + expected
    days_left = (date.fromisoformat(result["end"]) - date(2026, 11, 17)).days + 1
    assert result["days_left"] == days_left
    assert Decimal(result["weekly"]) == (Decimal(result["remaining"]) / days_left * 7).quantize(
        Decimal("0.01")
    )
    assert (
        next(a for a in accounts(fetched)["accounts"] if a["iban"] == CHECKING.iban)[
            "budget_anchor"
        ]
        == "salary"
    )


def test_variable_spending_lowers_the_allowance_a_planned_fixed_one_does_not(
    user: TestClient, clock: FrozenClock
) -> None:
    clock.now = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
    unlock(user)
    select(user, CHECKING.iban)
    decide(user, "accept")
    set_anchor(user, "salary")
    before = allowance(user)
    assert "Mobilfunk Muster GmbH" in [e["counterparty_name"] for e in before["expected"]]
    bookings = runtime_of(user).fake_control.bookings

    bookings.append(extra_booking(date(2026, 11, 3), Decimal("-50.00"), "Moebelhaus", "Regal"))
    fetch_days_ahead(user, 0)
    after_variable = allowance(user)
    bookings.append(
        extra_booking(date(2026, 11, 3), Decimal("-19.99"), "Mobilfunk Muster GmbH", "Rechnung")
    )
    fetch_days_ahead(user, 0)
    after_fixed = allowance(user)

    assert Decimal(after_variable["remaining"]) == Decimal(before["remaining"]) - 50
    assert after_fixed["remaining"] == after_variable["remaining"]
    assert after_fixed["available"] == before["available"]
    assert "Mobilfunk Muster GmbH" not in [e["counterparty_name"] for e in after_fixed["expected"]]


def test_a_fixed_rule_does_not_decide_the_other_direction(
    user: TestClient, clock: FrozenClock
) -> None:
    clock.now = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
    unlock(user)
    select(user, CHECKING.iban)
    decide(user, "accept")
    decide(user, "none")
    assert review(user)["count"] == 0

    bookings = runtime_of(user).fake_control.bookings
    bookings.append(extra_booking(date(2026, 11, 3), Decimal("90.00"), CHILDCARE, "Erstattung"))
    bookings.append(extra_booking(date(2026, 11, 3), Decimal("12.50"), "REWE MARKT GMBH", "Pfand"))
    fetch_days_ahead(user, 0)

    # The fixed rule of the childcare is for outgoing only; the variable one of the supermarket
    # also covers its refund.
    groups = review(user)["groups"]
    assert [(g["counterparty_name"], g["direction"], g["count"]) for g in groups] == [
        (CHILDCARE, "in", 1)
    ]
    assert rule_of(user, CHILDCARE)["direction"] == "out"
    assert transactions_of(user, "Pfand")[0]["fixvar"] == "variable"


def test_household_account_starts_its_month_with_the_deposit(fetched: TestClient) -> None:
    set_anchor(fetched, "deposit", SAVINGS.iban)

    current = allowance(fetched, SAVINGS.iban)
    previous = allowance(fetched, SAVINGS.iban, day="2026-10-15")

    # 1 November 2026 is a Sunday: the standing order came on Friday 30 October.
    assert (current["start"], current["end"]) == ("2026-10-30", "2026-11-30")
    assert (previous["start"], previous["end"]) == ("2026-10-01", "2026-10-29")
    assert previous["weekly"] is None
    # The deposit of 30 October belongs to the new month only.
    assert previous["fixed_income"] == current["fixed_income"] == "200.00"
    assert Decimal(previous["remaining"]) == Decimal(previous["carried_over"]) + 200
    # What remained of a past budget month is carried over into the next.
    assert current["carried_over"] == previous["remaining"]


def fixed_costs(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/fixed-costs", params={"account_id": checking_id(client)})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def test_fixed_costs_need_decided_rules(fetched: TestClient) -> None:
    assert fixed_costs(fetched) == {
        "income": "0",
        "expense": "0",
        "difference": "0",
        "items": [],
    }


def test_fixed_costs_list_the_fixed_rules_per_month(fetched: TestClient) -> None:
    decide(fetched, "accept")

    costs = fixed_costs(fetched)

    names = [i["counterparty_name"] for i in costs["items"]]
    assert names[0] == SALARY
    assert {RENT, CHILDCARE} <= set(names)
    assert "REWE MARKT GMBH" not in names
    rent = next(i for i in costs["items"] if i["counterparty_name"] == RENT)
    assert (rent["amount"], rent["monthly"], rent["interval"], rent["next_due"]) == (
        "-950.00",
        "-950.00",
        1,
        "2026-12-01",
    )
    assert costs["income"] == "3245.67"
    expense = -sum(Decimal(i["monthly"]) for i in costs["items"] if Decimal(i["monthly"]) < 0)
    assert Decimal(costs["expense"]) == expense
    assert Decimal(costs["difference"]) == Decimal("3245.67") - expense


def test_endpoints_need_a_login(api: TestClient) -> None:
    some_id = "00000000-0000-0000-0000-000000000000"
    assert api.get("/api/review", params={"account_id": some_id}).status_code == 401
    assert api.get("/api/rules", params={"account_id": some_id}).status_code == 401
    assert api.get("/api/allowance", params={"account_id": some_id}).status_code == 401
    assert api.get("/api/fixed-costs", params={"account_id": some_id}).status_code == 401
    assert api.delete(f"/api/rules/{some_id}").status_code == 401
