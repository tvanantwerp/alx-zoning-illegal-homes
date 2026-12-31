"""Detached garage and shed setback checks."""
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.checks import Outbuilding

from .helpers import between_neighbors, check


def _accessory_yards(buildings, historic=False, zone="R-12", lot=None, home=None):
    lot = lot if lot is not None else box(0, 0, 100, 150)
    home = home if home is not None else box(30, 40, 70, 80)
    kinds, findings = check(
        lot, home, zone, neighbors=between_neighbors(lot), historic=historic,
        all_buildings=[home, *(shape for shape, _, _ in buildings)],
        outbuildings=[Outbuilding(i, area, "garage or shed", height)
                      for i, (_, area, height) in enumerate(buildings, start=1)])
    _accessory_yards.findings = findings
    return kinds, next(row for row in findings.results if row.rule == "yard:accessory")


def test_large_outbuilding_in_a_side_yard_fails():
    kinds, row = _accessory_yards([(box(6, 95, 33, 124), 626, 12)])
    assert "yards" in kinds and row.status == "fails"
    assert row.measured == 6 and row.required == 10 and row.buildings == [1]


def test_yard_exceptions_allow_a_small_shed_and_one_rear_garage():
    kinds, row = _accessory_yards([
        (box(0, 88, 10, 98), 80, 8), (box(4, 105, 24, 130), 400, 13)])
    assert "yards" not in kinds and row.status == "passes"


def test_small_sheds_cannot_be_in_a_required_front_yard():
    kinds, row = _accessory_yards([(box(28, 10, 38, 20), 80, 8)])
    assert "yards" in kinds and row.status == "fails"
    assert "forward of the main building" in row.explanation


@pytest.mark.parametrize("height,x,expected", [
    (12, 2, "not_checked"), (None, 4, "not_checked"), (12, 0.5, "close"),
])
def test_rear_garage_checks_measurable_conditions_and_reports_unknowns(height, x, expected):
    _, row = _accessory_yards([(box(x, 105, x + 20, 125), 320, height)])
    assert row.status == expected


def test_historic_shed_uses_the_smaller_area_limit():
    _, row = _accessory_yards([(box(2, 110, 12, 120), 80, 8)], historic=True)
    assert row.status == "fails"


def test_shed_beside_a_shared_wall_needs_no_side_yard():
    from shapely.ops import unary_union
    # An interior RA townhouse with a 64 sq ft, 8 ft shed 1 ft from each side lot line.
    lot = box(0, 0, 30, 110)
    home = box(0, 15, 30, 55)
    attached = unary_union([box(-20, 15, 0, 55), box(30, 15, 50, 55)])
    left_shed, right_shed = box(1, 90, 9, 98), box(21, 90, 29, 98)
    kinds, findings = check(
        lot, home, "RA", home_type="townhouse", neighbors=between_neighbors(lot),
        attached=attached, all_buildings=[home, left_shed, right_shed],
        outbuildings=[Outbuilding(1, 64, "garage or shed", 8),
                      Outbuilding(2, 64, "garage or shed", 8)])
    row = next(row for row in findings.results if row.rule == "yard:accessory")
    assert "yards" not in kinds and row.status == "passes"


def test_shed_still_needs_the_side_yard_the_home_needs():
    lot = box(0, 0, 40, 110)
    home = box(8, 15, 32, 55)
    shed = box(1, 95, 9, 103)
    kinds, findings = check(
        lot, home, "RA", home_type="townhouse", neighbors=between_neighbors(lot),
        all_buildings=[home, shed], outbuildings=[Outbuilding(1, 64, "garage or shed", 8)])
    row = next(row for row in findings.results if row.rule == "yard:accessory")
    assert "yards" in kinds and row.status == "fails"


SMALL_LOT = box(0, 0, 50, 100)
SMALL_HOME = box(15, 30, 35, 60)


