"""The possessive rule: a name ending in s or S takes only an apostrophe; any other name takes 's."""
import pytest

from backend.services.wording import possessive


@pytest.mark.parametrize("name,expected", [
    ("Acme", "Acme's"),
    ("Inkas Armored Vehicles", "Inkas Armored Vehicles'"),
    ("BLISS", "BLISS'"),
    ("Acme ", "Acme's"),
    ("  Acme\t", "Acme's"),
])
def test_possessive(name, expected):
    assert possessive(name) == expected


@pytest.mark.parametrize("name", ["Lloyd's", "Lloyd’s", "Lloyd's ", "LLOYD'S"])
def test_a_name_already_ending_in_apostrophe_s_is_left_alone(name):
    assert possessive(name) == name.strip()
