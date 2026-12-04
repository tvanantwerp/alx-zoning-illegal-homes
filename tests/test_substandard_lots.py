"""The rule for undersized lots in R-20 to R-2-5 (section 12-402, as rewritten by Ordinance 5655)."""
import geopandas as gpd
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.analyze import _apply_rezonings
from alx_zoning_illegal_homes.mapper.checks import BlockFaceLot
from alx_zoning_illegal_homes.mapper.rule_results import CLOSE, FAILS, NOT_CHECKED, OLDER_LOT

from .helpers import between_neighbors, check

# 40 ft wide and 4,000 sq ft in R-5, which asks 50 ft and 5,000 sq ft:
# 80% of each minimum, under the 90% the rule asks.
SMALL_LOT = box(0, 0, 40, 100)
SMALL_HOME = box(8, 30, 32, 60)


def rows(findings):
    return {row.rule: row for row in findings.results}


def small_lot(neighbors):
    return check(SMALL_LOT, SMALL_HOME, "R-5", neighbors=between_neighbors(SMALL_LOT),
                 block_face_lots=neighbors)


def test_lot_with_ninety_percent_of_each_minimum_may_hold_a_house():
    lot = box(0, 0, 46, 105)  # 4,830 sq ft and 46 ft wide: short, but over 90%
    kinds, findings = check(lot, box(10, 30, 36, 60), "R-5",
                            neighbors=between_neighbors(lot))
    assert not {"lot_size", "lot_width"} & kinds
    found = rows(findings)
    for rule in ("lot_area", "width"):
        assert found[rule].status == OLDER_LOT
        assert "meets the first test" in found[rule].explanation
    assert any("12-402" in note for note in findings.notes)


def test_lot_as_big_as_half_its_block_face_may_hold_a_house():
    neighbors = [BlockFaceLot(3800, 38, 38), BlockFaceLot(4000, 40, 40),
                 BlockFaceLot(6000, 60, 60)]
    kinds, findings = small_lot(neighbors)
    assert not {"lot_size", "lot_width"} & kinds
    found = rows(findings)
    assert found["lot_area"].status == OLDER_LOT
    assert ("at least as large, as wide and as long on the street as 2 of the 3 developed "
            "lots") in found["lot_area"].explanation
    assert "meets the second test" in found["width"].explanation
    # The zone's own floor space limit still applies; there is no older-lot cap here.
    assert found["floor_area"].required == 0.45 * 4000


def test_lot_smaller_than_most_of_its_block_face_needs_a_permit():
    kinds, findings = small_lot([BlockFaceLot(6000, 60, 60)] * 3)
    assert "lot_size" in kinds
    row = rows(findings)["lot_area"]
    assert row.status == FAILS
    assert "special use permit" in row.explanation and row.permit_tags == ("undersized_lot",)
    # An existing home may still be replaced without a permit, within limits.
    assert "no taller" in row.explanation and "empty lot" in row.explanation


def test_block_face_test_counts_every_measure():
    # As large and as long on the street as its neighbors, but narrower.
    kinds, findings = small_lot([BlockFaceLot(3000, 60, 30)] * 2)
    assert "lot_width" in kinds
    assert rows(findings)["width"].status == FAILS


def test_block_face_neighbor_counts_only_when_matched_on_all_three():
    # Larger than the first neighbor but narrower; wider than the second but
    # smaller. Neither neighbor is matched on all three measures.
    kinds, findings = small_lot([BlockFaceLot(3900, 55, 35), BlockFaceLot(5000, 35, 35)])
    assert "lot_size" in kinds
    row = rows(findings)["lot_area"]
    assert row.status == FAILS and "as 0 of the 2 developed lots" in row.explanation


def test_block_face_counts_every_developed_neighbor():
    # One matched neighbor out of three, two of them unmeasured for width:
    # those still count toward the total, and the map can't tell for them.
    neighbors = [BlockFaceLot(3500, 35, 35), BlockFaceLot(3500, None, 35),
                 BlockFaceLot(3500, None, 35)]
    kinds, findings = small_lot(neighbors)
    row = rows(findings)["lot_area"]
    assert row.status == FAILS and "can't tell for 2 more" in row.explanation
    assert "can't tell whether this lot meets either test" in row.explanation


def test_ninety_percent_test_has_no_extra_slack():
    # 4,400 sq ft and 44 ft wide in R-5: 88% of each minimum, under 90%.
    lot = box(0, 0, 44, 100)
    kinds, findings = check(lot, box(8, 30, 36, 60), "R-5", neighbors=between_neighbors(lot))
    assert {"lot_size", "lot_width"} <= kinds
    row = rows(findings)["width"]
    assert row.status == FAILS and "88% of the minimum" in row.explanation
    assert "meets the first test" not in row.explanation


