"""Rule checks on made-up lots where the right answer is obvious."""
import ast
import re
from pathlib import Path

import pytest
from shapely.geometry import box
from shapely.ops import unary_union

from alx_zoning_illegal_homes.mapper import checks
from alx_zoning_illegal_homes.mapper.checks import _keep_worst
from alx_zoning_illegal_homes.mapper.rule_results import WITHIN_ERROR, RuleResult
from alx_zoning_illegal_homes.mapper.rules import (
    ZONES, normalize_zone, planned_district_rules, rules_for)

from .helpers import MAIN, between_neighbors, check


@pytest.mark.parametrize("zone", [
    "CL", "CC", "CSL", "CG", "CD", "CDX", "OC", "OCM(50)", "OCM(100)", "OCH",
    "CRMU/L", "CRMU/M", "CRMU/H", "CRMU/X", "W-1",
])
@pytest.mark.parametrize("width,corner", [(25, False), (30, False), (40, True)])
def test_townhouse_side_yard_only_applies_to_wide_interior_end_lots(zone, width, corner):
    from shapely.geometry import LineString
    lot = box(0, 0, width, 100)
    home = box(2, 20, width, 60)
    east = box(width, 0, width + 60, 100)
    side = [("SIDE", LineString([(-25, -100), (-25, 150)]))] if corner else []
    _, findings = check(lot, home, zone, home_type="townhouse",
                        neighbors=east if corner else between_neighbors(lot),
                        attached=box(width, 20, width + 20, 60), streets=side)
    assert findings.measurements["position"] == ("corner" if corner else "end")
    statuses = {row.status for row in findings.results
                if row.rule in ("yard:left", "yard:right")}
    needs_side_yard = not corner and (width > 25 or zone == "CD")
    assert statuses == ({"fails", "not_required"} if needs_side_yard else {"not_required"})


@pytest.mark.parametrize("zone,corner,required,status", [
    ("RM", False, None, "no_rule"),
    ("RM", True, None, "no_rule"),
    ("W-1", False, 26, "fails"),
    ("W-1", True, 26, "fails"),
])
def test_townhouse_width_and_frontage_for_end_lots(zone, corner, required, status):
    from shapely.geometry import LineString
    lot = box(0, 0, 20, 100)
    east = box(20, 0, 80, 100)
    side = [("SIDE", LineString([(-25, -100), (-25, 150)]))] if corner else []
    _, findings = check(lot, box(3, 20, 20, 60), zone, home_type="townhouse",
                        neighbors=east if corner else between_neighbors(lot),
                        attached=box(20, 20, 40, 60), streets=side)
    assert findings.measurements["position"] == ("corner" if corner else "end")
    rows = _rows(findings)
    for rule in ("frontage", "width"):
        assert rows[rule].required == required
        assert rows[rule].status == status


@pytest.mark.parametrize("zone", ["RM", "RB"])
@pytest.mark.parametrize("width,expected", [(26.25, "passes"), (26.3, "fails"),
                                            (36.75, "passes"), (36.8, "fails")])
def test_counted_side_yards_use_width_margin_at_each_threshold(zone, width, expected):
    lot = box(0, 0, width, 100)
    # Just above 25 ft there are no usable side yards, and just above 35 ft
    # there is only one. Either lot falls short without the width margin.
    left = 5 if width > 35 else 1
    _, findings = check(lot, box(left, 20, width - 1, 50), zone,
                        neighbors=between_neighbors(lot), rules=rules_for(zone, True), historic=True)
    rows = [row for row in findings.results if row.rule in ("yard:left", "yard:right")]
    assert any(row.status == "fails" for row in rows) == (expected == "fails")
    assert all("5% margin" in row.explanation for row in rows)


def test_w1_tapered_house_lot_width_is_measured_inland():
    from shapely.geometry import Polygon
    lot = Polygon([(0, 0), (52, 0), (46, 20), (46, 150), (6, 150), (6, 20)])
    _, findings = check(lot, box(10, 20, 40, 80), "W-1", neighbors=between_neighbors(lot))
    rows = {row.rule: row for row in findings.results}
    assert rows["frontage"].measured >= 52
    assert rows["width"].measured == pytest.approx(40)


@pytest.mark.parametrize("historic", [False, True])
def test_rb_older_apartments_require_50_feet_at_street_and_building(historic):
    lot = box(0, 0, 40, 120)
    _, findings = check(lot, box(8, 20, 32, 75), "RB", home_type="multi",
                        units=3, year_built=1950, historic=historic,
                        rules=rules_for("RB", historic), neighbors=between_neighbors(lot))
    rows = {row.rule: row for row in findings.results}
    for rule in ("frontage", "width"):
        assert rows[rule].status == "fails"
        assert rows[rule].required == 50


def test_roomy_house_passes_everything():
    lot = box(0, 0, 80, 120)  # 9,600 sq ft in R-8
    kinds, _ = check(lot, box(20, 35, 60, 75), "R-8",
                     neighbors=between_neighbors(lot), floor_area=3000)
    assert kinds == set()


@pytest.mark.parametrize("zone,note", [
    ("CR", "regional commercial uses"),
    ("NR", "four homes above or behind shops"),
    ("POS", "public open space"),
    ("WPR", "waterfront parks"),
])
def test_zones_without_ordinary_home_uses_flag_houses(zone, note):
    kinds, findings = check(box(0, 0, 80, 120), box(20, 30, 60, 80), zone)
    assert "home_type" in kinds
    row = _rows(findings)["home_type"]
    assert row.status == "fails"
    assert note in row.explanation


def test_small_narrow_lot_is_flagged():
    lot = box(0, 0, 40, 100)  # 4,000 sq ft, 40 ft wide in R-8
    kinds, _ = check(lot, box(10, 35, 30, 65), "R-8",
                     neighbors=between_neighbors(lot))
    assert {"lot_size", "lot_width"} <= kinds
    assert "yards" not in kinds


def test_house_near_side_line_is_flagged():
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(3, 35, 43, 75), "R-8",
                            neighbors=between_neighbors(lot))
    assert kinds == {"yards"}
    assert "Side yard" in findings.reasons[0].text


@pytest.mark.parametrize("zone", ["CD", "CL"])
@pytest.mark.parametrize("side,home", [
    ("left", box(0, 35, 40, 75)),
    ("rear", box(10, 80, 50, 120)),
])
def test_historic_home_on_lot_line_is_checked(zone, side, home):
    lot = box(0, 0, 60, 120)
    _, findings = check(lot, home, zone, neighbors=between_neighbors(lot), historic=True)
    yard = next(row for row in findings.results if row.rule == f"yard:{side}")
    assert yard.status == "fails"
    assert yard.measured == 0


def test_tall_house_needs_a_deeper_side_yard():
    lot = box(0, 0, 80, 120)
    home = box(11, 35, 51, 75)  # 11 ft side yard: fine at 20 ft tall
    assert check(lot, home, "R-8", neighbors=between_neighbors(lot))[0] == set()
    kinds, findings = check(lot, home, "R-8", neighbors=between_neighbors(lot),
                            height=34)
    assert "yards" in kinds
    assert "height" in findings.reasons[0].text


def test_house_near_rear_line_is_flagged():
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(20, 80, 60, 116), "R-8",
                            neighbors=between_neighbors(lot))
    assert kinds == {"yards"}
    assert "Rear yard" in findings.reasons[0].text


def _rear_row(findings):
    return next(row for row in findings.results if row.rule == "yard:rear")


def test_low_rear_extension_is_judged_by_its_own_height():
    # Rear lot line at y=120. The 30 ft main block is 40 ft from it; the
    # 14 ft extension is 15 ft from it. Each part clears its own setback
    # ratio, though 15 ft is too little for the full 30 ft height.
    lot = box(0, 0, 80, 120)
    sections = [(box(20, 35, 60, 80), 30.0), (box(20, 80, 60, 105), 14.0)]
    home = box(20, 35, 60, 105)
    kinds, _ = check(lot, home, "R-8", neighbors=between_neighbors(lot), height=30)
    assert "yards" in kinds   # without sections the whole home is 30 ft tall
    kinds, findings = check(lot, home, "R-8", neighbors=between_neighbors(lot),
                            height=30, sections=sections)
    assert kinds == set()
    assert _rear_row(findings).status == "passes"


def test_tall_part_is_measured_from_where_it_stands():
    # The 30 ft main block is 20 ft from the rear line and needs about 25.5 ft.
    # The 10 ft extension behind it is 10 ft away, which is enough for it.
    lot = box(0, 0, 80, 120)
    sections = [(box(20, 35, 60, 100), 30.0), (box(20, 100, 60, 110), 10.0)]
    kinds, findings = check(lot, box(20, 35, 60, 110), "R-8",
                            neighbors=between_neighbors(lot), height=30,
                            sections=sections)
    assert kinds == {"yards"}
    row = _rear_row(findings)
    assert row.status == "fails"
    assert row.measured == pytest.approx(20)
    assert row.required == pytest.approx(25.5)
    assert "part" in findings.reasons[0].text


def test_fixed_minimum_counts_the_closest_part():
    # A low extension 5 ft from the rear line breaks the 8 ft minimum.
    lot = box(0, 0, 80, 120)
    sections = [(box(20, 35, 60, 80), 30.0), (box(20, 80, 60, 115), 8.0)]
    kinds, findings = check(lot, box(20, 35, 60, 115), "R-8",
                            neighbors=between_neighbors(lot), height=30,
                            sections=sections)
    assert kinds == {"yards"}
    row = _rear_row(findings)
    assert row.measured == pytest.approx(5) and row.required == 8


def test_flat_roofed_apartment_side_yard_uses_its_full_height():
    # RA asks an apartment building for 1 ft of side yard per 2 ft of height.
    # At 60 ft tall it needs 30 ft; this one is 26 ft from its side line.
    lot = box(0, 0, 200, 200)
    home = box(26, 35, 174, 120)
    kinds, findings = check(lot, home, "RA", home_type="multi",
                            neighbors=between_neighbors(lot), height=60)
    assert "yards" in kinds
    left = next(row for row in findings.results if row.rule == "yard:left")
    assert left.status == "fails" and left.required == pytest.approx(30)


def test_rear_yard_counts_a_flat_roof_at_the_top_and_a_pitched_one_halfway():
    # R-8 asks for 1 ft of rear yard per foot of height. The home is 30 ft
    # to its peak and 27 ft from the rear line. With three stories the
    # roof is flat and needs 30 ft; with two it is a pitched roof, measured
    # halfway between eaves at about 22 ft and the peak: 26 ft.
    lot = box(0, 0, 80, 120)
    home = box(20, 35, 60, 93)
    kinds, findings = check(lot, home, "R-8", neighbors=between_neighbors(lot),
                            height=30, stories=3)
    assert kinds == {"yards"}
    assert _rear_row(findings).required == pytest.approx(30)
    kinds, findings = check(lot, home, "R-8", neighbors=between_neighbors(lot),
                            height=30, stories=2)
    assert kinds == set()
    assert _rear_row(findings).required == pytest.approx(26)


