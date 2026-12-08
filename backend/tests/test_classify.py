"""Which rule decides a transaction."""

import uuid
from datetime import UTC, datetime

from cashflow.classify import Strength, best_rule, rule_match
from cashflow.counterparty import Counterparty
from cashflow.models import Rule

POWER = Counterparty.of("DE98ZZZ09999999999", "SW-1", None, "Stadtwerke Beispielstadt")
IMPORTED_POWER = Counterparty.of(None, None, None, "Stadtwerke Beispiel stadt")
RENT = Counterparty.of(None, None, "DE89370400440532013000", "Hausverwaltung Beispiel")
PAYPAL = Counterparty.of("LU96ZZZ0000000000000000058", "M-1", None, "PayPal Europe")


def rule(
    name: str,
    creditor: str | None = None,
    iban: str | None = None,
    keyword: str | None = None,
    created: int = 1,
) -> Rule:
    return Rule(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        type="fixvar",
        value="fixed",
        match_creditor_id=creditor,
        match_iban=iban,
        match_name=name,
        match_purpose_keyword=keyword,
        created_at=datetime(2026, 1, created, tzinfo=UTC),
    )


def test_creditor_decides_where_both_have_one() -> None:
    power = rule("STADTWERKEBEISPIELSTADT", creditor="DE98ZZZ09999999999")
    other = rule("STADTWERKEBEISPIELSTADT", creditor="DE11ZZZ00000000001")

    assert rule_match(power, POWER, "") is Strength.CREDITOR
    assert rule_match(other, POWER, "") is None


def test_without_creditor_the_name_decides() -> None:
    power = rule("STADTWERKEBEISPIELSTADT", creditor="DE98ZZZ09999999999")
    from_import = rule("STADTWERKEBEISPIELSTADT")

    assert rule_match(power, IMPORTED_POWER, "") is Strength.NAME
    assert rule_match(from_import, POWER, "") is Strength.NAME


def test_iban_decides_where_both_have_one() -> None:
    assert rule_match(rule("X", iban=RENT.iban), RENT, "") is Strength.IBAN
    assert rule_match(rule("HAUSVERWALTUNGBEISPIEL", iban="DE00111"), RENT, "") is None
    assert rule_match(rule("HAUSVERWALTUNGBEISPIEL"), RENT, "") is Strength.NAME


def test_keyword_rule_is_more_specific() -> None:
    general = rule("PAYPALEUROPE", creditor=PAYPAL.creditor_id)
    streaming = rule("PAYPALEUROPE", creditor=PAYPAL.creditor_id, keyword="netflix", created=2)

    assert best_rule([general, streaming], PAYPAL, "PP.1234 Netflix International") is streaming
    assert best_rule([general, streaming], PAYPAL, "PP.1234 Kleiderladen") is general


def test_newest_rule_wins_among_equals() -> None:
    old, new = rule("HAUSVERWALTUNGBEISPIEL"), rule("HAUSVERWALTUNGBEISPIEL", created=5)
    assert best_rule([old, new], RENT, "") is new
    assert best_rule([], RENT, "") is None