def test_missing_measurement_leaves_the_tests_undecided():
    # 92% of R-5's lot size, but no street, so width and frontage are unknown.
    lot = box(0, 0, 46, 100)
    kinds, findings = check(lot, box(10, 30, 36, 60), "R-5",
                            neighbors=box(-80, -200, 200, 0).union(between_neighbors(lot)))
    found = rows(findings)
    assert found["width"].status == NOT_CHECKED
    assert found["lot_area"].status == FAILS and "lot_size" in kinds
    assert "can't tell" in found["lot_area"].explanation


def test_lot_with_no_neighbors_to_compare_keeps_its_shortfall():
    kinds, findings = small_lot([])
    assert {"lot_size", "lot_width"} <= kinds
    row = rows(findings)["lot_area"]
    assert row.status == FAILS and "no developed lots" in row.explanation
    assert any("can't tell" in note for note in findings.notes)


def test_small_apartment_building_gets_the_rule_too():
    lot = box(0, 0, 46, 105)  # over 90% of R-5's lot size and width
    kinds, findings = check(lot, box(10, 30, 36, 60), "R-5", home_type="multi", units=3,
                            neighbors=between_neighbors(lot))
    assert not {"lot_size", "lot_width"} & kinds
    assert rows(findings)["lot_area"].status == OLDER_LOT


def test_rezoning_applies_only_while_the_layer_shows_the_old_zone():
    lots = gpd.GeoDataFrame({
        "parcel_ids": [["064.03-05-45"], ["064.03-05-45"], ["999.99-99-99"]],
        "zoning_label": ["CL", "CD", "CL"],
    }, geometry=[box(0, 0, 1, 1)] * 3)
    applied = _apply_rezonings(lots)
    assert list(lots["zoning_label"]) == ["CD", "CD", "CL"]
    assert applied[0].ordinance == "5645" and applied[1] is None and applied[2] is None


def test_close_lot_size_in_r_2_5_is_excused_by_the_ninety_percent_test():
    lot = box(0, 0, 50, 98)   # 4,900 sq ft against R-2-5's 5,000: too close to call
    kinds, findings = check(lot, box(10, 30, 40, 60), "R-2-5",
                            neighbors=between_neighbors(lot))
    row = rows(findings)["lot_area"]
    assert row.status == OLDER_LOT
    assert "meets the first test" in row.explanation
    assert not {"lot_size", "lot_width"} & kinds and not findings.close_calls


def test_close_lot_size_in_r_2_5_stays_close_when_the_rule_does_not_excuse_it():
    # 4,900 sq ft is too close to call, but 40 ft wide is 80% of 50 ft, under
    # the 90% the rule asks, and the neighbors are all bigger.
    lot = box(0, 0, 40, 122.5)
    kinds, findings = check(lot, box(8, 30, 32, 70), "R-2-5",
                            neighbors=between_neighbors(lot))
    found = rows(findings)
    assert found["lot_area"].status == CLOSE
    assert found["width"].status == FAILS
    assert "lot_width" in kinds and "lot_size" not in kinds
    assert [reason.kind for reason in findings.close_calls] == ["lot_size"]
    assert "too close to call" in found["lot_area"].explanation


def test_close_row_on_a_lot_the_rule_does_not_excuse_says_what_the_rule_asks():
    # As above: lot size is too close to call and width clearly short.
    lot = box(0, 0, 40, 122.5)
    _, findings = check(lot, box(8, 30, 32, 70), "R-2-5", neighbors=between_neighbors(lot))
    explanation = rows(findings)["lot_area"].explanation
    assert explanation.startswith("About 4,900 sq ft, a little under the 5,000 sq ft minimum. "
                                  "That's within the map's measuring error")
    assert "Section 12-402 lets an older lot" in explanation
    assert "This lot meets neither." in explanation


def test_close_lot_note_says_the_lot_may_fall_short():
    lot = box(0, 0, 48.7, 110)   # 48.7 ft wide against R-2-5's 50 ft: too close to call
    _, findings = check(lot, box(10, 30, 38, 60), "R-2-5", neighbors=between_neighbors(lot))
    assert rows(findings)["width"].status == OLDER_LOT
    [note] = [note for note in findings.notes if "12-402" in note]
    assert note.startswith("This lot may fall short of what the R-2-5 zone asks of new "
                           "lots; that's within the map's measuring error, so it's too "
                           "close to call. If it does, section 12-402 lets it")
    assert "falls short" not in note


def test_clearly_short_lot_note_says_the_lot_falls_short():
    lot = box(0, 0, 46, 120)   # 46 ft wide is 92% of 50 ft: a clear shortfall the rule excuses
    _, findings = check(lot, box(10, 30, 36, 60), "R-2-5", neighbors=between_neighbors(lot))
    [note] = [note for note in findings.notes if "12-402" in note]
    assert note.startswith("This lot falls short of what the R-2-5 zone asks of new lots, "
                           "but section 12-402 lets it")