def test_oversized_house_breaks_floor_area_limit():
    lot = box(0, 0, 80, 120)
    kinds, _ = check(lot, box(20, 35, 60, 75), "R-8",
                     neighbors=between_neighbors(lot), floor_area=5000)
    assert kinds == {"floor_area"}


def test_townhouse_is_not_allowed_in_a_house_zone():
    lot = box(0, 0, 80, 120)
    kinds, _ = check(lot, box(20, 35, 60, 75), "R-8", home_type="townhouse",
                     neighbors=between_neighbors(lot))
    assert "home_type" in kinds


def test_historical_rc_bulk_limits_do_not_generate_current_far_failures():
    lot, home = box(0, 0, 100, 100), box(10, 10, 90, 90)
    kinds, findings = check(lot, home, "RC", year_built=1980, floor_area=15000)
    row = next(r for r in findings.results if r.rule == "floor_area")
    assert row.status == "not_checked" and row.required is None
    assert "floor_area" not in kinds


def _home_type_row(findings):
    return next(row for row in findings.results if row.rule == "home_type")


@pytest.mark.parametrize("historic", [False, True])
def test_older_apartments_pass_in_rb(historic):
    lot = box(0, 0, 100, 150)
    home = box(20, 35, 80, 100)
    rules = rules_for("RB", historic)
    kinds, findings = check(lot, home, "RB", home_type="multi", units=8,
                            year_built=1950, rules=rules, historic=historic)
    assert "home_type" not in kinds
    row = _home_type_row(findings)
    assert row.status == "passes"
    assert "1950" in row.explanation and "zoned RB by 1973" in row.explanation
    kinds, _ = check(lot, home, "RB", home_type="multi", units=8, year_built=1978,
                     rules=rules)
    assert "home_type" in kinds
    kinds, _ = check(lot, home, "RB", home_type="multi", units=8, rules=rules)
    assert "home_type" in kinds


@pytest.mark.parametrize("zone", ["RC", "RCX"])
def test_older_houses_pass_in_rc_and_rcx(zone):
    lot = box(0, 0, 40, 100)
    home = box(0, 20, 30, 60)
    kinds, findings = check(lot, home, zone, home_type="semi", year_built=1985,
                            attached=box(-30, 20, 0, 60))
    assert "home_type" not in kinds
    row = _home_type_row(findings)
    assert row.status == "passes" and "deemed to be in compliance" in row.explanation
    lot_size = next(row for row in findings.results if row.rule == "lot_area")
    assert lot_size.status == "not_checked"
    assert "rebuilt under the limits in force when it was built" in lot_size.explanation
    kinds, findings = check(lot, home, zone, home_type="semi", year_built=1999,
                            attached=box(-30, 20, 0, 60))
    assert "home_type" in kinds
    lot_size = next(row for row in findings.results if row.rule == "lot_area")
    assert "rebuilt" not in lot_size.explanation


def test_shared_walls_are_not_missing_side_yards():
    # A 20 ft wide townhouse filling its lot width, neighbors attached.
    lot = box(0, 0, 20, 110)
    home = box(0, 15, 20, 55)
    attached = unary_union([box(-20, 15, 0, 55), box(20, 15, 40, 55)])
    kinds, findings = check(lot, home, "RB", home_type="townhouse",
                            neighbors=between_neighbors(lot), attached=attached)
    assert kinds == set()
    assert findings.measurements["position"] == "interior"


@pytest.mark.parametrize("both_sides", [True, False])
def test_townhouse_uses_building_walls_when_parcel_lines_miss_them(both_sides):
    lot = box(0, 0, 30, 110)
    home = box(4, 15, 26, 55)
    left = box(-15, 15, 4, 55)
    right = box(26, 15, 45, 55)
    attached = unary_union([left, right]) if both_sides else left
    _, findings = check(lot, home, "RA", home_type="townhouse",
                        neighbors=between_neighbors(lot), attached=attached)
    rows = {row.rule: row for row in findings.results}
    assert findings.measurements["position"] == ("interior" if both_sides else "end")
    assert rows["yard:left"].status == "not_required"
    assert rows["yard:right"].status == ("not_required" if both_sides else "fails")


def test_townhouse_position_is_unknown_without_a_detected_shared_wall():
    lot = box(0, 0, 30, 110)
    # A neighbor reaching one point on the house is insufficient evidence.
    home = box(4, 15, 26, 55)
    attached = box(-15, 0, 4, 15)
    _, findings = check(lot, home, "RA", home_type="townhouse",
                        neighbors=between_neighbors(lot), attached=attached)
    assert findings.measurements["position"] == "unknown"
    sides = [row for row in findings.results if row.rule in ("yard:left", "yard:right")]
    assert all(row.status == "not_checked" for row in sides)


def test_townhouse_row_on_one_lot_still_checks_its_side_yards():
    # A whole 3-home row on one lot: 8 ft from the left lot line, 2 ft from the right.
    lot = box(0, 0, 60, 110)
    row = box(8, 15, 58, 55)
    _, findings = check(lot, row, "RA", home_type="townhouse", units=3,
                        neighbors=between_neighbors(lot))
    rows = {row.rule: row for row in findings.results}
    assert findings.measurements["position"] == "interior"
    assert rows["yard:left"].status == "passes"
    assert rows["yard:right"].status == "fails"


def test_end_townhouse_needs_a_wider_lot():
    lot = box(0, 0, 20, 110)
    home = box(0, 15, 12, 55)
    attached = box(-20, 15, 0, 55)
    kinds, findings = check(lot, home, "RS", home_type="townhouse",
                            neighbors=between_neighbors(lot), attached=attached)
    assert findings.measurements["position"] == "end"
    assert "lot_width" in kinds


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("zone,width", [("RS", 26), ("RT", 45)])
def test_back_to_back_end_townhouse_keeps_end_width_and_side_yard(side, zone, width):
    lot = box(0, 0, 22, 90)
    if side == "left":
        home = box(3, 20, 22, 90)
        side_neighbor = box(22, 20, 44, 90)
    else:
        home = box(0, 20, 19, 90)
        side_neighbor = box(-22, 20, 0, 90)
    attached = unary_union([side_neighbor, box(0, 90, 22, 140)])
    kinds, findings = check(lot, home, zone, home_type="townhouse",
                            neighbors=between_neighbors(lot), attached=attached)
    rows = _rows(findings)
    assert findings.measurements["position"] == "end"
    assert "lot_width" in kinds and rows["width"].required == width
    assert rows[f"yard:{side}"].status == "fails"
    assert rows["yard:rear"].status == "not_required"


def test_home_drawn_on_the_lot_line_is_not_judged():
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(0.1, 35, 40, 75), "R-8",
                            neighbors=between_neighbors(lot))
    assert kinds == set()
    assert any("mapping error" in note for note in findings.notes)


def test_zone_labels_from_the_parcel_layer():
    assert normalize_zone("R 8") == "R-8"
    assert normalize_zone("R 2-5") == "R-2-5"
    assert normalize_zone("RB") == "RB"
    assert normalize_zone("RB/R-8") is None
    assert normalize_zone("CDD#9") is None
    assert normalize_zone(None) is None


def test_historic_district_loosens_rb_floor_area_for_houses_only():
    assert rules_for("RB", False).max_floor_area_ratio == 0.75
    historic = rules_for("RB", True)
    assert historic.floor_area_ratio_for("townhouse", historic=True) == 1.50
    assert historic.floor_area_ratio_for("multi", historic=True) == 0.75


def test_king_street_retail_zone_allows_only_apartments():
    lot = box(0, 0, 40, 100)
    kinds, _ = check(lot, box(0, 0, 40, 80), "KR", home_type="townhouse")
    assert "home_type" in kinds
    kinds, _ = check(lot, box(0, 0, 40, 80), "KR", home_type="multi", units=8,
                     floor_area=6000)
    assert "home_type" not in kinds


@pytest.mark.parametrize("ratio", [1.61, 1.48])
def test_eastern_kr_residential_records_use_the_residential_far(ratio):
    from alx_zoning_illegal_homes.mapper.rules import king_street_retail_rules
    lot = box(0, 0, 40, 100)
    for residential, expected in [(True, True), (False, False)]:
        rules = king_street_retail_rules(True, residential_only=residential)
        kinds, _ = check(lot, box(0, 0, 40, 80), "KR", home_type="multi", rules=rules,
                         floor_area=lot.area * ratio)
        assert ("floor_area" in kinds) == expected


def test_king_street_retail_floor_space_is_stricter_east_of_peyton():
    from alx_zoning_illegal_homes.mapper.rules import king_street_retail_rules
    lot = box(0, 0, 40, 100)  # 4,000 sq ft
    home = box(0, 0, 40, 80)
    # 7,200 sq ft of floor space is a ratio of 1.8: under 2.0, well over 1.5.
    kinds, _ = check(lot, home, "KR", home_type="multi", units=8, floor_area=7200,
                     rules=king_street_retail_rules(False))
    assert "floor_area" not in kinds
    kinds, _ = check(lot, home, "KR", home_type="multi", units=8, floor_area=7200,
                     rules=king_street_retail_rules(True))
    assert "floor_area" in kinds


def test_king_street_retail_floor_space_row_explains_the_shops():
    lot = box(0, 0, 40, 100)
    _, findings = check(lot, box(0, 0, 40, 80), "KR", home_type="multi", units=8,
                        floor_area=6000)
    row = next(r for r in findings.results if r.rule == "floor_area")
    assert "shops below included" in row.about


def test_rt_townhouse_needs_no_street_frontage():
    # 23 ft wide where width is measured (6 ft back), but only 15 ft on the
    # street: the lot narrows to a 15 ft stem at the front.
    from shapely.geometry import Polygon
    lot = Polygon([(4, 0), (19, 0), (19, 3), (23, 3), (23, 140), (0, 140), (0, 3), (4, 3)])
    kinds, findings = check(lot, box(1, 20, 22, 60), "RT", home_type="townhouse",
                            neighbors=between_neighbors(lot), floor_area=500)
    rows = {row.rule: row for row in findings.results}
    assert rows["frontage"].status == "no_rule"
    assert rows["width"].status == "passes"
    assert "lot_width" not in kinds