def _small_lot_garage(x, area, height):
    return _accessory_yards([(box(x, 68, x + 12, 88), area, height)], zone="R-2-5",
                            lot=SMALL_LOT, home=SMALL_HOME)


@pytest.mark.parametrize("x,area,height,expected", [
    (0.9, 200, 10, "close"),
    (0.0, 200, 10, "close"),
    (2.0, 200, 10, "not_checked"),
    (4.0, 253, 10, "close"),
    (4.0, 515, 10, "fails"),
    (4.0, 200, 15, "close"),
    (1.5, 200, 20, "fails"),
])
def test_rear_garage_on_a_small_lot_gets_the_usual_slack(x, area, height, expected):
    _, row = _small_lot_garage(x, area, height)
    assert row.status == expected


def test_shed_just_over_100_sq_ft_is_too_close_to_call():
    _, row = _accessory_yards([(box(0.6, 105, 10.6, 115), 102, 7)])
    assert row.status == "close"


def test_close_garage_lists_a_close_call_and_no_reason():
    kinds, row = _small_lot_garage(0.9, 200, 10)
    findings = _accessory_yards.findings
    assert row.status == "close"
    assert "yards" not in kinds
    assert "yards" in {reason.kind for reason in findings.close_calls}


def test_garage_maybe_in_the_side_yard_and_failing_the_exception_is_close():
    # 400 sq ft is over the 250 sq ft garage limit, but the garage is only
    # just inside the side yard, so it may not be in the yard at all.
    kinds, row = _small_lot_garage(4.5, 400, 10)
    assert row.status == "close"
    assert "yards" not in kinds
    assert "yards" in {reason.kind for reason in _accessory_yards.findings.close_calls}


def test_outbuilding_touching_the_home_stays_not_checked_when_a_little_forward():
    # The shed's front is 1 ft ahead of the home's, within the slack, but it touches
    # the home, so the map can't tell whether it is a separate building at all.
    _, row = _accessory_yards([(box(70, 39, 80, 50), 80, 8)])
    assert row.status == "not_checked"
    assert row.explanation == (
        "The outline touches the home, so the map can't tell if it is detached.")


