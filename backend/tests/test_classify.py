"""Which rule decides a transaction."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from cashflow.classify import Strength, best_rule, rule_match
from cashflow.counterparty import Counterparty
from cashflow.models import Rule

OUT = Decimal("-10.00")
IN = Decimal("10.00")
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
    direction: str = "out",
    value: str = "fixed",
) -> Rule:
    return Rule(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        type="fixvar",
        value=value,
        direction=direction,
        match_creditor_id=creditor,
        match_iban=iban,
        match_name=name,
        match_purpose_keyword=keyword,
        created_at=datetime(2026, 1, created, tzinfo=UTC),
    )


def test_creditor_decides_where_both_have_one() -> None:
    power = rule("STADTWERKEBEISPIELSTADT", creditor="DE98ZZZ09999999999")
    other = rule("STADTWERKEBEISPIELSTADT", creditor="DE11ZZZ00000000001")

    assert rule_match(power, POWER, "", OUT) is Strength.CREDITOR
    assert rule_match(other, POWER, "", OUT) is None


def test_without_creditor_the_name_decides() -> None:
    power = rule("STADTWERKEBEISPIELSTADT", creditor="DE98ZZZ09999999999")
    from_import = rule("STADTWERKEBEISPIELSTADT")

    assert rule_match(power, IMPORTED_POWER, "", OUT) is Strength.NAME
    assert rule_match(from_import, POWER, "", OUT) is Strength.NAME


def test_iban_decides_where_both_have_one() -> None:
    assert rule_match(rule("X", iban=RENT.iban), RENT, "", OUT) is Strength.IBAN
    assert rule_match(rule("HAUSVERWALTUNGBEISPIEL", iban="DE00111"), RENT, "", OUT) is None
    assert rule_match(rule("HAUSVERWALTUNGBEISPIEL"), RENT, "", OUT) is Strength.NAME


def test_keyword_rule_is_more_specific() -> None:
    general = rule("PAYPALEUROPE", creditor=PAYPAL.creditor_id)
    streaming = rule("PAYPALEUROPE", creditor=PAYPAL.creditor_id, keyword="netflix", created=2)

    netflix = "PP.1234 Netflix International"
    assert best_rule([general, streaming], PAYPAL, netflix, OUT) is streaming
    assert best_rule([general, streaming], PAYPAL, "PP.1234 Kleiderladen", OUT) is general


def test_newest_rule_wins_among_equals() -> None:
    old, new = rule("HAUSVERWALTUNGBEISPIEL"), rule("HAUSVERWALTUNGBEISPIEL", created=5)
    assert best_rule([old, new], RENT, "", OUT) is new
    assert best_rule([], RENT, "", OUT) is None


def test_a_fixed_rule_applies_to_its_direction_only() -> None:
    outgoing = rule("HAUSVERWALTUNGBEISPIEL", iban=RENT.iban)
    incoming = rule("HAUSVERWALTUNGBEISPIEL", iban=RENT.iban, direction="in")

    assert rule_match(outgoing, RENT, "", IN) is None
    assert best_rule([outgoing, incoming], RENT, "", IN) is incoming
    assert best_rule([outgoing, incoming], RENT, "", OUT) is outgoing


def test_a_variable_rule_also_covers_refunds() -> None:
    shop = rule("PAYPALEUROPE", creditor=PAYPAL.creditor_id, value="variable")

    assert rule_match(shop, PAYPAL, "", IN) is Strength.CREDITOR
    assert best_rule([shop], PAYPAL, "Erstattung", IN) is shop


def test_a_rule_of_the_own_direction_comes_first() -> None:
    standing_order = rule("HAUSVERWALTUNGBEISPIEL", iban=RENT.iban)
    transfers_in = rule(
        "HAUSVERWALTUNGBEISPIEL", iban=RENT.iban, direction="in", value="variable", created=9
    )

    assert best_rule([standing_order, transfers_in], RENT, "", OUT) is standing_order