def test_ra_townhouse_frontage_still_follows_width():
    lot = box(0, 0, 14, 140)
    kinds, findings = check(lot, box(0, 20, 14, 60), "RA", home_type="townhouse",
                            neighbors=between_neighbors(lot))
    rows = {row.rule: row for row in findings.results}
    # The rule for older lots excuses the shortfall, but the row still shows it.
    assert rows["frontage"].required == 18 and rows["frontage"].status == "older_lot"


@pytest.mark.parametrize("zone", ["CRMU/M", "W-1"])
def test_mixed_use_house_on_a_small_lot_is_flagged(zone):
    lot = box(0, 0, 40, 100)  # 4,000 sq ft, 40 ft wide: under 5,000 and 50
    kinds, _ = check(lot, box(10, 35, 30, 65), zone, neighbors=between_neighbors(lot))
    assert {"lot_size", "lot_width"} <= kinds


@pytest.mark.parametrize("zone", ["CRMU/L", "CRMU/H", "CRMU/X"])
def test_mixed_use_house_on_a_small_older_lot_is_excused(zone):
    lot = box(0, 0, 40, 100)
    kinds, findings = check(lot, box(10, 35, 30, 65), zone, neighbors=between_neighbors(lot))
    assert not {"lot_size", "lot_width"} & kinds
    rows = {row.rule: row for row in findings.results}
    assert rows["lot_area"].status == rows["width"].status == "older_lot"


@pytest.mark.parametrize("zone", ["CRMU/L", "CRMU/X", "W-1"])
def test_mixed_use_house_rear_yard_grows_with_height(zone):
    lot = box(0, 0, 80, 120)
    home = box(20, 35, 60, 100)   # 20 ft from the rear line
    assert "yards" not in check(lot, home, zone, neighbors=between_neighbors(lot),
                                height=20)[0]
    kinds, findings = check(lot, home, zone, neighbors=between_neighbors(lot), height=34)
    assert "yards" in kinds and "Rear" in findings.reasons[0].text


def test_crmu_townhouse_has_yards_but_no_lot_size():
    lot = box(0, 0, 20, 100)
    kinds, findings = check(lot, box(0, 20, 20, 95), "CRMU/L", home_type="townhouse",
                            neighbors=between_neighbors(lot))
    rows = {row.rule: row for row in findings.results}
    assert rows["lot_area"].status == "no_rule"
    assert rows["yard:rear"].status == "fails"


def test_duke_street_fallback_floor_space_depends_on_the_metro():
    from alx_zoning_illegal_homes.mapper.rules import (duke_street_floor_area,
                                                       planned_district_rules)
    _, _, near = planned_district_rules("CDD#1", changes=duke_street_floor_area(True))
    _, _, far = planned_district_rules("CDD#1", changes=duke_street_floor_area(False))
    assert near.max_floor_area_ratio == 1.25 and far.max_floor_area_ratio == 1.0
    assert far.max_height["townhouse"] == 77


def test_route_1_properties_fallback_by_street():
    from alx_zoning_illegal_homes.mapper.rules import (planned_district_rules,
                                                       route_1_properties_fallback)
    assert route_1_properties_fallback(True, 50)[0] == "RB"
    zone, changes = route_1_properties_fallback(False, 80)
    _, _, rules = planned_district_rules("CDD#7", zone=zone, changes=changes)
    assert rules.name == "RC" and rules.max_height["multi"] == 45
    assert route_1_properties_fallback(False, 400) == ("OC", {})


def test_potomac_yard_fallback_by_area():
    from alx_zoning_illegal_homes.mapper.rules import (planned_district_rules,
                                                       potomac_yard_fallback)
    # East of the tracks: RB south of the Monroe Avenue bridge, CRMU-L north of it.
    assert potomac_yard_fallback(-77.0465, 38.8200, None) == ("RB", {})
    zone, changes = potomac_yard_fallback(-77.0455, 38.8280, None)
    _, _, rules = planned_district_rules("CDD#10", zone=zone, changes=changes)
    assert rules.name == "CRMU-L" and "townhouse" in rules.allowed
    assert not rules.max_height
    assert rules.label == "CRMU-L zone rules for the Piggyback Yard and Slaters Lane"
    # West of the tracks: CSL along Route 1, industrial on the rest.
    assert potomac_yard_fallback(-77.0495, 38.8260, 100) == ("CSL", {})
    assert potomac_yard_fallback(-77.0485, 38.8260, 600) == ("I", {})


def test_crmu_l_townhouse_east_of_the_tracks_gets_no_unplaced_height_cap():
    from alx_zoning_illegal_homes.mapper.rules import (planned_district_rules,
                                                       potomac_yard_fallback)
    zone, changes = potomac_yard_fallback(-77.0455, 38.8280, None)
    _, _, rules = planned_district_rules("CDD#10", zone=zone, changes=changes)
    lot = box(0, 0, 20, 100)
    home = box(0, 20, 20, 75)
    kinds, _ = check(lot, home, "CRMU/L", home_type="townhouse", rules=rules,
                     neighbors=between_neighbors(lot), height=45)
    assert "home_type" not in kinds and "height" not in kinds
    # The Piggyback Yard's 50 ft cap can't be placed, so a taller townhouse isn't flagged for it.
    kinds, findings = check(lot, home, "CRMU/L", home_type="townhouse", rules=rules,
                            neighbors=between_neighbors(lot), height=66, stories=6)
    assert "height" not in kinds
    height = next(r for r in findings.results if r.rule == "height")
    assert "Potomac Yard/Potomac Greens Small Area Plan" in height.explanation


def test_triangle_sites_fallback_allows_no_houses():
    from alx_zoning_illegal_homes.mapper.rules import planned_district_rules
    _, _, rules = planned_district_rules("CDD#13")
    assert rules.allowed == frozenset({"multi"})
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(20, 35, 60, 75), "CL", home_type="townhouse",
                            rules=rules)
    assert "home_type" in kinds
    assert "Triangle Sites" in findings.reasons[0].text


def test_braddock_gateway_fallback_near_first_and_fayette():
    from alx_zoning_illegal_homes.mapper.rules import (braddock_gateway_fallback,
                                                       planned_district_rules)
    zone, changes = braddock_gateway_fallback(100)
    _, _, rules = planned_district_rules("CDD#15", zone=zone, changes=changes)
    assert rules.name == "CRMU-H" and rules.max_floor_area_ratio == 1.25
    _, _, rules = planned_district_rules("CDD#15", changes=braddock_gateway_fallback(600)[1])
    assert rules.name == "OCM(50)" and rules.max_floor_area_ratio == 1.50


@pytest.mark.parametrize("zone", ["OCM(100)", "OCH"])
def test_homes_near_eisenhower_avenue_need_a_special_permit(zone):
    lot = box(0, 0, 80, 120)
    home = box(20, 35, 60, 75)
    kinds, _ = check(lot, home, zone, neighbors=between_neighbors(lot))
    assert "home_type" not in kinds
    kinds, findings = check(lot, home, zone, neighbors=between_neighbors(lot),
                            near_eisenhower=True)
    assert "home_type" in kinds
    assert "would need a special permit from City Council" in findings.reasons[0].text
    assert _home_type_row(findings).status == "fails"
    # The rule is only in these two office zones.
    assert "home_type" not in check(lot, home, "OCM(50)", neighbors=between_neighbors(lot),
                                    near_eisenhower=True)[0]


def test_older_och_homes_near_eisenhower_get_a_note():
    lot = box(0, 0, 80, 120)
    home = box(20, 35, 60, 75)
    kinds, findings = check(lot, home, "OCH", neighbors=between_neighbors(lot),
                            near_eisenhower=True, year_built=1999)
    assert "home_type" in kinds
    assert any("November 9, 1999" in note and "may" in note for note in findings.notes)
    assert "1999" in _home_type_row(findings).explanation
    _, findings = check(lot, home, "OCH", neighbors=between_neighbors(lot),
                        near_eisenhower=True, year_built=2000)
    assert not findings.notes
    # OCM(100) has no such exception.
    _, findings = check(lot, home, "OCM(100)", neighbors=between_neighbors(lot),
                        near_eisenhower=True, year_built=1950)
    assert not findings.notes


def test_south_carlyle_fallback_keeps_the_eisenhower_rule():
    from alx_zoning_illegal_homes.mapper.rules import planned_district_rules
    _, plan, fallback = planned_district_rules("CDD#11")
    lot = box(0, 0, 80, 120)
    home = box(20, 35, 60, 75)
    assert "home_type" in check(lot, home, "OCM(100)", rules=fallback,
                                near_eisenhower=True)[0]
    assert "home_type" not in check(lot, home, "OCM(100)", rules=plan,
                                    near_eisenhower=True)[0]


def test_och_floor_space_depends_on_metro_and_historic_district():
    from alx_zoning_illegal_homes.mapper.rules import office_high_rules
    far, near = office_high_rules(False), office_high_rules(True)
    assert far.floor_area_ratio_for("multi", False) == 1.25
    assert far.floor_area_ratio_for("townhouse", True) == 1.50
    assert far.floor_area_ratio_for("multi", True) == 1.25
    assert near.floor_area_ratio_for("multi", False) == 2.0
    assert near.floor_area_ratio_for("townhouse", True) == 2.0
    lot = box(0, 0, 80, 120)  # 9,600 sq ft
    home = box(20, 35, 60, 75)
    # 15,000 sq ft of floor space is a ratio of about 1.56: under 2.0, over 1.25.
    assert "floor_area" in check(lot, home, "OCH", rules=far, floor_area=15000,
                                 neighbors=between_neighbors(lot))[0]
    assert "floor_area" not in check(lot, home, "OCH", rules=near, floor_area=15000,
                                     neighbors=between_neighbors(lot))[0]


def test_every_home_type_has_a_name():
    from alx_zoning_illegal_homes.mapper.rules import ALL_TYPES, HOME_TYPE_NAMES
    assert set(HOME_TYPE_NAMES) == ALL_TYPES


def test_zones_that_allow_twin_halves_allow_whole_two_unit_houses():
    from alx_zoning_illegal_homes.mapper.rules import RB_HISTORIC, ZONES
    for rules in [*ZONES.values(), RB_HISTORIC]:
        for table in ("allowed", "allowed_if_built_before", "lot_area", "lot_width",
                      "frontage", "side_yard", "max_height"):
            kinds = getattr(rules, table)
            assert ("semi" in kinds) == ("two_unit" in kinds), (rules.name, table)


