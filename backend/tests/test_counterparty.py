import pytest

from cashflow.counterparty import Counterparty, name_key, same_name


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("VISA REWE MARKT GMBH", "REWEMARKT"),
        ("Rewe Markt GmbH", "REWEMARKT"),
        ("ARAL STATION 0815", "ARALSTATION"),
        ("Muster Software GmbH & Co. KG", "MUSTERSOFTWARE"),
        ("Streamingdienst Europe B.V.", "STREAMINGDIENSTEUROPE"),
        ("AMAZON PAYMENTS EUROPE S.C.A.", "AMAZONPAYMENTSEUROPE"),
        ("Stadtwerke Bielefel d", "STADTWERKEBIELEFELD"),
        ("Straßenbahn AG", "STRASSENBAHN"),
    ],
)
def test_name_key(name: str, key: str) -> None:
    assert name_key(name) == key


def test_a_short_name_keeps_its_legal_form() -> None:
    assert name_key("ABC AG") == "ABCAG"


def test_same_name_allows_a_cut_off_name_of_some_length() -> None:
    assert same_name("HAUSVERWALTUNG", "HAUSVERWALTUNGBEISPIEL")
    assert not same_name("REWE", "REWEMARKT")
    assert not same_name("", "")
    assert not same_name("ALDISUED", "ALDINORD")


def test_key_prefers_creditor_then_iban_then_name() -> None:
    assert (
        Counterparty.of("DE98ZZZ1", "M-1", "DE89 3704", "Stadtwerke").key == "creditor:DE98ZZZ1/M-1"
    )
    assert Counterparty.of(None, None, "DE89 3704", "Miete").key == "iban:DE893704"
    assert Counterparty.of(None, None, None, "VISA ALDI SUED").key == "name:ALDISUED"
