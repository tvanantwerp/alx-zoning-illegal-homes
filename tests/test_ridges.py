"""The 45 ft limit in RM and CD: which way a roof's ridge runs, and how steep the roof is."""
import pytest
from shapely.geometry import LineString, Polygon, box

from alx_zoning_illegal_homes.mapper.analyze import _roof_slope
from alx_zoning_illegal_homes.mapper.checks import Home, LotFacts, check_lot
from alx_zoning_illegal_homes.mapper.heights import PITCHED, building_height
from alx_zoning_illegal_homes.mapper.lot_lines import classify
from alx_zoning_illegal_homes.mapper.ridges import (
    ACROSS, ALONG, neighbors_slope_range, ridge_and_streets, line_angles)
from alx_zoning_illegal_homes.mapper.rules import ZONES
from alx_zoning_illegal_homes.scan.faces import Face
from tests.helpers import MAIN, between_neighbors, check, flat_face, gable_faces

LOT = box(0, 0, 200, 200)
HOUSE = box(80, 60, 120, 120)
CROSS = ("CROSS", LineString([(225, -300), (225, 500)]))


def _roof(faces, outline=HOUSE):
    return building_height(Home(outline, height=30, roof=faces)).tallest


def _hip_faces(shape, eaves, peak, inset):
    """A hip roof whose ridge runs from south to north, stopping `inset` ft short of each end."""
    x0, y0, x1, y1 = shape.bounds
    middle = (x0 + x1) / 2
    south, north = (middle, y0 + inset, peak), (middle, y1 - inset, peak)
    corners = [(x0, y0, eaves), (x1, y0, eaves), (x1, y1, eaves), (x0, y1, eaves)]
    return [Face(Polygon([corners[0], south, north, corners[3]]), 30, 0.0, eaves, peak),
            Face(Polygon([corners[1], south, north, corners[2]]), 30, 180.0, eaves, peak),
            Face(Polygon([corners[0], corners[1], south]), 30, 90.0, eaves, peak),
            Face(Polygon([corners[3], corners[2], north]), 30, 270.0, eaves, peak)]


@pytest.mark.parametrize("ridge,angle", [("north", 90), ("east", 0)])
def test_a_gable_roofs_ridge_direction(ridge, angle):
    roof = _roof(gable_faces(HOUSE, 20, 30, ridge=ridge))
    assert roof.ridge == pytest.approx(angle) and roof.slope == 35


def test_a_hip_roofs_ridge_is_its_level_top_edge():
    assert _roof(_hip_faces(HOUSE, 20, 30, inset=20)).ridge == pytest.approx(90)


def test_a_pyramid_roof_has_no_ridge():
    square = box(80, 60, 120, 100)
    assert _roof(_hip_faces(square, 20, 30, inset=20), square).ridge is None


def test_a_roof_with_ridges_both_ways_has_no_one_direction():
    south, north = box(80, 60, 120, 90), box(80, 90, 120, 120)
    faces = [*gable_faces(south, 20, 30, ridge="east"), *gable_faces(north, 20, 30, ridge="north")]
    assert _roof(faces).ridge is None


def test_half_a_gable_has_its_ridge_at_the_wall_it_shares():
    west, _ = gable_faces(HOUSE, 20, 30)
    assert _roof([west], box(80, 60, 100, 120)).ridge == pytest.approx(90)


def test_a_narrow_part_of_a_home_keeps_the_whole_roofs_ridge():
    sliver = box(80, 60, 120, 66)
    home = Home(HOUSE, height=30, sections=[(HOUSE.difference(sliver), 30), (sliver, 29)],
                roof=gable_faces(HOUSE, 20, 30))
    parts = building_height(home).parts
    assert len(parts) == 2 and all(part.ridge == pytest.approx(90) for part in parts)


def test_a_roof_that_could_count_as_flat_has_no_ridge():
    west, _ = gable_faces(HOUSE, 20, 30, ends_high=True)
    assert _roof([west], box(80, 60, 100, 120)).ridge is None
    assert _roof([flat_face(HOUSE, 30)]).ridge is None


def test_a_bent_street_runs_both_ways():
    bent = LineString([(0, 0), (50, 0.5), (100, 0), (100, 300), (103, 303)])
    assert line_angles(bent) == pytest.approx([0, 90], abs=1)
    assert line_angles(LineString([(0, 0), (0, 4)])) == [90]