@pytest.mark.parametrize("zone, area, frontage", [
    ("R-8", 8000, 40), ("R-2-5", 5000, 40), ("RA", 3960, 50), ("RB", 3960, 50),
    ("RM", 2904, 50), ("CD", 1452, 50), ("CL", 5000, 50), ("OCM(50)", 5000, 50),
    ("CRMU/L", 5000, 50), ("CRMU/X", 5000, 50), ("W-1", 5000, 50),
])
def test_two_unit_house_needs_room_for_the_whole_house(zone, area, frontage):
    from alx_zoning_illegal_homes.mapper.rules import ZONES
    rules = ZONES[zone]
    assert rules.lot_area["two_unit"] == area
    assert rules.frontage["two_unit"] == frontage


def test_two_unit_house_on_a_twin_halfs_lot_is_too_small():
    # 40 by 75 ft: 3,000 sq ft, enough for half of a twin in the RB zone
    # (1,980) but not for both halves (3,960).
    lot = box(0, 0, 40, 75)
    halves = [box(8, 20, 20, 50), box(20, 20, 32, 50)]
    kinds, findings = check(lot, halves[0], "RB", home_type="semi",
                            neighbors=between_neighbors(lot), attached=box(-12, 20, 0, 50))
    assert "lot_size" not in kinds
    kinds, findings = check(lot, halves[0], "RB", home_type="two_unit", units=2,
                            neighbors=between_neighbors(lot), all_buildings=halves)
    # The RB zone's rule for older lots excuses it, but the rows keep the
    # whole house's minimums.
    assert not {"lot_size", "lot_width"} & kinds
    rows = {row.rule: row for row in findings.results}
    assert rows["lot_area"].required == 3960 and rows["lot_area"].status == "older_lot"
    assert rows["frontage"].required == 50 and rows["frontage"].status == "older_lot"
    assert rows["lot_area"].name == "Lot size" and "whole two-unit house" in rows["lot_area"].about
    # R-2-5 has no such rule, so there the reasons spell out the whole house.
    kinds, findings = check(lot, halves[0], "R-2-5", home_type="two_unit", units=2,
                            neighbors=between_neighbors(lot), all_buildings=halves)
    assert {"lot_size", "lot_width"} <= kinds
    text = " ".join(r.text for r in findings.reasons)
    assert "requires 5,000 sq ft for a two-unit house" in text
    assert "Lot is too narrow" in text
    assert _rows(findings)["frontage"].status == "passes"
    assert _rows(findings)["frontage"].required == 40


@pytest.mark.parametrize("home_type,units", [("semi", 1), ("two_unit", 2)])
def test_rm_twins_have_frontage_but_no_width_minimum(home_type, units):
    lot = box(0, 0, 45, 100)
    _, findings = check(lot, box(8, 15, 32, 60), "RM", home_type=home_type, units=units,
                        neighbors=between_neighbors(lot))
    rows = _rows(findings)
    assert rows["width"].status == "no_rule"
    assert rows["frontage"].required == 25 * units


def test_cd_split_twin_half_gets_half_the_whole_twins_lot_area():
    lot = box(0, 0, 26, 40)
    _, findings = check(lot, box(0, 0, 16, 20), "CD", home_type="semi",
                        neighbors=between_neighbors(lot))
    row = _rows(findings)["lot_area"]
    assert row.status == "passes"
    assert row.required == 726


def test_older_two_unit_house_passes_in_rc():
    lot = box(0, 0, 60, 100)
    _, findings = check(lot, box(10, 20, 50, 60), "RC", home_type="two_unit", units=2,
                        year_built=1950)
    assert _home_type_row(findings).status == "passes"


@pytest.mark.parametrize("zone, allowed", [
    ("R-20", False), ("R-12", False), ("R-8", False), ("R-5", False), ("R-2-5", True),
    ("RA", True), ("RB", True), ("RM", True), ("CD", True), ("CL", True),
    ("OCM(50)", True), ("CRMU/L", True), ("W-1", True),
])
def test_which_zones_let_twin_halves_have_lots_of_their_own(zone, allowed):
    from alx_zoning_illegal_homes.mapper.rules import ZONES
    assert ZONES[zone].split_twin_lots_allowed is allowed


# Half of a twin on a 30 ft lot of its own, its other half attached to the
# west, with a roomy yard on the east.
TWIN_HALF_LOT = box(0, 0, 30, 200)
TWIN_HALF = box(0, 30, 18, 70)
OTHER_HALF = box(-18, 30, 0, 70)


def test_point_contact_is_not_a_split_twin_wall():
    _, findings = check(TWIN_HALF_LOT, box(2, 15, 30, 55), "R-5", home_type="semi",
                        neighbors=between_neighbors(TWIN_HALF_LOT), attached=box(30, 55, 55, 88))
    assert all("lot line through the building" not in r.text for r in findings.reasons)


def _twin_half(zone, home_type="semi"):
    return check(TWIN_HALF_LOT, TWIN_HALF, zone, home_type=home_type,
                 neighbors=between_neighbors(TWIN_HALF_LOT), attached=OTHER_HALF)


def test_twin_half_on_its_own_lot_has_no_side_yard_at_the_shared_wall_in_r5():
    kinds, findings = _twin_half("R-5")
    assert "yards" in kinds
    text = " ".join(r.text for r in findings.reasons)
    assert ("In the R-5 zone the two halves of a twin house must share one lot; "
            "this half has a lot line through the building.") in text
    left = next(r for r in findings.results if r.rule == "yard:left")
    assert left.status == "fails" and left.measured == 0 and left.required == 7
    assert "at least 7.0 ft" in left.explanation
    # Drawn along the stretch of lot line that runs beside the shared wall.
    x0, y0, x1, y1 = left.shapes["strip"].bounds
    assert (x0, x1) == pytest.approx((0, 7)) and y0 < 30 and y1 > 70
    right = next(r for r in findings.results if r.rule == "yard:right")
    assert right.status == "passes"


def test_twin_half_on_its_own_lot_is_fine_at_the_shared_wall_in_r2_5():
    kinds, findings = _twin_half("R-2-5")
    assert "yards" not in kinds
    left = next(r for r in findings.results if r.rule == "yard:left")
    assert left.status == "not_required" and "shares a wall" in left.explanation


def test_whole_two_unit_house_in_r5_needs_no_extra_side_yard():
    lot = box(0, 0, 60, 200)
    halves = [box(12, 30, 30, 70), box(30, 30, 48, 70)]
    kinds, findings = check(lot, unary_union(halves), "R-5", home_type="two_unit",
                            units=2, neighbors=between_neighbors(lot),
                            all_buildings=halves)
    assert "yards" not in kinds


def _rows(findings):
    return {row.rule: row for row in findings.results}


def test_older_undersized_lot_may_hold_a_house():
    lot = box(0, 0, 30, 60)  # 1,800 sq ft and 30 ft wide in RB: under 1,980 and 50
    kinds, findings = check(lot, box(8, 20, 22, 45), "RB",
                            neighbors=between_neighbors(lot), floor_area=1000)
    assert not {"lot_size", "lot_width"} & kinds
    rows = _rows(findings)
    for rule in ("lot_area", "width", "frontage"):
        assert rows[rule].status == "older_lot"
        assert "December 16, 2023" in rows[rule].explanation
    assert rows["lot_area"].measured == 1800 and rows["lot_area"].required == 1980
    assert "about 1,800 sq ft; the RB zone asks 1,980 sq ft" in rows["lot_area"].explanation
    assert any("may still hold a house" in note for note in findings.notes)


def test_marginal_older_lot_fails_only_above_both_floor_space_caps():
    # 1,950 sq ft in RB, which asks 1,980: too close to call, so the older-lot
    # excuse may or may not apply, and floor space is judged both ways.
    lot, home = box(0, 0, 50, 39), box(10, 10, 40, 30)
    for floor_area, status in [(2400, "not_checked"), (3500, "fails")]:
        kinds, findings = check(lot, home, "RB", floor_area=floor_area)
        assert _rows(findings)["lot_area"].status == "older_lot"
        assert _rows(findings)["floor_area"].status == status
        assert ("floor_area" in kinds) == (status == "fails")


def test_lot_area_just_short_is_too_close_to_call():
    # CG asks 5,000 sq ft and 50 ft; 3% slack puts the clear-break line at 4,850.
    lot = box(0, 0, 50, 98)   # 4,900 sq ft
    kinds, findings = check(lot, box(10, 30, 40, 70), "CG", neighbors=between_neighbors(lot))
    row = _rows(findings)["lot_area"]
    assert row.status == "close"
    assert "lot_size" not in kinds
    assert [(r.kind, r.text) for r in findings.close_calls] == [(
        "lot_size", "Lot is about 4,900 sq ft; the CG zone requires 5,000 sq ft. "
                    "That's within the map's measuring error, so it's too close to call.")]
    assert not findings.notes


def test_lot_area_clearly_short_still_fails_and_is_not_a_close_call():
    lot = box(0, 0, 50, 96)   # 4,800 sq ft, under the 4,850 line
    kinds, findings = check(lot, box(10, 30, 40, 70), "CG", neighbors=between_neighbors(lot))
    assert _rows(findings)["lot_area"].status == "fails"
    assert "lot_size" in kinds and not findings.close_calls


def test_lot_width_just_short_is_close_and_listed():
    # 48 ft wide with 50 ft required; 5% slack puts the clear-break line at 47.5.
    lot = box(0, 0, 48, 105)
    kinds, findings = check(lot, box(8, 30, 40, 70), "CG", neighbors=between_neighbors(lot))
    rows = _rows(findings)
    assert rows["width"].status == rows["frontage"].status == "close"
    assert rows["lot_area"].status == "passes"
    assert "lot_width" not in kinds
    assert [(r.kind, r.text) for r in findings.close_calls] == [
        ("lot_width", "Lot is about 48 ft wide; the CG zone requires 50 ft. "
                      "That's within the map's measuring error, so it's too close to call."),
        ("lot_width", "Street frontage is about 48 ft; the CG zone requires 50 ft. "
                      "That's within the map's measuring error, so it's too close to call.")]


def test_close_lot_in_an_older_lot_zone_is_excused_and_not_listed():
    lot = box(0, 0, 50, 39)   # 1,950 sq ft in RB, which asks 1,980
    kinds, findings = check(lot, box(10, 10, 40, 30), "RB", floor_area=1000)
    row = _rows(findings)["lot_area"]
    assert row.status == "older_lot"
    assert "December 16, 2023" in row.explanation
    assert "lot_size" not in kinds and not findings.close_calls
    [note] = findings.notes
    assert "may fall short" in note and "too close to call" in note
    assert "150%" not in note and "falls short of what" not in note


