"""Height checks for homes whose roofs the laser scan shows."""
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, check_lot
from alx_zoning_illegal_homes.mapper.heights import FLAT, PITCHED, building_height
from alx_zoning_illegal_homes.mapper.lot_lines import classify
from alx_zoning_illegal_homes.mapper.rules import ZONES, dormers_must_be_wide
from tests.helpers import MAIN, between_neighbors, check, flat_face, gable_faces

LOT = box(0, 0, 200, 200)
HOUSE = box(80, 60, 120, 120)


def _height_row(zone="RM", home_type="single", **home):
    kinds, findings = check(LOT, HOUSE, zone, home_type, neighbors=between_neighbors(LOT), **home)
    return kinds, next(row for row in findings.results if row.rule == "height"), findings


def test_the_scan_is_used_over_the_city_and_the_city_figure_is_still_shown():
    kinds, row, _ = _height_row(height=60, stories=3, roof=gable_faces(HOUSE, 20, 30))
    assert "height" not in kinds and row.status == "passes" and row.measured == 25
    assert row.detail == "roof peak 30 ft"
    assert "laser scan from December 2022 shows a sloped roof with eaves about 20 ft up" in row.explanation
    assert "The city's 3D building data puts the peak at about 60 ft instead." in row.explanation


def test_the_city_figure_is_left_out_when_it_agrees():
    _, row, _ = _height_row(height=31, stories=2, roof=gable_faces(HOUSE, 20, 30))
    assert "puts the peak" not in row.explanation


def test_a_home_the_city_has_no_height_for_is_measured():
    _, row, _ = _height_row(height=None, roof=gable_faces(HOUSE, 20, 30))
    assert row.status == "passes" and row.measured == 25


@pytest.mark.parametrize("eaves,peak,status", [
    (40, 50, "passes"), (42, 52, "close"), (43, 53, "close"), (44, 54, "fails")])
def test_a_measured_roof_gets_3_ft_of_slack(eaves, peak, status):
    # The RM zone allows 45 ft for a roof whose ridge runs along the street.
    _, row, _ = _height_row(height=30, roof=gable_faces(HOUSE, eaves, peak, ridge="east"))
    assert row.required == 45 and row.status == status


def test_a_guessed_roof_keeps_5_ft_of_slack():
    # Four stories put the eaves at 42 ft, so this one is measured at 49 ft too.
    _, row, _ = _height_row(height=56, stories=4)
    assert row.measured == 49 and row.status == "close"


def test_a_roof_the_scan_shows_as_flat_is_held_to_the_lower_limit():
    _, row, _ = _height_row(height=50, stories=3, roof=[flat_face(HOUSE, 39)])
    assert row.required == 35 and row.status == "fails"


def test_dormers_that_would_tip_the_answer_make_it_too_close_to_call():
    roof = gable_faces(HOUSE, 38, 50, ridge="east", dormer_width=6, dormer_eaves=46)
    kinds, row, findings = _height_row(height=50, roof=roof)
    assert "height" not in kinds and row.status == "close" and row.measured == 44
    assert [close.kind for close in findings.close_calls] == ["height"]
    assert "That would make it about 48 ft, over the 45 ft limit." in row.explanation
    lower = gable_faces(HOUSE, 28, 40, ridge="east", dormer_width=6, dormer_eaves=36)
    assert _height_row(height=40, roof=lower)[1].status == "passes"


# HOUSE is 60 ft wide along its ridge. R-8 allows 30 ft. Halfway to the dormers' eaves is
# 34 ft, against 28 ft for the main roof.
@pytest.mark.parametrize("width,status,measured", [
    (36, "fails", 34), (20, "close", 28), (15, "close", 28), (10, "passes", 28)])
def test_in_house_zones_only_dormers_surely_over_30_percent_fail(width, status, measured):
    roof = gable_faces(HOUSE, 20, 36, dormer_width=width, dormer_eaves=32)
    kinds, row, _ = _height_row("R-8", height=36, roof=roof)
    assert (row.status, row.measured) == (status, measured)
    assert ("height" in kinds) == (status == "fails")
    assert ("can't say for sure" in row.explanation) == (status == "close")


def test_dormers_are_compared_with_the_whole_roof_not_the_face_they_stand_on():
    west, east = gable_faces(HOUSE, 20, 36)
    # The west side is cut in two by a wing. One 6 ft dormer stands on a 15 ft wide piece.
    south, north = (gable_faces(piece, 20, 36)[0] for piece in (
        box(80, 60, 120, 75), box(80, 95, 120, 120)))
    south.dormer_width, south.dormer_eaves = 6.0, 32.0
    _, row, _ = _height_row("R-8", height=36, roof=[south, north, east])
    assert row.status == "passes" and row.measured == 28
    north.dormer_width, north.dormer_eaves = 24.0, 32.0
    # Both pieces' dormers count together: 30 ft of 60.
    _, row, _ = _height_row("R-8", height=36, roof=[south, north, east])
    assert row.status == "fails" and "about 50% of it" in row.explanation