def test_the_end_of_a_row_running_back_from_the_street_may_face_a_court():
    # The next home in the row stands behind this one, seen from Main Street.
    behind = box(80, 120, 120, 180)
    roof = gable_faces(HOUSE, 34, 46)
    _, row, _ = _height_row(home_type="townhouse", height=46, roof=roof, attached=behind)
    assert row.status == "passes" and "can't tell whether this roof's ridge runs along the street" in row.explanation
    beside = box(120, 60, 160, 120)
    _, row, _ = _height_row(home_type="townhouse", height=46, roof=roof, attached=beside)
    assert row.status == "fails" and row.required == 35


@pytest.mark.parametrize("ridge,streets,found", [
    (0, [0], ALONG), (172, [2], ALONG), (90, [0], ACROSS), (45, [0], None),
    (90, [0, 90], ALONG), (90, [0, 45], None), (None, [0], None), (90, [], None)])
def test_a_ridge_against_the_streets(ridge, streets, found):
    assert ridge_and_streets(ridge, streets) == found


@pytest.mark.parametrize("slope,neighbors,found", [
    (35, [30, 28], None), (12, [30, 34], (30, 34)), (20, [12, 40], None),
    (39, [30], None), (41, [30], (30, 30)), (12, [], None), (None, [30], None),
    (12, [0, 30, 34], None), (45, [0, 30], (0, 30)), (35, [0, 0], None)])
def test_a_slope_stands_out_only_outside_the_neighbors_range(slope, neighbors, found):
    assert neighbors_slope_range(slope, neighbors) == found


def _height_row(zone="RM", home_type="single", lot=LOT, **options):
    kinds, findings = check(lot, HOUSE, zone, home_type,
                            neighbors=options.pop("neighbors", between_neighbors(lot)), **options)
    return kinds, next(row for row in findings.results if row.rule == "height"), findings


@pytest.mark.parametrize("zone", ["RM", "CD"])
def test_a_ridge_across_the_street_is_held_to_35_ft(zone):
    kinds, row, findings = _height_row(zone, height=46, roof=gable_faces(HOUSE, 34, 46))
    assert "height" in kinds and row.required == 35 and row.measured == 40
    assert "this one's runs across it" in findings.reasons[-1].text
    assert "ridge runs across the street" in row.explanation


def test_a_little_over_35_ft_with_the_ridge_across_is_too_close_to_call():
    kinds, row, _ = _height_row(height=42, roof=gable_faces(HOUSE, 32, 42))
    assert "height" not in kinds and row.status == "close" and row.required == 35


def test_a_ridge_along_the_street_earns_45_ft():
    kinds, row, _ = _height_row(height=46, roof=gable_faces(HOUSE, 34, 46, ridge="east"),
                                neighbor_slopes=[30, 38])
    assert "height" not in kinds and row.status == "passes" and row.required == 45
    assert "runs along the street" in row.explanation
    assert "may be held to" not in row.explanation


def test_a_corner_lots_ridge_may_run_along_either_street():
    corner = between_neighbors(LOT).difference(box(200, -100, 400, 400))
    _, row, _ = _height_row(height=46, roof=gable_faces(HOUSE, 34, 46), streets=[CROSS],
                            neighbors=corner)
    assert row.status == "passes" and row.required == 45


def test_a_slope_unlike_any_neighbors_is_too_close_to_call_over_35_ft():
    roof = gable_faces(HOUSE, 38, 46, slope=15, ridge="east")
    kinds, row, findings = _height_row(height=46, roof=roof, neighbor_slopes=[30, 38])
    assert "height" not in kinds and row.status == "close"
    assert "about 15 degrees" in row.explanation and "30 to 38 degrees" in row.explanation
    assert [call.kind for call in findings.close_calls] == ["height"]
    short = gable_faces(HOUSE, 26, 34, slope=15, ridge="east")
    assert _height_row(height=34, roof=short, neighbor_slopes=[30, 38])[1].status == "passes"


def test_an_unclear_ridge_keeps_45_ft_and_says_it_may_be_35():
    square = _hip_faces(HOUSE, 34, 46, inset=30)
    kinds, row, _ = _height_row(height=46, roof=square)
    assert "height" not in kinds and row.required == 45
    assert "can't tell whether this roof's ridge runs along the street" in row.explanation
    assert "At about 40 ft, it would fail the 35 ft limit." in row.explanation


def test_a_home_addressed_to_a_street_the_map_cannot_find_keeps_45_ft():
    _, row, _ = _height_row(height=46, roof=gable_faces(HOUSE, 34, 46), address_street="MEWS")
    assert row.status == "passes" and row.required == 45
    assert "can't tell whether this roof's ridge runs along the street" in row.explanation