def test_close_lot_in_a_zone_with_an_undersized_lot_note_gets_no_note():
    # CRMU-M's note says the lot falls short, so it waits for a clear shortfall.
    lot = box(0, 0, 50, 98)   # 4,900 sq ft against 5,000
    _, findings = check(lot, box(10, 30, 40, 70), "CRMU/M", neighbors=between_neighbors(lot))
    assert _rows(findings)["lot_area"].status == "close"
    assert not findings.notes
    lot = box(0, 0, 50, 90)
    _, findings = check(lot, box(10, 30, 40, 70), "CRMU/M", neighbors=between_neighbors(lot))
    assert _rows(findings)["lot_area"].status == "fails"
    assert any("falls short" in note for note in findings.notes)


def test_close_lot_in_an_older_lot_zone_with_a_clear_shortfall_is_judged_by_the_older_limit():
    # Width is clearly short, so the older-lot limits apply: no "not checked".
    lot = box(0, 0, 30, 60)
    _, findings = check(lot, box(8, 20, 22, 45), "RB",
                        neighbors=between_neighbors(lot), floor_area=2520)
    assert _rows(findings)["floor_area"].status == "passes"


def test_older_lot_floor_space_is_capped_at_one_and_a_half():
    lot = box(0, 0, 30, 60)  # 1,800 sq ft
    home = box(8, 20, 22, 45)
    # 1.40 times the lot: far over RB's 0.75, but under the older-lot 1.50.
    kinds, findings = check(lot, home, "RB", neighbors=between_neighbors(lot),
                            floor_area=2520)
    assert "floor_area" not in kinds
    row = _rows(findings)["floor_area"]
    assert row.required == 1.5 * 1800
    assert "rule for older lots" in row.explanation and "75%" in row.explanation
    kinds, findings = check(lot, home, "RB", neighbors=between_neighbors(lot),
                            floor_area=3240)  # 1.80 times the lot
    assert "floor_area" in kinds
    assert "older lot" in next(r.text for r in findings.reasons if r.kind == "floor_area")


def test_older_lot_height_is_capped_at_35_ft():
    lot = box(0, 0, 20, 60)  # 1,200 sq ft in RM: under 1,452
    home = box(0, 15, 20, 45)
    # A sloped roof with a 50 ft peak over four stories, measured at 46 ft:
    # under the 45 ft RM allows a sloped roof (with the margin), over 35 ft.
    kinds, findings = check(lot, home, "RM", neighbors=between_neighbors(lot),
                            height=50, stories=4)
    assert "lot_size" not in kinds and "height" in kinds
    row = _rows(findings)["height"]
    assert row.required == 35 and "rule for older lots" in row.explanation
    assert "ridge" not in row.explanation
    roomy = box(0, 0, 30, 60)  # 1,800 sq ft: no excuse needed, RM's own 45 ft applies
    kinds, findings = check(roomy, box(0, 15, 30, 45), "RM",
                            neighbors=between_neighbors(roomy), height=50, stories=4)
    assert "height" not in kinds and _rows(findings)["height"].required == 45


ROOMY_RM_LOT = box(0, 0, 30, 60)  # 1,800 sq ft: RM's own height limits apply
ROOMY_RM_HOME = box(0, 15, 30, 45)


def _roomy_height(zone="RM", **home):
    """Check a house on a lot big enough for the zone. Returns (kinds, height row, findings)."""
    kinds, findings = check(ROOMY_RM_LOT, ROOMY_RM_HOME, zone,
                            neighbors=between_neighbors(ROOMY_RM_LOT), **home)
    return kinds, _rows(findings)["height"], findings


@pytest.mark.parametrize("zone", ["RM", "CD"])
def test_flat_roofed_house_is_held_to_35_ft(zone):
    # Four stories reach nearly to the 42 ft top, so the roof is taken as flat.
    kinds, row, findings = _roomy_height(zone, height=42, stories=4)
    assert "height" in kinds and row.required == 35
    assert "this one looks flat" in findings.reasons[-1].text
    assert "a flat roof has no ridge line" in row.explanation


@pytest.mark.parametrize("zone", ["RM", "CD"])
def test_a_guessed_sloped_roof_gets_45_ft_and_says_it_may_be_held_to_35(zone):
    # A 50 ft peak over four stories is a sloped roof, measured at 46 ft.
    kinds, row, _ = _roomy_height(zone, height=50, stories=4)
    assert "height" not in kinds and row.required == 45
    assert "can't tell which way its ridge runs" in row.explanation
    assert "may be held to 35 ft if its roof doesn't qualify" in row.explanation
    assert "At about 46 ft, it would fail the 35 ft limit." in row.explanation


def test_stories_only_cd_height_leaves_roof_qualification_open():
    _, row, _ = _roomy_height(zone="CD", height=None, stories=4.5)
    assert row.measured == 45 and row.required == 45
    assert row.status == "not_checked" and "roof shape is unknown" in row.explanation


@pytest.mark.parametrize("stories,status", [
    (3.2, "passes"), (3.8, "not_checked"), (4.8, "close")])
def test_unknown_roof_judges_the_height_under_both_limits(stories, status):
    # With no roof shape, CD may allow 35 ft (flat) or 45 ft (pitched). 32 ft passes
    # both. 38 ft passes 45 ft but is too close to call under 35 ft, so the map can't
    # say. 48 ft is too close to call under 45 ft and clearly breaks 35 ft, so it is
    # too close to call, not a clear break.
    kinds, row, findings = _roomy_height(zone="CD", height=None, stories=stories)
    assert row.status == status
    assert "height" not in kinds
    assert ("height" in {call.kind for call in findings.close_calls}) == (status == "close")
    assert "roof shape is unknown" in row.explanation


def test_rmf_apartments_use_their_own_bulk_rules():
    lot = box(0, 0, 100, 100)
    _, findings = check(lot, box(7, 10, 75, 80), "RMF", home_type="multi", units=10,
                        floor_area=8500, height=45, neighbors=between_neighbors(lot))
    rows = _rows(findings)
    assert rows["home_type"].status == "passes"
    assert rows["frontage"].status == "no_rule"
    assert rows["yard:front"].status == "not_required"
    assert rows["yard:left"].required == 8
    assert rows["floor_area"].required == 7500
    assert rows["open_space"].required == 0.25
    assert rows["height"].status == "not_checked"
    assert "governing small area plan" in rows["height"].explanation


def test_rm_apartments_are_subject_to_the_structure_height_limit():
    _, row, _ = _roomy_height(home_type="multi", height=44, stories=4)
    assert row.status == "fails" and row.required == 35


def test_rm_apartment_height_uses_the_midpoint_of_a_pitched_roof():
    _, row, _ = _roomy_height(home_type="multi", height=39, stories=3)
    assert row.measured == pytest.approx(35.5)
    assert row.status == "passes" and row.required == 45


def test_short_sloped_roof_skips_the_would_fail_sentence():
    _, row, _ = _roomy_height(height=30, stories=2)
    assert row.required == 45 and "may be held to 35 ft" in row.explanation
    assert "would fail" not in row.explanation


def test_roof_of_the_tallest_part_decides_the_limit():
    # The main block is a sloped roof measured at 46 ft, the home's height.
    # The 44 ft wing has room for four stories under its top, so it is
    # taken as flat, but the limit is on the whole building.
    main, wing = box(0, 15, 30, 35), box(0, 35, 30, 45)
    kinds, row, _ = _roomy_height(height=50, stories=4, sections=[(main, 50), (wing, 44)])
    assert "height" not in kinds and row.required == 45 and row.measured == 46


@pytest.mark.parametrize("zone,area,units,retail,on_mount_vernon,far", [
    ("CL", 5500, 4, True, False, 0.75),
    ("CL", 5600, 4, True, False, 0.5),
    ("CC", 5500, 4, True, False, 0.5),
    ("CSL", 5500, 4, True, False, 0.5),
    ("CG", 5500, 4, True, False, 0.5),
    ("CD", 5500, 4, True, False, 1.5),
    ("CDX", 5500, 4, True, False, 1.5),
    ("CL", 5500, 8, True, True, 0.75),
    ("CL", 5500, 8, True, False, None),
    ("CL", 5500, 9, True, True, None),
    ("CL", 5500, 4, False, True, None),
    ("CL", 5500, None, True, True, None),
    ("CC", 5500, 8, True, True, None),
])
def test_auxiliary_dwelling_bulk_rules(zone, area, units, retail, on_mount_vernon, far):
    from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, check_lot
    from alx_zoning_illegal_homes.mapper.lot_lines import classify
    from .helpers import MAIN

    lot, building = box(0, 0, 50, 110), box(4, 12, 46, 70)
    facts = LotFacts(
        shape=lot, area=area, rules=rules_for(zone, False), home_type="multi",
        homes=[Home(shape=building, height=20, floor_area=3000,
                    ground_floor_retail=retail, dwelling_units=units)],
        lines=classify(lot, between_neighbors(lot), [MAIN], "MAIN"),
        all_buildings=[building], units=units or 1, in_mount_vernon_overlay=on_mount_vernon,
    )
    findings = check_lot(facts)
    rows = _rows(findings)
    assert any("auxiliary dwellings" in note for note in findings.notes) == (far is not None)
    if far is not None:
        for key in ("lot_area", "width", "frontage", "yard:front", "yard:left",
                    "yard:right", "yard:rear", "open_space"):
            assert rows[key].status == "not_required"
        assert rows["floor_area"].required == far * area
    else:
        assert rows["floor_area"].required == area * 0.75
        assert rows["width"].required == 50


def test_cd_apartment_building_keeps_its_50_ft_limit():
    lot = box(0, 0, 120, 120)
    _, findings = check(lot, box(30, 30, 90, 90), "CD", home_type="multi", units=6,
                        neighbors=between_neighbors(lot), height=48, stories=5)
    row = _rows(findings)["height"]
    assert row.required == 50 and "ridge" not in row.explanation


def test_roomy_lot_keeps_the_zones_own_floor_space_limit():
    lot = box(0, 0, 60, 100)
    kinds, findings = check(lot, box(15, 30, 45, 70), "RB",
                            neighbors=between_neighbors(lot), floor_area=6000)
    assert "floor_area" in kinds and _rows(findings)["floor_area"].required == 0.75 * 6000


def test_older_lot_rule_skips_apartments():
    lot = box(0, 0, 40, 100)  # 40 ft wide in RA: apartments need 50
    kinds, findings = check(lot, box(10, 35, 30, 65), "RA", home_type="multi", units=3,
                            neighbors=between_neighbors(lot))
    assert "lot_width" in kinds and _rows(findings)["width"].status == "fails"


@pytest.mark.parametrize("historic", [False, True])
@pytest.mark.parametrize("units,status", [(3, "passes"), (4, "fails")])
def test_rb_older_apartment_lot_area_is_per_home(historic, units, status):
    lot = box(0, 0, 60, 100)
    _, findings = check(lot, box(16, 20, 44, 70), "RB", home_type="multi",
                        units=units, year_built=1950, historic=historic,
                        rules=rules_for("RB", historic), neighbors=between_neighbors(lot))
    row = _rows(findings)["lot_area"]
    assert row.name == "Land per home"
    assert row.status == status
    assert row.measured == 6000 / units
    assert row.required == 1980