def test_dormers_are_not_compared_with_a_sliver_of_the_roof():
    sliver = box(80, 60, 85, 72)
    home = Home(HOUSE, height=36, sections=[(HOUSE.difference(sliver), 36), (sliver, 30)],
                roof=gable_faces(HOUSE, 20, 36, dormer_width=10, dormer_eaves=32))
    parts = building_height(home, count_dormers=True).parts
    assert len(parts) == 2 and all(part.height == 28 for part in parts)


def test_the_highest_dormers_decide_where_any_dormer_may_count():
    west, east = gable_faces(HOUSE, 20, 36)
    west.dormer_width, west.dormer_eaves = 20.0, 26.0
    east.dormer_width, east.dormer_eaves = 5.0, 34.0
    [reading] = building_height(Home(HOUSE, height=36, roof=[west, east])).other_readings
    assert reading.height == 35


@pytest.mark.parametrize("historic,status", [(False, "fails"), (True, "close")])
def test_the_historic_districts_decide_which_dormer_rule_applies(historic, status):
    # RB allows 30 ft. The main roof is measured at 28 ft and its dormers at 34 ft.
    roof = gable_faces(HOUSE, 20, 36, dormer_width=36, dormer_eaves=32)
    _, row, _ = _height_row("RB", height=36, roof=roof, historic=historic)
    assert row.status == status


@pytest.mark.parametrize("zone,home_type,historic,wide", [
    ("R-8", "single", True, True), ("RB", "semi", False, True), ("RA", "townhouse", False, False),
    ("RB", "single", True, False), ("RM", "single", False, False)])
def test_which_homes_need_wide_dormers(zone, home_type, historic, wide):
    assert dormers_must_be_wide(zone, home_type, historic) == wide


def test_each_part_is_measured_from_the_faces_over_it():
    main, wing = box(0, 0, 30, 40), box(30, 0, 50, 40)
    home = Home(box(0, 0, 50, 40), height=40, sections=[(main, 40), (wing, 18)], stories=2,
                roof=[*gable_faces(main, 20, 30), flat_face(wing, 12)])
    parts = {part.outline.bounds[0]: part for part in building_height(home).parts}
    assert (parts[0].shape, parts[0].height) == (PITCHED, 25)
    assert (parts[30].shape, parts[30].height) == (FLAT, 12)


def test_a_part_with_no_faces_over_it_is_guessed_but_not_above_the_measured_peak():
    main, wing = box(0, 0, 30, 40), box(30, 0, 50, 40)
    home = Home(box(0, 0, 50, 40), height=60, sections=[(main, 40), (wing, 60)], stories=2,
                roof=gable_faces(main, 20, 30))
    found = building_height(home)
    assert found.peak == 30
    assert [part.measured for part in found.parts].count(False) == 1


def test_a_strip_of_the_main_roof_over_a_low_wing_does_not_raise_it():
    # The city draws the wing 3 ft too far into the main house.
    main, wing = box(0, 0, 27, 40), box(27, 0, 40, 40)
    home = Home(box(0, 0, 40, 40), height=30, sections=[(main, 30), (wing, 12)], stories=2,
                roof=[flat_face(box(0, 0, 30, 40), 30), flat_face(box(30, 0, 40, 40), 12)])
    assert sorted(part.height for part in building_height(home).parts) == [12, 30]


def test_a_small_tower_mapped_as_its_own_part_is_held_to_the_main_roof():
    house, tower = box(0, 0, 40, 40), box(10, 10, 20, 20)
    main = house.difference(tower)
    home = Home(house, height=30, sections=[(main, 30), (tower, 38)],
                roof=[*gable_faces(house, 20, 30), flat_face(tower, 38)])
    found = building_height(home)
    assert found.height == 25 and all(part.eaves == 20 for part in found.parts)


def test_a_chimney_or_tower_does_not_set_a_house_height():
    house, tower = box(0, 0, 40, 50), box(0, 0, 10, 20)
    faces = [flat_face(house.difference(tower), 30), flat_face(tower, 38)]
    assert building_height(Home(house, height=38, roof=faces)).height == 30
    low_bump = [flat_face(house.difference(tower), 30), flat_face(tower, 31.5)]
    assert building_height(Home(house, height=38, roof=low_bump)).height == 30


def test_small_enclosed_penthouses_do_not_count_on_an_apartment_building():
    block, penthouse = box(0, 0, 100, 100), box(30, 30, 70, 75)
    faces = [flat_face(block, 60), flat_face(penthouse, 70)]
    found = building_height(Home(block, height=70, roof=faces), apartment=True)
    assert found.height == 60 and "section 6-403(B)" in found.why
    against_wall = [flat_face(block, 60), flat_face(box(0, 30, 40, 75), 70)]
    assert building_height(Home(block, height=70, roof=against_wall), apartment=True).height == 70