def test_outbuilding_close_on_both_front_and_side_yard_keeps_both_explanations():
    # A 400 sq ft garage 1 ft ahead of the home's front wall and 4.5 ft from the side
    # lot line, where the side yard needs 7 ft: both are within the slack.
    _, row = _accessory_yards([(box(4.5, 29, 14.5, 49), 400, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "close"
    assert "forward of the main building" in row.explanation
    assert "4.5 ft from the lot line where the left side yard needs 7.0 ft" in row.explanation


def test_outbuilding_a_little_forward_with_no_height_stays_not_checked():
    # 1 ft ahead of the home's front wall is too close to call, but with no height the
    # map can't tell which side yard it needs, so it stays not checked.
    _, row = _accessory_yards([(box(10, 39, 20, 50), 80, None)])
    assert row.status == "not_checked"
    assert row.explanation == (
        "The city has no height for this outbuilding. Its yard can depend on height.")


def test_too_big_garage_says_so_and_shows_the_house_yard():
    _, row = _small_lot_garage(4.0, 515, 10)
    assert row.status == "fails"
    assert "about 515 sq ft, over the 250 sq ft a garage in a side or rear yard may have" in row.explanation
    assert "So it needs the yard a house needs" in row.explanation
    assert row.required == 7


def test_garage_touching_the_line_shows_the_garage_distance():
    _, row = _small_lot_garage(0.0, 200, 10)
    assert row.status == "close"
    assert (row.measured, row.required, row.unit, row.limit) == (0, 1, "ft", "min")
    assert "where a garage must be at least 1 ft away" in row.explanation


def test_garage_a_little_too_big_shows_the_garage_size():
    _, row = _small_lot_garage(4.0, 253, 10)
    assert row.status == "close"
    assert (row.measured, row.required, row.unit) == (253, 250, "sq ft")


def test_shed_a_little_too_big_is_called_a_small_shed():
    _, row = _accessory_yards([(box(0.6, 105, 10.6, 115), 102, 7)])
    assert row.status == "close"
    assert row.explanation.startswith("It may be a small shed allowed in the yard")


def test_historic_lot_says_the_garage_exception_does_not_cover_it():
    _, row = _accessory_yards([(box(2, 110, 22, 130), 300, 10)], historic=True)
    assert row.status == "fails"
    assert "The garage exception doesn't cover lots in the Old and Historic Alexandria" in row.explanation


def test_small_lot_says_the_garage_exception_does_not_cover_it():
    lot, home = box(0, 0, 24, 100), box(5, 20, 19, 60)
    _, row = _accessory_yards([(box(1.5, 70, 11.5, 90), 150, 10)], zone="R-2-5", lot=lot, home=home)
    assert "lots under 2,500 sq ft" in row.explanation
    assert "over the 0 sq ft" not in row.explanation


def test_too_big_garage_with_no_height_still_fails_for_its_size():
    _, row = _small_lot_garage(4.0, 515, None)
    assert row.status == "fails"
    assert "about 515 sq ft" in row.explanation


def test_garage_beside_the_house_is_not_checked():
    # Behind the home's front wall (y=30) but not its back wall (y=60).
    _, row = _accessory_yards([(box(4, 40, 14, 55), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert "The zoning director can approve that spot" in row.explanation


def test_too_big_garage_beside_the_house_still_fails():
    _, row = _accessory_yards([(box(4, 40, 14, 55), 515, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "about 515 sq ft" in row.explanation
    assert "beside the house rather than completely behind it" in row.explanation


def test_garage_in_front_of_the_house_still_fails():
    _, row = _accessory_yards([(box(4, 10, 14, 25), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "forward of the main building" in row.explanation


def test_second_large_outbuilding_outside_the_yards_leaves_the_garage_not_checked():
    # A 200 sq ft garage 4 ft from the side line, and a 200 sq ft studio well inside the lot.
    _, row = _accessory_yards([(box(4, 68, 16, 88), 200, 10), (box(19, 70, 31, 82), 200, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert row.explanation == (
        "The garage exception covers a garage only when it is the only garage on the lot. "
        "The map can't tell whether the lot's other large outbuilding is also a garage.")


def test_two_large_outbuildings_in_yards_cannot_both_be_the_garage():
    _, row = _accessory_yards([(box(4, 68, 16, 88), 200, 10), (box(34, 68, 46, 88), 200, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert ("The garage exception doesn't cover a garage that isn't the only garage on the lot, "
            "and the map gives the exception to another large outbuilding here.") in row.explanation


def test_shed_a_hair_over_the_limit_shows_the_decimal():
    _, row = _accessory_yards([(box(0.6, 105, 10.6, 115), 100.5, 7)])
    assert row.status == "close"
    assert "about 100.5 sq ft, over the 100.0 sq ft a small shed may have" in row.explanation


def test_failing_garage_leaves_out_what_the_map_cannot_see_at_the_lot_line():
    # Too big for the garage exception, so doors or windows 2 ft from the line don't matter.
    _, row = _small_lot_garage(2.0, 515, 10)
    assert row.status == "fails"
    assert "doors or windows" not in row.explanation


def test_garage_nearly_behind_the_back_wall_is_not_checked():
    # Its front edge is 1 ft short of the home's back wall (y=60): no worse than beside it.
    _, row = _accessory_yards([(box(4, 59, 14, 73), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert "The zoning director can approve that spot" in row.explanation


def test_garage_clearly_in_a_yard_keeps_the_exception_over_one_that_may_not_be():
    # A is clearly in the left side yard; B, larger, may not be in the right one at all.
    _, row = _accessory_yards([(box(4, 68, 16, 88), 200, 10), (box(33.4, 68, 45.4, 88), 240, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "close"


def test_large_garage_is_not_called_one_of_several_sheds():
    _, row = _accessory_yards([(box(4, 68, 16, 88), 515, 10), (box(20, 70, 26, 80), 60, 8),
                               (box(27, 70, 33, 80), 60, 8)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "one of several sheds" not in row.explanation


def test_garage_that_may_be_in_the_yard_names_the_limit_it_misses():
    _, row = _small_lot_garage(4.5, 400, 10)
    assert row.status == "close"
    assert "over the 250 sq ft a garage in a side or rear yard may have" in row.explanation


def test_garage_beside_the_house_that_may_be_in_the_yard_is_not_checked():
    _, row = _accessory_yards([(box(4.5, 40, 14.5, 55), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert "The zoning director can approve that spot" in row.explanation
    assert "too close to call" not in row.explanation


def test_garage_beside_the_house_that_may_be_in_the_yard_says_too_close_to_call_once():
    # A little over the garage size limit, and only just inside the side yard.
    _, row = _accessory_yards([(box(4.5, 40, 14.5, 55), 253, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "close"
    assert row.explanation.count("too close to call") == 1
    assert "The zoning director can approve that spot" in row.explanation


def test_the_outbuilding_furthest_over_its_limit_is_the_one_shown():
    # A 102 sq ft shed is 2% over its 100 sq ft limit; a 262 sq ft garage is
    # about 5% over its 250 sq ft limit, so the garage is the closer of the two to failing.
    _, row = _accessory_yards([(box(40, 85, 49, 95), 102, 7), (box(4, 68, 16, 88), 262, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "close"
    assert (row.measured, row.required, row.unit) == (262, 250, "sq ft")


def test_garage_a_hair_in_front_of_the_front_wall_is_too_close_to_call():
    # Its front edge is 0.2 ft ahead of the home's front wall (y=30), within the slack.
    # The director can only approve a spot behind the front wall, so this isn't left unchecked.
    _, row = _accessory_yards([(box(4, 29.8, 14, 45), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "close"
    assert "in front of the house's front wall" in row.explanation
    assert "even the zoning director can't approve" in row.explanation
    assert "The zoning director can approve that spot" not in row.explanation


def test_shed_a_hair_over_the_limit_also_says_the_sheds_together_are_over():
    # A 100.5 sq ft shed in the side yard and a 5 sq ft shed behind the house: as
    # a shed, the first is a little over its own limit and the two total 105.5 sq ft.
    _, row = _accessory_yards([(box(0.6, 105, 10.6, 115), 100.5, 7),
                               (box(45, 90, 47, 92.5), 5, 6)])
    assert row.status == "close"
    assert "about 100.5 sq ft, over the 100.0 sq ft a small shed may have" in row.explanation
    assert "one of several sheds that total about 106 sq ft, over the 100 sq ft allowed in all" \
        in row.explanation


def test_a_height_from_the_laser_scan_is_used_and_said_so():
    lot, home, shed = box(0, 0, 100, 150), box(30, 40, 70, 80), box(4, 120, 13, 129)

    def judged(height, from_scan):
        _, findings = check(lot, home, "R-12", neighbors=between_neighbors(lot),
                            all_buildings=[home, shed], outbuildings=[
                                Outbuilding(1, 65, "garage or shed", height, from_scan)])
        rows = {row.rule: row for row in findings.results}
        return rows["yard:accessory"], rows["accessory_height"], findings

    yard, size, _ = judged(None, False)
    assert yard.status == "not_checked"
    yard, size, _ = judged(8.4, True)
    assert yard.status == size.status == "passes"
    assert "about 8.4 ft to the top of its roof in a federal laser scan" in yard.explanation
    assert "laser scan" in size.explanation
    yard, size, _ = judged(8.4, False)
    assert "laser scan" not in (yard.explanation or "") + (size.explanation or "")
    yard, _, findings = judged(30, True)
    assert yard.status == "fails" and "laser scan" in yard.explanation
    assert not any("laser scan" in reason.text for reason in findings.reasons)