def test_crmu_m_is_left_out_of_the_older_lot_rule():
    lot = box(0, 0, 40, 100)
    kinds, findings = check(lot, box(10, 35, 30, 65), "CRMU/M",
                            neighbors=between_neighbors(lot))
    assert "lot_size" in kinds
    assert any("leaves CRMU-M out" in note for note in findings.notes)


def test_planned_district_fallback_uses_the_older_lot_rule():
    _, _, fallback = planned_district_rules("CDD#16")  # James Bland falls back to RB
    lot = box(0, 0, 30, 60)
    kinds, findings = check(lot, box(8, 20, 22, 45), "RB", rules=fallback,
                            neighbors=between_neighbors(lot))
    assert not {"lot_size", "lot_width"} & kinds
    assert _rows(findings)["lot_area"].status == "older_lot"


def test_older_lot_rule_covers_land_per_home_on_a_shared_townhouse_lot():
    lot = box(0, 0, 50, 60)  # 3,000 sq ft for three townhouses: 1,000 each, under 1,980
    kinds, findings = check(lot, box(0, 15, 50, 45), "RB", home_type="townhouse", units=3,
                            neighbors=between_neighbors(lot))
    assert "lot_size" not in kinds
    row = _rows(findings)["lot_area"]
    assert row.name == "Land per home" and row.status == "older_lot"
    assert "of land for each home; the RB zone asks 1,980 sq ft" in row.explanation


def test_outbuilding_allowance_grows_with_lot_size():
    from alx_zoning_illegal_homes.mapper.rules import outbuilding_allowance
    assert outbuilding_allowance(2499) == 100
    assert outbuilding_allowance(2500) == 350
    assert outbuilding_allowance(7999) == 350
    assert outbuilding_allowance(8000) == 600


def _house_with_garage(garage_floor_area, zone="R-8", home_type="single", historic=False):
    """A 9,600 sq ft lot holding a house of 3,000 sq ft and one garage."""
    from alx_zoning_illegal_homes.mapper.checks import Outbuilding
    lot = box(0, 0, 80, 120)
    home, garage = box(20, 35, 60, 75), box(50, 90, 70, 110)
    return check(lot, home, zone, home_type=home_type, neighbors=between_neighbors(lot),
                 floor_area=3000, all_buildings=[home, garage], historic=historic,
                 outbuildings=[Outbuilding(1, garage_floor_area, "garage or shed")])


def test_oversized_garage_counts_in_full_toward_floor_space():
    # R-8 allows 35% of 9,600 sq ft, 3,360 sq ft, and fails only past 3,696.
    # A garage larger than 500 sq ft cannot get the 600 sq ft lot allowance.
    kinds, findings = _house_with_garage(1300)
    assert "floor_area" in kinds
    row = _rows(findings)["floor_area"]
    assert row.measured == 4300
    assert row.buildings == [0, 1]
    assert "a garage or shed of about 1,300 sq ft" in row.explanation
    assert "adds about 1,300 sq ft" in row.explanation
    reason = next(r.text for r in findings.reasons if r.kind == "floor_area")
    assert "counting about 1,300 sq ft in garages, sheds" in reason


def test_garage_within_the_allowance_adds_nothing():
    kinds, findings = _house_with_garage(500)
    assert "floor_area" not in kinds
    row = _rows(findings)["floor_area"]
    assert row.measured == 3000
    assert "within the allowance" in row.explanation


def test_other_floor_space_rules_count_garages_in_full():
    # Section 2-145(B) covers historic districts and RA townhouses.
    for options in ({"historic": True}, {"zone": "RA", "home_type": "townhouse"}):
        _, findings = _house_with_garage(1300, **options)
        row = _rows(findings)["floor_area"]
        assert row.measured == 4300 and row.buildings == [0, 1]
        assert "counts garages" in row.explanation
    _, findings = _house_with_garage(1300, zone="RA")
    assert _rows(findings)["floor_area"].measured == 4300


@pytest.mark.parametrize("building_areas,added", [
    ([100, 250], 0), ([100, 251], 251), ([50, 51, 250], 101),
    ([110, 150], 260), ([100, 200, 251], 451),
])
def test_accessory_size_limits_on_a_mid_size_lot(building_areas, added):
    from alx_zoning_illegal_homes.mapper.checks import Outbuilding
    lot = box(0, 0, 60, 100)
    home = box(15, 20, 40, 60)
    shapes = [home] + [box(5 + i * 15, 80, 15 + i * 15, 90)
                       for i in range(len(building_areas))]
    _, findings = check(
        lot, home, "R-8", all_buildings=shapes, floor_area=1600,
        outbuildings=[Outbuilding(i, area, "garage or shed")
                      for i, area in enumerate(building_areas, start=1)])
    assert _rows(findings)["floor_area"].measured == 1600 + added


@pytest.mark.parametrize("area,added", [(65, 0), (66, 66)])
def test_historic_townhouse_excludes_only_a_qualifying_small_shed(area, added):
    _, findings = _house_with_garage(area, zone="RB", home_type="townhouse", historic=True)
    assert _rows(findings)["floor_area"].measured == 3000 + added


@pytest.mark.parametrize("zone", ["RM", "CL"])
@pytest.mark.parametrize("area,added", [(90, 0), (100, 0), (101, 101)])
def test_house_outside_historic_districts_excludes_a_shed_up_to_100_sq_ft(zone, area, added):
    _, findings = _house_with_garage(area, zone=zone)
    row = _rows(findings)["floor_area"]
    assert row.measured == 3000 + added
    assert "excludes up to 100 sq ft" in row.explanation


def test_townhouse_outside_historic_districts_gets_no_shed_exclusion():
    _, findings = _house_with_garage(50, zone="RM", home_type="townhouse")
    row = _rows(findings)["floor_area"]
    assert row.measured == 3050
    assert "counts garages and sheds in full" in row.explanation


def test_apartment_floor_area_includes_its_outbuildings():
    _, findings = _house_with_garage(500, zone="RC", home_type="multi")
    assert _rows(findings)["floor_area"].measured == 3500


def test_house_floor_space_row_says_city_records_may_run_low():
    _, findings = _house_with_garage(100)
    assert "finished living space" in _rows(findings)["floor_area"].about


def test_shop_counts_in_full_alongside_an_exempt_shed():
    from alx_zoning_illegal_homes.mapper.checks import Outbuilding
    lot = box(0, 0, 80, 120)
    shapes = [box(20, 35, 60, 75), box(5, 85, 25, 105), box(55, 90, 65, 100)]
    _, findings = check(lot, shapes[0], "R-8", all_buildings=shapes, floor_area=3000,
                        outbuildings=[Outbuilding(1, 400, "commercial building"),
                                      Outbuilding(2, 100, "garage or shed")])
    assert _rows(findings)["floor_area"].measured == 3400


def test_lot_position_can_explicitly_omit_a_minimum():
    from dataclasses import replace

    rules = replace(rules_for("R-8", False), corner_lot_area={"single": None},
                    corner_lot_width={"single": None})
    assert rules.lot_area_for("single", "inside") == 8000
    assert rules.lot_width_for("single", "inside") == 65
    assert rules.lot_area_for("single", "corner") is None
    assert rules.lot_width_for("single", "corner") is None


def test_triangle_sites_plan_allows_residential_types():
    from alx_zoning_illegal_homes.mapper.rules import ALL_TYPES, planned_district_rules

    _, plan, ordinary = planned_district_rules("CDD#13")
    assert plan.allowed == ALL_TYPES
    assert ordinary.allowed == frozenset({"multi"})


def test_eisenhower_ordinary_height_depends_on_hoffman_site():
    from alx_zoning_illegal_homes.mapper.analyze import _district_fallback
    from alx_zoning_illegal_homes.mapper.rules import planned_district_rules

    tract = box(0, 0, 100, 100)
    for point, expected in ((tract.centroid, 150), (box(150, 0, 200, 100).centroid, 100)):
        zone, changes = _district_fallback("CDD#2", None, point, {"hoffman_tract": tract})
        _, plan, ordinary = planned_district_rules("CDD#2", zone=zone, changes=changes)
        assert "multi" in plan.allowed
        assert ordinary.max_height["multi"] == expected


@pytest.mark.parametrize(("development_area", "status"), [(None, "not_checked"),
                         (15000, "passes"), (12000, "fails")])
def test_crmu_x_townhouse_area_belongs_to_the_development(development_area, status):
    from alx_zoning_illegal_homes.mapper.checks import TownhouseDevelopment

    lot = box(0, 0, 20, 60)
    development = (TownhouseDevelopment("Test development", development_area, 10)
                   if development_area is not None else None)
    kinds, findings = check(lot, box(0, 10, 20, 40), "CRMU/X", home_type="townhouse",
                            neighbors=between_neighbors(lot), height=60,
                            townhouse_development=development)
    rows = {row.rule: row for row in findings.results}
    assert "lot_area" not in rows
    row = rows["development_area"]
    assert row.status == status and row.required == 1452
    assert row.measured == (development_area / 10 if development_area is not None else None)
    assert ("lot_size" in kinds) == (status == "fails")
    assert rows["height"].required != 35


def test_site_plan_note_covers_failed_minimums_but_not_maximums():
    from alx_zoning_illegal_homes.mapper.checks import _note_site_plan_relief
    from alx_zoning_illegal_homes.mapper.rule_results import FAILS, RuleResult
    rows = {
        "width": RuleResult("width", "Lot width", FAILS),
        "too_close": RuleResult("yard:front", "Front yard", FAILS),
        "too_far": RuleResult("yard:front", "Front yard", FAILS, limit="max"),
        "lot_area": RuleResult("lot_area", "Lot size", FAILS),
    }
    _note_site_plan_relief(rows.values())
    noted = {key for key, row in rows.items() if "11-416" in (row.explanation or "")}
    assert noted == {"width", "too_close"}


def test_close_outranks_pass_and_fail_outranks_close():
    rows = {}
    for status in ("passes", "close", "passes"):
        _keep_worst(rows, RuleResult("yard:left", "Left side yard", status))
    assert rows["yard:left"].status == "close"
    _keep_worst(rows, RuleResult("yard:left", "Left side yard", "fails"))
    assert rows["yard:left"].status == "fails"


def _yard_close_calls(findings):
    return [reason.text for reason in findings.close_calls if reason.kind == "yards"]