def test_shed_dormer_faces_do_not_raise_the_eaves():
    # A shed dormer's own face reaches the ridge, but its low edge isn't the roof's eaves.
    west, east = gable_faces(HOUSE, 20, 30)
    dormer = flat_face(box(88, 70, 99, 90), 30, slope=12)
    dormer.eaves = 27
    found = building_height(Home(HOUSE, height=30, roof=[west, east, dormer]))
    assert found.height == 25


def test_a_side_that_may_be_one_wide_dormer_is_never_a_sure_one():
    west, _ = gable_faces(HOUSE, 20, 34)
    dormer = flat_face(box(100, 60, 120, 120), 34, slope=14)
    dormer.eaves, dormer.uphill = 29, 180
    home = Home(HOUSE, height=34, roof=[west, dormer])
    for count_dormers in (True, False):
        found = building_height(home, count_dormers=count_dormers)
        assert found.height == 27 and [each.height for each in found.other_readings] == [31.5]


def test_a_wing_turned_sideways_is_not_a_dormer():
    west, east = gable_faces(HOUSE, 20, 34, slope=37)
    wing = flat_face(box(80, 80, 100, 92), 33, slope=28)
    wing.eaves, wing.uphill = 29, 90
    found = building_height(Home(HOUSE, height=34, roof=[west, east, wing]), count_dormers=True)
    assert found.height < 29 and not found.other_readings and found.tallest.dormer_share == 0


def test_a_slope_only_a_little_gentler_than_the_other_side_is_not_a_dormer():
    west, _ = gable_faces(HOUSE, 20, 34, slope=35)
    _, east = gable_faces(HOUSE, 26, 34, slope=30)
    found = building_height(Home(HOUSE, height=34, roof=[west, east]))
    assert found.height == 28.5 and not found.other_readings


def test_a_one_way_roof_is_held_to_the_flat_roof_limit_as_a_question():
    slope = flat_face(HOUSE, 40, slope=20, ends_high=True)
    slope.eaves = 26
    kinds, row, _ = _height_row(height=40, roof=[slope])
    assert "height" not in kinds and row.status == "close" and row.measured == 33
    assert "slopes only one way" in row.explanation
    assert "about 40 ft, over the 35 ft limit" in row.explanation


@pytest.mark.parametrize("slope,status", [(3, "fails"), (6, "close"), (9.8, "close"), (12, "passes")])
def test_a_gentle_gable_is_not_failed_as_a_flat_roof(slope, status):
    # Read as flat, 41 ft is over the RM zone's 35 ft. Read as a gable, 39.5 ft is under 45.
    kinds, row, _ = _height_row(height=41, roof=gable_faces(HOUSE, 38, 41, slope=slope, ridge="east"))
    assert row.status == status and ("height" in kinds) == (status == "fails")


def test_a_gentle_one_way_slope_is_a_question_and_a_drained_flat_roof_is_not():
    def row(slope):
        face = flat_face(HOUSE, 41, slope=slope)
        face.eaves = 36
        return _height_row(height=41, roof=[face])[1]
    assert row(8).status == "close" and "slopes so gently" in row(8).explanation
    assert row(4).status == "fails"


def test_a_partly_flat_top_is_an_open_question_and_a_mostly_flat_one_is_flat():
    west, _ = gable_faces(HOUSE, 20, 30)
    half = building_height(Home(HOUSE, height=30, roof=[west, flat_face(box(100, 60, 120, 120), 30)]))
    assert half.height == 25
    assert [(each.height, each.flat) for each in half.other_readings] == [(30, True)]
    small = gable_faces(box(80, 60, 96, 120), 20, 30)[0]
    mostly = building_height(Home(HOUSE, height=30, roof=[small, flat_face(box(88, 60, 120, 120), 30)]))
    assert mostly.shape == FLAT and mostly.height == 30


def test_a_flat_deck_behind_a_sloped_rim_may_be_a_flat_roof():
    rim = flat_face(box(80, 60, 120, 72), 44, slope=54)
    rim.eaves = 35
    _, row, _ = _height_row(height=44, roof=[rim, flat_face(box(80, 72, 120, 120), 37)])
    assert row.status == "close" and "mostly flat roof with a sloped edge" in row.explanation
    assert "over the 35 ft limit" in row.explanation


def test_a_hip_roof_cut_off_by_a_small_deck_is_not_a_mansard():
    west, east = gable_faces(HOUSE, 20, 30, slope=45)
    deck = flat_face(box(96, 60, 104, 120), 30)
    assert building_height(Home(HOUSE, height=30, roof=[west, east, deck])).height == 25


