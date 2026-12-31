"""Checks for the ordinance's twin and accessory building definitions."""
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.analyze import _twin_wall_share
from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, Outbuilding, check_lot
from alx_zoning_illegal_homes.mapper.lot_lines import classify
from alx_zoning_illegal_homes.mapper.rules import ZONES
from tests.helpers import MAIN

LOT = box(0, 0, 100, 120)
HOUSE = box(20, 30, 55, 65)


def test_twin_wall_share_uses_overlap_along_the_shorter_facing_wall():
    first = box(0, 0, 20, 20)
    assert _twin_wall_share(first, box(20.5, 10, 40, 30)) == pytest.approx(0.5)
    assert _twin_wall_share(first, box(20.5, 18, 40, 38)) == pytest.approx(0.1)
    assert _twin_wall_share(first, box(20.5, 20, 40, 40)) == pytest.approx(0)


def test_twin_wall_share_has_a_separate_result():
    facts = LotFacts(LOT, LOT.area, ZONES["RA"], "semi", [Home(HOUSE, height=18)],
                     classify(LOT, None, [MAIN], "MAIN"), all_buildings=[HOUSE],
                     twin_wall_share=0.4)
    findings = check_lot(facts)
    row = next(row for row in findings.results if row.rule == "twin_wall")
    assert row.status == "fails" and row.required == 0.5
    assert any(reason.kind == "home_type" for reason in findings.reasons)


def _accessory_results(home, outbuildings):
    outlines = [HOUSE, box(70, 70, 80, 80), box(70, 90, 80, 100)]
    facts = LotFacts(LOT, LOT.area, ZONES["R-8"], "single", [home],
                     classify(LOT, None, [MAIN], "MAIN"), all_buildings=outlines,
                     outbuildings=outbuildings)
    found = check_lot(facts)
    return {reason.kind for reason in found.reasons}, {row.rule: row for row in found.results}


def test_accessory_size_compares_the_garage_with_the_principal_building():
    home = Home(HOUSE, height=18, stories=1, gross_floor_area=900)
    kinds, rows = _accessory_results(home, [Outbuilding(1, 450, "garage or shed", 32)])
    assert rows["accessory_area"].status == "fails"
    assert rows["accessory_area"].required == 300
    assert rows["accessory_height"].status == "fails"
    assert {"height", "floor_area"} <= kinds


def test_accessory_height_remains_unchecked_if_one_building_lacks_data():
    home = Home(HOUSE, height=20, gross_floor_area=1500)
    _, rows = _accessory_results(home, [Outbuilding(1, 80, "garage or shed", 10),
                                      Outbuilding(2, 80, "garage or shed")])
    assert rows["accessory_height"].status == "not_checked"
    assert rows["accessory_area"].status == "passes"


def test_accessory_size_just_over_the_limit_is_too_close_to_call():
    home = Home(HOUSE, height=18, stories=1, gross_floor_area=900)
    outbuildings = [Outbuilding(1, 320, "garage or shed", 20)]
    facts = LotFacts(LOT, LOT.area, ZONES["R-8"], "single", [home],
                     classify(LOT, None, [MAIN], "MAIN"),
                     all_buildings=[HOUSE, box(70, 70, 80, 80)], outbuildings=outbuildings)
    found = check_lot(facts)
    rows = {row.rule: row for row in found.results}
    assert rows["accessory_area"].status == "close"
    assert rows["accessory_height"].status == "close"
    assert {reason.kind for reason in found.close_calls} >= {"floor_area", "height"}
    assert not {"floor_area", "height"} & {reason.kind for reason in found.reasons}


def test_a_scan_height_too_close_to_call_still_says_why():
    home = Home(HOUSE, height=18, stories=1, gross_floor_area=900)
    _, rows = _accessory_results(home, [Outbuilding(1, 80, "garage or shed", 20, True)])
    row = rows["accessory_height"]
    assert row.status == "close"
    assert "a little over the 15.0 ft limit" in row.explanation
    assert "too close to call" in row.explanation and "laser scan" in row.explanation


def test_a_pass_that_rests_on_another_sheds_scan_height_says_so():
    home = Home(HOUSE, height=20, stories=1, gross_floor_area=900)
    _, rows = _accessory_results(home, [Outbuilding(1, 80, "garage or shed", 12),
                                        Outbuilding(2, 80, "garage or shed", 8, True)])
    row = rows["accessory_height"]
    assert row.status == "passes" and row.buildings == [1]
    assert "at least one other garage or shed" in row.explanation
    assert "laser scan" in row.explanation


def test_a_failure_does_not_mention_another_sheds_scan_height():
    home = Home(HOUSE, height=18, stories=1, gross_floor_area=900)
    _, rows = _accessory_results(home, [Outbuilding(1, 80, "garage or shed", 32),
                                        Outbuilding(2, 80, "garage or shed", 8, True)])
    row = rows["accessory_height"]
    assert row.status == "fails" and "laser scan" not in (row.explanation or "")


@pytest.mark.parametrize("house_height,expected", [(6, "not_checked"), (12, "passes")])
def test_accessory_height_is_not_judged_against_an_impossibly_low_house(house_height, expected):
    home = Home(HOUSE, height=house_height, stories=1, gross_floor_area=900)
    kinds, rows = _accessory_results(home, [Outbuilding(1, 80, "garage or shed", 12, True)])
    row = rows["accessory_height"]
    assert row.status == expected and "height" not in kinds
    assert ("too low to be right" in row.explanation) == (expected == "not_checked")
