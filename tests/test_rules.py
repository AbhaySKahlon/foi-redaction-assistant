import pytest

from foi_redact.detectors.rules import (
    abn_is_valid,
    detect_with_rules,
    medicare_is_valid,
    tfn_is_valid,
)


@pytest.mark.parametrize(
    ("check", "valid", "invalid"),
    [
        (tfn_is_valid, "123 456 782", "123 456 789"),
        (abn_is_valid, "51 824 753 556", "51 824 753 557"),
        (medicare_is_valid, "2123 45670 1", "2123 45671 1"),
    ],
)
def test_check_digits(check, valid, invalid):
    assert check(valid)
    assert not check(invalid)


def _found(text: str) -> set[str]:
    return {f.text for f in detect_with_rules(0, text)}


def test_finds_contact_details():
    found = _found("Call 0412 345 678, +61 412 345 678 or (02) 6123 4567; email a.b@example.gov.au")
    assert {"0412 345 678", "+61 412 345 678", "(02) 6123 4567", "a.b@example.gov.au"} <= found


def test_identifiers_need_valid_check_digit():
    assert "123 456 782" in _found("TFN 123 456 782")
    assert "123 456 789" not in _found("Ref 123 456 789")


def test_finds_medicare_and_abn():
    found = _found("Medicare 2123 45670 1, supplier ABN 51 824 753 556")
    assert "2123 45670 1" in found
    assert "51 824 753 556" in found