@pytest.mark.parametrize("gap,status", [(6, "close"), (4, "fails"), (7.5, "passes")])
def test_fixed_side_yard_is_close_within_the_slack(gap, status):
    # R-5 needs a 7 ft side yard, and distances get 2.5 ft of slack.
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(gap, 35, gap + 40, 75), "R-5",
                            neighbors=between_neighbors(lot))
    assert _rows(findings)["yard:left"].status == status
    assert ("yards" in kinds) == (status == "fails")
    if status == "close":
        assert _yard_close_calls(findings) == [
            f"Side yard is about 6.0 ft; at least 7.0 ft is required. {WITHIN_ERROR}"]
    else:
        assert _yard_close_calls(findings) == []


def test_rear_yard_just_short_of_the_height_ratio_is_close():
    # R-8 asks 1 ft of rear yard per foot of height. This pitched roof
    # counts as 26 ft tall, and the home stands 24 ft from the rear line.
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(20, 35, 60, 96), "R-8", neighbors=between_neighbors(lot),
                            height=30, stories=2)
    row = _rear_row(findings)
    assert row.status == "close" and "yards" not in kinds
    assert row.measured == pytest.approx(24) and row.required == pytest.approx(26)
    assert "too close to call" in row.explanation
    assert _yard_close_calls(findings) == [
        "Rear yard is about 24 ft; a building this tall (roughly 26 ft) needs about 26 ft. "
        f"{WITHIN_ERROR}"]


@pytest.mark.parametrize("left,status", [(3, "close"), (6, "passes"), (1, "fails")])
def test_counted_side_yard_met_only_by_a_maybe_yard_is_close(left, status):
    # The RM zone asks a 30 ft lot for one 5 ft side yard. A 3 ft side is
    # within the slack of 5 ft, so it may count. The right side is 1 ft.
    lot = box(0, 0, 30, 100)
    kinds, findings = check(lot, box(left, 20, 29, 60), "RM", neighbors=between_neighbors(lot))
    rows = _rows(findings)
    assert rows["yard:left"].status == status
    assert ("yards" in kinds) == (status == "fails")
    if status == "close":
        assert rows["yard:right"].status == "passes"
        assert "too close to call" in rows["yard:left"].explanation
        assert "too close to call" not in rows["yard:right"].explanation
        assert _yard_close_calls(findings) == [
            "A lot this wide (30 ft) needs a side yard of at least 5 ft; this home's "
            f"left side yard is about 3.0 ft. {WITHIN_ERROR}"]
    else:
        assert _yard_close_calls(findings) == []


def test_two_homes_with_a_close_and_a_failing_side_yard_fail_without_a_close_call():
    from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, check_lot
    from alx_zoning_illegal_homes.mapper.lot_lines import classify
    from .helpers import MAIN
    lot = box(0, 0, 80, 160)
    homes = [box(6, 30, 40, 60), box(3, 90, 40, 120)]  # 6 ft and 3 ft from the left line
    facts = LotFacts(shape=lot, area=lot.area, rules=rules_for("R-5", False),
                     home_type="single",
                     homes=[Home(shape=home, height=20, floor_area=1000) for home in homes],
                     lines=classify(lot, between_neighbors(lot), [MAIN], "MAIN"),
                     all_buildings=homes)
    findings = check_lot(facts)
    assert _rows(findings)["yard:left"].status == "fails"
    assert any(reason.text.startswith("Side yard is too small: about 3.0 ft")
               for reason in findings.reasons)
    assert not any(text.startswith("Side yard") for text in _yard_close_calls(findings))


def test_no_street_nearest_line_just_short_is_close():
    from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, check_lot
    from alx_zoning_illegal_homes.mapper.lot_lines import classify
    lot = box(0, 0, 80, 120)
    home = box(7, 35, 47, 75)  # R-8's smaller fixed minimum is 8 ft
    facts = LotFacts(shape=lot, area=lot.area, rules=rules_for("R-8", False),
                     home_type="single",
                     homes=[Home(shape=home, height=20, floor_area=1000)],
                     lines=classify(lot, None, [], None), all_buildings=[home])
    findings = check_lot(facts)
    row = _rows(findings)["yard:nearest"]
    assert row.status == "close" and row.required == 8
    assert not [reason for reason in findings.reasons if reason.kind == "yards"]
    assert _yard_close_calls(findings) == [
        f"The home is about 7.0 ft from a lot line; at least 8.0 ft is required. {WITHIN_ERROR}"]


@pytest.mark.parametrize("ratio,status", [(0.37, "close"), (0.385, "close"), (0.40, "fails")])
def test_floor_space_over_the_limit_is_close_within_the_slack(ratio, status):
    # R-8 allows 35% of the lot; the 10% slack puts the clear-break line at 38.5%.
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(20, 35, 60, 75), "R-8", neighbors=between_neighbors(lot),
                            floor_area=lot.area * ratio)
    row = _rows(findings)["floor_area"]
    assert row.status == status
    assert ("floor_area" in kinds) == (status == "fails")
    assert [call.kind for call in findings.close_calls] == (
        ["floor_area"] if status == "close" else [])
    if status == "close":
        assert row.explanation.count("too close to call") == 1
        [call] = findings.close_calls
        assert call.text == (
            f"About {lot.area * ratio:,.0f} sq ft of floor space on a 9,600 sq ft lot. The "
            f"R-8 zone allows floor space up to 35% of the lot (3,360 sq ft). {WITHIN_ERROR}")
    else:
        [reason] = [reason for reason in findings.reasons if reason.kind == "floor_area"]
        assert reason.text.startswith("Too much building for the lot: about ")


def test_close_floor_space_in_a_tract_zone_can_be_allowed_by_a_permit():
    lot = box(0, 0, 100, 150)
    # CRMU-L allows 100% of the lot; 105% is within the slack.
    _, findings = check(lot, box(30, 40, 70, 100), "CRMU/L", home_type="multi", units=10,
                        floor_area=lot.area * 1.05, neighbors=between_neighbors(lot))
    row = _rows(findings)["floor_area"]
    assert row.status == "close"
    assert row.permit_tags == ("tract",) and row.permit_can_allow


@pytest.mark.parametrize("height,status", [(38, "close"), (46, "fails")])
def test_height_over_the_limit_is_close_within_the_slack(height, status):
    lot = box(0, 0, 80, 120)
    kinds, findings = check(lot, box(20, 35, 60, 75), "R-8", neighbors=between_neighbors(lot),
                            height=height)
    row = _rows(findings)["height"]
    assert row.status == status
    assert ("height" in kinds) == (status == "fails")
    assert [call.text for call in findings.close_calls if call.kind == "height"] == (
        [f"About 32 ft tall measured the ordinance's way (roof peak about 38 ft); the R-8 "
         f"zone allows 30 ft. {WITHIN_ERROR}"]
        if status == "close" else [])


def test_close_height_stays_close_beside_a_home_with_no_height():
    # The measured home is about 32 ft (a 38 ft roof peak) against R-8's 30 ft; the
    # second home has no height at all.
    lot = box(0, 0, 80, 120)
    home, other = box(20, 35, 60, 75), box(20, 85, 40, 100)
    facts = checks.LotFacts(
        shape=lot, area=lot.area, rules=ZONES["R-8"], home_type="single",
        homes=[checks.Home(shape=home, height=38, floor_area=1000),
               checks.Home(shape=other, floor_area=300)],
        lines=checks.lot_lines.classify(lot, between_neighbors(lot), [MAIN], "MAIN"),
        all_buildings=[home, other])
    findings = checks.check_lot(facts)
    row = _rows(findings)["height"]
    assert row.status == "close"
    assert "Some building heights are unknown." in row.explanation
    assert [call.kind for call in findings.close_calls] == ["height"]


@pytest.mark.parametrize("coverage,status", [(3200, "close"), (4000, "fails")])
def test_coverage_over_the_maximum_is_close_within_the_slack(coverage, status):
    # RT allows buildings to cover 30% of the lot, with 3 points of slack.
    lot = box(0, 0, 100, 100)
    home = box(10, 10, 10 + coverage / 40, 50)
    kinds, findings = check(lot, home, "RT", home_type="townhouse")
    row = _rows(findings)["coverage"]
    assert row.status == status
    assert ("open_space" in kinds) == (status == "fails")
    assert [call.text for call in findings.close_calls if call.kind == "open_space"] == (
        [f"Buildings cover about 32% of the lot; the RT zone allows 30%. {WITHIN_ERROR}"]
        if status == "close" else [])


@pytest.mark.parametrize("width,status", [(67, "close"), (75, "fails")])
def test_open_space_under_the_minimum_is_close_within_the_slack(width, status):
    # RA needs 35% open; 2 points under is within the 3-point slack.
    lot = box(0, 0, 100, 100)
    kinds, findings = check(lot, box(0, 0, width, 100), "RA")
    row = _rows(findings)["open_space"]
    assert row.status == status
    assert ("open_space" in kinds) == (status == "fails")
    assert [call.text for call in findings.close_calls if call.kind == "open_space"] == (
        [f"About 33% of the lot is left open {checks.OPEN_SPACE_LEFT_OUT}; 35% must be "
         f"left open. {WITHIN_ERROR}"] if status == "close" else [])


@pytest.mark.parametrize("top,min_open,shown,close_call", [
    # 32% covered is a little over RT's 30%; 68% open is clearly under 75%.
    (50, 0.75, "open_space",
     f"Buildings cover about 32% of the lot; the RT zone allows 30%. {WITHIN_ERROR}"),
    # 40% covered is clearly over 30%; 60% open is a little under 62%.
    (60, 0.62, "coverage",
     f"About 60% of the lot is left open {checks.OPEN_SPACE_LEFT_OUT}; 62% must be left "
     f"open. {WITHIN_ERROR}"),
])
def test_close_coverage_or_open_space_keeps_its_close_call_when_the_other_fails(
        top, min_open, shown, close_call):
    from dataclasses import replace
    lot = box(0, 0, 100, 100)
    rules = replace(ZONES["RT"], min_open_space=min_open)
    kinds, findings = check(lot, box(10, 10, 90, top), "RT", home_type="townhouse",
                            rules=rules)
    rows = _rows(findings)
    assert rows[shown].status == "fails" and "open_space" in kinds
    assert [call.text for call in findings.close_calls if call.kind == "open_space"] == [
        close_call]


def test_close_yard_on_a_townhouse_lot_gets_the_site_plan_note():
    # RS asks a 20 ft front yard; 18.5 ft is within the slack.
    lot = box(0, 0, 60, 120)
    _, findings = check(lot, box(10, 18.5, 50, 60), "RS", home_type="townhouse",
                        neighbors=between_neighbors(lot))
    row = _rows(findings)["yard:front"]
    assert row.status == "close"
    assert row.explanation.startswith("About 18.5 ft, a little under the 20 ft minimum. "
                                      f"{WITHIN_ERROR}")
    assert row.explanation.endswith("An approved site plan may relax this minimum under "
                                    "section 11-416. The map has no record of any change to "
                                    "the requirement.")


