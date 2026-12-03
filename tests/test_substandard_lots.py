"""The rule for undersized lots in R-20 to R-2-5 (section 12-402, as rewritten by Ordinance 5655)."""
import geopandas as gpd
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.analyze import _apply_rezonings
from alx_zoning_illegal_homes.mapper.checks import BlockFaceLot
from alx_zoning_illegal_homes.mapper.rule_results import FAILS, NOT_CHECKED, OLDER_LOT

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
    assert "at least as large as 2 of the 3 developed lots" in found["lot_area"].explanation
    assert "meets the second test" in found["width"].explanation
    # The zone's own floor space limit still applies; there is no older-lot cap here.
    assert found["floor_area"].required == 0.45 * 4000


def test_lot_smaller_than_most_of_its_block_face_needs_a_permit():
    kinds, findings = small_lot([BlockFaceLot(6000, 60, 60)] * 3)
    assert "lot_size" in kinds
    row = rows(findings)["lot_area"]
    assert row.status == FAILS
    assert "special use permit" in row.explanation and row.permit_tags == ("undersized_lot",)


def test_block_face_test_counts_every_measure():
    # As large and as long on the street as its neighbors, but narrower.
    kinds, findings = small_lot([BlockFaceLot(3000, 60, 30)] * 2)
    assert "lot_width" in kinds
    assert rows(findings)["width"].status == FAILS


def test_lot_with_no_neighbors_to_compare_is_left_unchecked():
    kinds, findings = small_lot([])
    assert not {"lot_size", "lot_width"} & kinds
    row = rows(findings)["lot_area"]
    assert row.status == NOT_CHECKED and "no developed lots" in row.explanation


def test_rezoning_applies_only_while_the_layer_shows_the_old_zone():
    lots = gpd.GeoDataFrame({
        "parcel_ids": [["064.03-05-45"], ["064.03-05-45"], ["999.99-99-99"]],
        "zoning_label": ["CL", "CD", "CL"],
    }, geometry=[box(0, 0, 1, 1)] * 3)
    applied = _apply_rezonings(lots)
    assert list(lots["zoning_label"]) == ["CD", "CD", "CL"]
    assert applied[0].ordinance == "5645" and applied[1] is None and applied[2] is None