def test_an_older_lot_keeps_its_own_limit_whatever_the_slope():
    lot = box(80, 0, 100, 60)
    home = box(80, 15, 100, 45)
    roof = gable_faces(home, 30, 40, slope=15, ridge="east")
    _, findings = check(lot, home, "RM", neighbors=between_neighbors(lot), height=40, roof=roof,
                        neighbor_slopes=[35, 38])
    row = next(row for row in findings.results if row.rule == "height")
    assert "rule for older lots" in row.explanation and "degrees" not in row.explanation


@pytest.mark.parametrize("ridge", ["north", "east"])
def test_homes_sharing_a_lot_may_face_a_court_so_their_ridges_are_unclear(ridge):
    east = box(140, 60, 180, 120)
    lot = LotFacts(shape=LOT, area=LOT.area, rules=ZONES["RM"], home_type="townhouse",
                   homes=[Home(shape, height=46, floor_area=1000, roof=gable_faces(shape, 34, 46, ridge=ridge))
                          for shape in (HOUSE, east)],
                   lines=classify(LOT, between_neighbors(LOT), [MAIN], "MAIN"),
                   units=2, all_buildings=[HOUSE, east])
    row = next(row for row in check_lot(lot).results if row.rule == "height")
    assert row.status == "passes" and row.required == 45
    assert "can't tell whether this roof's ridge runs along the street" in row.explanation


def test_a_home_at_the_head_of_a_dead_end_is_not_said_to_have_its_ridge_across():
    # The centerline points straight at the lot and stops short of it.
    dead_end = ("COURT", LineString([(100, -400), (100, -60)]))
    lines = classify(LOT, between_neighbors(LOT), [dead_end], "COURT")
    assert lines.primary_street == "COURT"
    lot = LotFacts(shape=LOT, area=LOT.area, rules=ZONES["RM"], home_type="single",
                   homes=[Home(HOUSE, height=46, floor_area=1000,
                               roof=gable_faces(HOUSE, 34, 46, ridge="east"))],
                   lines=lines, units=1, all_buildings=[HOUSE])
    row = next(row for row in check_lot(lot).results if row.rule == "height")
    assert row.status == "passes" and row.required == 45


@pytest.mark.parametrize("lower_peak,required", [(46, 45), (43, 45), (38, 35)])
def test_another_gable_along_the_street_leaves_the_ridge_unclear(lower_peak, required):
    # The main ridge runs across the street, and a second gable's runs along it.
    main, second = box(80, 60, 120, 95), box(80, 95, 120, 120)
    roof = [*gable_faces(main, 34, 46), *gable_faces(second, 30, lower_peak, ridge="east")]
    _, row, _ = _height_row(height=46, roof=roof)
    assert row.required == required


@pytest.mark.parametrize("other_half,required", [(True, 35), (False, 45)])
def test_half_a_gable_runs_across_only_when_the_neighbor_has_the_other_half(other_half, required):
    # Without it, the roof may lean on the neighbor's taller wall.
    half, next_door = box(80, 60, 100, 120), box(100, 60, 120, 120)
    west, east = gable_faces(HOUSE, 34, 46)
    _, findings = check(LOT, half, "RM", "semi", neighbors=between_neighbors(LOT), height=46,
                        attached=next_door, roof=[west],
                        attached_roofs=[east] if other_half else [flat_face(next_door, 50)])
    assert next(row for row in findings.results if row.rule == "height").required == required


def test_a_small_piece_above_the_main_roof_sets_neither_ridge_nor_slope():
    corner, small = box(80, 60, 110, 90), box(80, 60, 95, 75)
    flat = box(80, 75, 120, 120)
    home = Home(HOUSE, height=30, sections=[(HOUSE.difference(corner), 28), (corner, 37)],
                roof=[flat_face(flat, 28), flat_face(box(95, 60, 120, 75), 28),
                      flat_face(small, 38, slope=16)])
    tallest = building_height(home).tallest
    assert tallest.outline.area == corner.area and tallest.shape == PITCHED
    assert tallest.ridge is None and tallest.slope is None


def test_neighbors_gentle_and_flat_roofs_count_when_comparing_slopes():
    assert _roof_slope(gable_faces(HOUSE, 26, 30, slope=9.8), HOUSE) == pytest.approx(9.8)
    assert _roof_slope([flat_face(HOUSE, 30, slope=2)], HOUSE) == 0
    assert _roof_slope([], HOUSE) is None
