from types import SimpleNamespace as NS

import pytest

from app.rules import discount_pct, parse_size, passes_price, passes_rules, size_matches


@pytest.mark.parametrize(
    "text,gender,expected",
    [
        ("12", "mens", ("12", None)),
        ("12.0", "mens", ("12", None)),
        ("11.5", "mens", ("11.5", None)),
        ("US 12", "mens", ("12", None)),
        ("10½", "mens", ("10.5", None)),
        ("10 1/2", "mens", ("10.5", None)),
        ("12 D", "mens", ("12", "regular")),
        ("12 2E", "mens", ("12", "wide")),
        ("12 EE", "mens", ("12", "wide")),
        ("12 Wide", "mens", ("12", "wide")),
        ("12 X-Wide", "mens", ("12", "xwide")),
        ("M 12 / W 13.5", "mens", ("12", None)),
        ("M 12 / W 13.5", "womens", ("13.5", None)),
        ("Men's 12", "mens", ("12", None)),
        ("UK 11 / US 12", "mens", ("12", None)),
        ("8 B", "womens", ("8", "regular")),
        ("8 D", "womens", ("8", "wide")),
        ("XL", "mens", None),
        ("", "mens", None),
    ],
)
def test_parse_size(text, gender, expected):
    assert parse_size(text, gender) == expected


def test_size_matches_width_logic():
    assert size_matches(["11", "12", "13"], "12")
    assert size_matches(["11.5", "12.0", "12.5"], "12")  # Running Warehouse style
    assert not size_matches(["11.5", "12.5"], "12.0")
    assert not size_matches(["11", "12.5", "13"], "12")
    assert not size_matches(["12 2E"], "12", "regular")
    assert size_matches(["12 2E"], "12", "wide")
    assert size_matches(["12 2E", "12 D"], "12", "regular")
    assert size_matches(["12 2E"], "12", "any")
    # Wide variant sold as its own product: sizes don't mention width but the name does.
    assert size_matches(["12"], "12", "wide", product_name="Ghost 16 Wide")
    assert not size_matches(["12"], "12", "regular", product_name="Ghost 16 Wide")


def test_discount_pct():
    assert discount_pct(90, 120) == 25.0
    assert discount_pct(120, 120) == 0
    assert discount_pct(90, None) == 0
    assert discount_pct(None, 120) == 0


def S(max_price=None, min_discount_pct=None, match_mode="either"):
    return NS(max_price=max_price, min_discount_pct=min_discount_pct, match_mode=match_mode)


def test_passes_price_modes():
    assert passes_price(150, None, S())  # no thresholds -> everything passes
    assert passes_price(99, None, S(max_price=100))
    assert not passes_price(101, None, S(max_price=100))
    assert not passes_price(None, None, S(max_price=100))
    # either: cheap enough OR discounted enough
    assert passes_price(130, 200, S(100, 30))
    assert passes_price(95, 100, S(100, 30))
    assert not passes_price(130, 150, S(100, 30))
    # both
    assert not passes_price(130, 200, S(100, 30, "both"))
    assert passes_price(90, 150, S(100, 30, "both"))


def R(kind, pattern, field="any"):
    return NS(kind=kind, field=field, pattern=pattern)


def test_rules_precedence():
    assert passes_rules("Hoka", "Clifton 9", [])
    rules = [R("include", "hoka", "brand"), R("include", "pegasus"), R("exclude", "trail")]
    assert passes_rules("Hoka", "Clifton 9", rules)
    assert passes_rules("Nike", "Pegasus 41", rules)
    assert not passes_rules("Brooks", "Ghost 16", rules)
    assert not passes_rules("Hoka", "Speedgoat 6 Trail", rules)  # exclude wins
    assert not passes_rules("Nike", "Pegasus Trail 5", rules)
    # brand-only rule shouldn't match on name text
    assert not passes_rules("Brooks", "Hoka-inspired", [R("include", "hoka", "brand")])


def test_parse_search():
    from app.deals import parse_search

    assert parse_search('EVO or "Adizero" or Rebel') == ([["evo"], ["adizero"], ["rebel"]], [])
    assert parse_search("Ghost 17, Rebel -spike") == ([["ghost", "17"], ["rebel"]], ["spike"])
    assert parse_search('"Fresh Foam" | -"track spike"') == ([["fresh foam"]], ["track spike"])
    assert parse_search("") == ([], [])