def test_close_open_space_in_square_feet_states_the_numbers_without_saying_not_enough():
    # RM asks for at least 300 sq ft of open space, more than 35% of this 800 sq ft
    # lot; about 285 sq ft is left open.
    lot = box(0, 0, 20, 40)
    _, findings = check(lot, box(0, 0, 20, 25.75), "RM", neighbors=between_neighbors(lot))
    assert _rows(findings)["open_space"].status == "close"
    [call] = [call for call in findings.close_calls if call.kind == "open_space"]
    assert call.text.startswith("About ") and "sq ft of the lot is left open" in call.text
    assert "Not enough" not in call.text and call.text.endswith(WITHIN_ERROR)


def test_marginal_older_lot_floor_space_close_under_one_limit_is_not_checked():
    # 1,950 sq ft in RB (asks 1,980) is too close to call, so floor space is judged
    # under RB's 0.75 and the older-lot 1.5. 1.4 times the lot fails the first and
    # passes the second; 0.8 times is only close under the first and passes the second;
    # 0.7 times passes both.
    lot, home = box(0, 0, 50, 39), box(10, 10, 40, 30)
    for floor_area, status in [(1950 * 1.4, "not_checked"), (1950 * 0.8, "not_checked"),
                               (1950 * 0.7, "passes")]:
        kinds, findings = check(lot, home, "RB", floor_area=floor_area)
        row = _rows(findings)["floor_area"]
        assert row.status == status
        assert "floor_area" not in kinds
        assert not [call for call in findings.close_calls if call.kind == "floor_area"]


def test_marginal_older_lot_clear_break_under_one_limit_and_close_under_the_other_is_close():
    # As above, 1.6 times the lot clearly breaks RB's 0.75 and is only a little over
    # the older-lot 1.5. A home measured at about 37 ft (a 44 ft roof peak) clearly
    # breaks RB's 30 ft and is only a little over the older-lot 35 ft. Neither is a
    # clear break, since the older-lot limits may apply.
    lot, home = box(0, 0, 50, 39), box(10, 10, 40, 30)
    kinds, findings = check(lot, home, "RB", floor_area=1950 * 1.6, height=44)
    rows = _rows(findings)
    assert rows["floor_area"].status == "close" and rows["height"].status == "close"
    assert not {"floor_area", "height"} & kinds
    calls = {call.kind: call.text for call in findings.close_calls}
    assert calls["height"] == (
        "Height is about 37 ft, over the RB zone's limit of 30 ft. But this lot may fall "
        "short of the zone's minimums for new lots, and then the older-lot limit of 35 ft "
        f"would apply, which it is only a little over. {WITHIN_ERROR}")
    assert calls["floor_area"].startswith("Floor space is about 3,120 sq ft, over the RB ")
    for rule in ("floor_area", "height"):
        assert ("Under the zone's own limit this breaks the rule; under the older-lot limit "
                "it is too close to call.") in rows[rule].explanation


@pytest.mark.parametrize("peak,status", [(44, "close"), (38, "not_checked")])
def test_marginal_older_lot_height_keeps_what_the_row_already_said(peak, status):
    # On RB's lot too close to call, a 44 ft roof peak is close under either
    # limit, and a 38 ft one is close under RB's and passes the older-lot one.
    lot, home = box(0, 0, 50, 39), box(10, 10, 40, 30)
    _, findings = check(lot, home, "RB", height=peak)
    row = _rows(findings)["height"]
    assert row.status == status
    assert row.explanation.startswith("The lot falls below a minimum by less than the map's "
                                      "measuring error")
    assert f"Roof peak about {peak} ft" in row.explanation
    if status == "not_checked":
        assert WITHIN_ERROR not in row.explanation


def test_marginal_older_lot_close_under_the_zone_and_a_clear_break_under_the_older_lot():
    # An RA townhouse on a lot too close to call (1,950 sq ft, where 1,980 is asked).
    # Measured at 47 ft (a 54.5 ft roof peak), it is a little over RA's 45 ft and
    # clearly over the older-lot 35 ft.
    lot, home = box(0, 0, 50, 39), box(10, 10, 40, 30)
    kinds, findings = check(lot, home, "RA", home_type="townhouse", height=54.5)
    row = _rows(findings)["height"]
    assert row.status == "close" and "height" not in kinds
    calls = [call.text for call in findings.close_calls if call.kind == "height"]
    assert calls == [
        "Height is about 47 ft, a little over the RA zone's limit of 45 ft. But this lot may "
        "fall short of the zone's minimums for new lots, and then the older-lot limit of "
        f"35 ft would apply, which it is clearly over. {WITHIN_ERROR}"]
    assert ("Under the zone's own limit this is too close to call; under the "
            "older-lot limit it breaks the rule.") in row.explanation


@pytest.mark.parametrize("first,second,combined", [
    ("passes", "passes", "passes"),
    ("fails", "close", "close"),
    ("close", "fails", "close"),
    ("fails", "passes", "not_checked"),
    ("passes", "fails", "not_checked"),
    ("close", "passes", "not_checked"),
    ("passes", "close", "not_checked"),
    ("not_checked", "passes", "not_checked"),
    ("passes", "not_checked", "passes"),
    ("no_rule", "fails", "no_rule"),
])
def test_verdict_under_either_limit(first, second, combined):
    assert checks._verdict_under_either_limit(first, second) == combined


@pytest.mark.parametrize("shed_height,status,kind_list", [
    (40, "close", "close_calls"), (48, "fails", "reasons")])
def test_undecided_limit_keeps_outbuilding_height_results(shed_height, status, kind_list):
    # The home, measured at about 32 ft (a 38 ft roof peak), is a little over RB's
    # 30 ft and under the older-lot 35 ft, so the height row can't be judged. The
    # garage's own height result against the home (section 2-123.1) has nothing to do
    # with that and must stay listed.
    lot, home, shed = box(0, 0, 50, 39), box(10, 10, 40, 30), box(42, 31, 49, 38)
    _, findings = check(lot, home, "RB", height=38, all_buildings=[home, shed],
                        outbuildings=[checks.Outbuilding(1, 49, "garage or shed", shed_height)])
    rows = _rows(findings)
    assert rows["height"].status == "not_checked"
    assert rows["accessory_height"].status == status
    listed = getattr(findings, kind_list)
    assert [entry.text for entry in listed if entry.kind == "height"] == [
        entry.text for entry in listed if entry.text.startswith("Accessory building height")]
    assert any(entry.text.startswith("Accessory building height") for entry in listed)
    assert "measuring error" in rows["height"].explanation


# Functions in checks.py that use a measuring slack without calling judge(): how
# many times each uses it, and why. Most of these only pick which rule or
# measurement applies. Two can settle a row's answer, but only by setting it to
# "not checked", never to a pass, a break or a close call: _historic_front_row
# for a home set back from the line, and _check_open_space when parking stalls
# the map can't see might make up a shortfall.
SLACK_OUTSIDE_JUDGE = {
    "exceeds_permit_length": (1, "Decides whether a townhouse row is too long for any "
                                 "special permit, which only limits what a permit on file "
                                 "can settle."),
    "_lot_rule_margin": (2, "Hands the slack to the yes, no or unsure tests of the rule for "
                            "undersized lots, which leave a measurement within it undecided."),
    "_lot_line_alley_credit": (1, "Finds the alley paving a lot line runs along."),
    "_check_yards": (1, "Decides whether a building outline crosses the lot line, in which "
                        "case its yards aren't checked at all."),
    "_front_with_porch": (1, "Decides whether a low roof at the front leaves the 10 ft a "
                             "porch must, so whether the porch rule applies; the yard is "
                             "judged later."),
    "_block_average_front_row": (1, "Counts which neighbors are set back from the street, to "
                                    "estimate the building line; the row is never judged."),
    "_historic_front_row": (1, "Lets a home within the slack of the front lot line pass as "
                               "at the line; a home set back further is not checked."),
    "_side_rows": (1, "Picks how many side yards a lot of this width needs, giving a width "
                      "just over a threshold the lower count."),
    "_check_accessory_sizes": (2, "Pairs each limit with its slack; judge() gets them below."),
    "_height_slack": (2, "Picks the slack for a height the laser scan shows or a guessed one; "
                         "judge() gets it where the height is judged."),
    "_check_height_near_street": (1, "Works out the slack; judge() gets it below."),
    "_check_height_at_rear": (1, "Pairs each part's peak with its slack; judge() gets it below."),
    "_check_open_space": (1, "Turns a failing open space row into not checked when parking "
                             "stalls the map can't see could make up the shortfall."),
    "_share_of_slack_past_limit": (3, "Ranks already-judged outbuilding rows by how far past "
                                      "their limits they are, to pick which one to show; it "
                                      "decides no result."),
}


def _slack_outside_judge(source: str) -> dict[str, list[int]]:
    """Each use of a *_MARGIN constant outside a judge() call, by the innermost function around it.

    Returns the function names, each with the lines it uses slack on. A use
    outside any function is listed under "(module level)".
    """
    tree = ast.parse(source)
    judged = {id(node) for call in ast.walk(tree)
              if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "judge"
              for node in ast.walk(call)}
    functions = [node for node in ast.walk(tree)
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    found = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                and re.fullmatch(r"[A-Z_]*MARGIN", node.id) and id(node) not in judged):
            around = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
            name = max(around, key=lambda f: f.lineno).name if around else "(module level)"
            found.setdefault(name, []).append(node.lineno)
    return found


def test_every_use_of_slack_is_a_judgment_or_says_why_not():
    """Each *_MARGIN in checks.py goes to judge(), or its function is listed with a reason."""
    found = _slack_outside_judge(Path(checks.__file__).read_text())
    unlisted = {name: lines for name, lines in found.items() if name not in SLACK_OUTSIDE_JUDGE}
    assert not unlisted, f"slack used outside judge() with no reason listed: {unlisted}"
    stale = set(SLACK_OUTSIDE_JUDGE) - set(found)
    assert not stale, f"listed as using slack outside judge(), but no longer do: {stale}"
    changed = {name: (SLACK_OUTSIDE_JUDGE[name][0], len(lines))
               for name, lines in found.items() if len(lines) != SLACK_OUTSIDE_JUDGE[name][0]}
    assert not changed, (
        f"the number of slack uses outside judge() changed (listed, found): {changed}. "
        "Update the count in SLACK_OUTSIDE_JUDGE and check its reason still holds.")