def test_a_steep_gable_beside_a_lower_flat_roof_is_not_a_mansard():
    west, east = gable_faces(box(80, 60, 104, 120), 14, 33.5, slope=56)
    lower = flat_face(box(104, 60, 120, 120), 31.8)
    assert building_height(Home(HOUSE, height=33, roof=[west, east, lower])).height < 25


def test_a_small_tower_does_not_set_the_height_of_one_lots_slice():
    # The tower covers 5% of the building but a third of this lot's piece of it.
    building, piece, tower = box(0, 0, 100, 20), box(0, 0, 15, 20), box(0, 0, 10, 10)
    faces = [flat_face(building.difference(tower), 30), flat_face(tower, 44)]
    assert building_height(Home(piece, height=30, roof=faces)).height == 30


def test_a_yard_that_passes_only_under_one_reading_is_too_close_to_call():
    # R-8 needs a rear yard as deep as the home is tall. The house stands 28 ft from the back.
    lot = box(0, 0, 200, 148)
    def rear(**dormers):
        _, findings = check(lot, HOUSE, "R-8", neighbors=between_neighbors(lot), height=30,
                            roof=gable_faces(HOUSE, 18, 32, **dormers))
        return next(row for row in findings.results if row.rule == "yard:rear"), findings
    plain, _ = rear()
    assert plain.status == "passes"
    unsure, findings = rear(dormer_width=20, dormer_eaves=31)
    assert unsure.status == "close" and unsure.required == 31.5
    assert "needs a yard of about 32 ft" in unsure.explanation or "about 31.5" in unsure.explanation
    [close] = [each for each in findings.close_calls if each.kind == "yards"]
    assert "measuring error" not in close.text and close.text == unsure.explanation


def test_height_near_the_street_uses_the_other_reading_too():
    # The front wall is 25 ft from the street's center, so 50 ft is allowed there.
    lot, home = box(0, 0, 100, 150), box(30, 0, 70, 60)
    def street(**dormers):
        _, findings = check(lot, home, "RC", home_type="multi", units=20, height=55,
                            neighbors=between_neighbors(lot),
                            roof=gable_faces(home, 40, 56, **dormers))
        return next(row for row in findings.results if row.rule == "height_near_street")
    assert street().status == "passes"
    row = street(dormer_width=8, dormer_eaves=52)
    assert row.status == "close" and row.measured == 54
    assert "over the 50 ft limit" in row.explanation


def _two_homes(first, second, **guessed):
    east = box(140, 60, 180, 120)
    lot = LotFacts(shape=LOT, area=LOT.area, rules=ZONES["RM"], home_type="single",
                   homes=[Home(HOUSE, **({"height": 30} | guessed), floor_area=1000, roof=first(HOUSE)),
                          Home(east, height=30, floor_area=1000, roof=second(east))],
                   lines=classify(LOT, between_neighbors(LOT), [MAIN], "MAIN"),
                   units=2, all_buildings=[HOUSE, east])
    return next(row for row in check_lot(lot).results if row.rule == "height")


def test_the_row_describes_the_home_that_raises_the_question():
    row = _two_homes(lambda shape: gable_faces(shape, 40, 49, ridge="east"),
                     lambda shape: gable_faces(shape, 36, 48, ridge="east", dormer_width=6, dormer_eaves=46))
    assert row.status == "close" and row.buildings == [1] and row.measured == 42
    assert "about 47 ft" in row.explanation


def test_of_two_questions_the_one_furthest_over_is_shown():
    row = _two_homes(lambda shape: gable_faces(shape, 38, 50, ridge="east", dormer_width=6, dormer_eaves=42),
                     lambda shape: gable_faces(shape, 36, 50, ridge="east", dormer_width=6, dormer_eaves=48))
    assert row.buildings == [1] and "about 49 ft" in row.explanation


def test_a_clear_break_is_not_hidden_by_a_guessed_height_further_over():
    # 49.5 ft guessed is within 5 ft of the limit. 48.5 ft measured is more than 3 ft over.
    row = _two_homes(lambda shape: [], lambda shape: gable_faces(shape, 43, 54), height=57, stories=4)
    assert row.status == "fails" and row.buildings == [1]


def test_the_rear_neighbor_rule_uses_a_measured_roofs_peak():
    lot, front, rear = box(0, 0, 50, 100), box(5, 10, 45, 40), box(5, 40, 45, 90)
    _, findings = check(lot, front.union(rear), "KR", home_type="multi", units=3,
                        neighbors=between_neighbors(lot), sections=[(front, 20), (rear, 10)],
                        residential_abutters=box(0, 100, 50, 150),
                        roof=[*gable_faces(front, 30, 55), flat_face(rear, 10)])
    row = next(row for row in findings.results if row.rule == "height_at_rear")
    assert row.measured == 55 and row.status == "fails"
