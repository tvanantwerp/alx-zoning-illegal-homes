"""Height checks for homes whose roofs the laser scan shows."""
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.checks import Home
from alx_zoning_illegal_homes.mapper.heights import FLAT, PITCHED, building_height
from alx_zoning_illegal_homes.mapper.rules import dormers_must_be_wide
from tests.helpers import between_neighbors, check, flat_face, gable_faces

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
    # The RM zone allows 45 ft for a sloped roof.
    _, row, _ = _height_row(height=30, roof=gable_faces(HOUSE, eaves, peak))
    assert row.required == 45 and row.status == status


def test_a_guessed_roof_keeps_5_ft_of_slack():
    # Four stories put the eaves at 42 ft, so this one is measured at 49 ft too.
    _, row, _ = _height_row(height=56, stories=4)
    assert row.measured == 49 and row.status == "close"


def test_a_roof_the_scan_shows_as_flat_is_held_to_the_lower_limit():
    _, row, _ = _height_row(height=50, stories=3, roof=[flat_face(HOUSE, 39)])
    assert row.required == 35 and row.status == "fails"


def test_dormers_that_would_tip_the_answer_make_it_too_close_to_call():
    roof = gable_faces(HOUSE, 38, 50, dormer_share=0.2, dormer_eaves=46)
    kinds, row, findings = _height_row(height=50, roof=roof)
    assert "height" not in kinds and row.status == "close" and row.measured == 44
    assert [close.kind for close in findings.close_calls] == ["height"]
    assert "That would make it about 48 ft, over the 45 ft limit." in row.explanation
    lower = gable_faces(HOUSE, 28, 40, dormer_share=0.2, dormer_eaves=36)
    assert _height_row(height=40, roof=lower)[1].status == "passes"


def test_in_house_zones_only_wide_dormers_count():
    # R-8 allows 30 ft. Halfway to the dormers' eaves is 34 ft, against 28 ft for the main roof.
    wide = gable_faces(HOUSE, 20, 36, dormer_share=0.4, dormer_eaves=32)
    kinds, row, _ = _height_row("R-8", height=36, roof=wide)
    assert "height" in kinds and row.measured == 34
    narrow = gable_faces(HOUSE, 20, 36, dormer_share=0.3, dormer_eaves=32)
    kinds, row, _ = _height_row("R-8", height=36, roof=narrow)
    assert row.status == "passes" and row.measured == 28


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


def test_a_dormer_across_one_whole_side_is_not_that_side_eaves():
    west, _ = gable_faces(HOUSE, 20, 34)
    dormer = flat_face(box(100, 60, 120, 120), 34, slope=14)
    dormer.eaves, dormer.uphill = 29, 180
    home = Home(HOUSE, height=34, roof=[west, dormer])
    plain, counted = building_height(home), building_height(home, count_dormers=True)
    assert plain.height == 27 and plain.other_reading[0] == 31.5
    assert counted.height == 31.5


def test_a_one_way_roof_is_too_close_to_call_when_its_peak_is_over():
    slope = flat_face(HOUSE, 48, slope=30, ends_high=True)
    slope.eaves = 30
    kinds, row, _ = _height_row(height=48, roof=[slope])
    assert "height" not in kinds and row.status == "close" and row.measured == 39
    assert "slopes only one way" in row.explanation and "about 48 ft, over the 45 ft limit" in row.explanation


def test_a_partly_flat_top_is_an_open_question_and_a_mostly_flat_one_is_flat():
    west, _ = gable_faces(HOUSE, 20, 30)
    half = building_height(Home(HOUSE, height=30, roof=[west, flat_face(box(100, 60, 120, 120), 30)]))
    assert half.height == 25 and half.other_reading[0] == 30
    small = gable_faces(box(80, 60, 96, 120), 20, 30)[0]
    mostly = building_height(Home(HOUSE, height=30, roof=[small, flat_face(box(88, 60, 120, 120), 30)]))
    assert mostly.shape == FLAT and mostly.height == 30


def test_a_hip_roof_cut_off_by_a_small_deck_is_not_a_mansard():
    west, east = gable_faces(HOUSE, 20, 30, slope=45)
    deck = flat_face(box(96, 60, 104, 120), 30)
    assert building_height(Home(HOUSE, height=30, roof=[west, east, deck])).height == 25


def test_a_steep_gable_beside_a_lower_flat_roof_is_not_a_mansard():
    west, east = gable_faces(box(80, 60, 104, 120), 14, 33.5, slope=56)
    lower = flat_face(box(104, 60, 120, 120), 31.8)
    assert building_height(Home(HOUSE, height=33, roof=[west, east, lower])).height < 25
