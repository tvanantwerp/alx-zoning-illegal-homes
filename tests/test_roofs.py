"""Tests for splitting a home's roof into faces and keeping them in a table."""
import geopandas as gpd
import numpy as np
import pytest
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper import analyze
from alx_zoning_illegal_homes.mapper.checks import Home
from alx_zoning_illegal_homes.mapper.heights import FLAT, PITCHED, building_height
from alx_zoning_illegal_homes.scan import collect, faces, roofs
from alx_zoning_illegal_homes.scan.measure import CLEAR, NO_GROUND, NOT_THERE
from alx_zoning_illegal_homes.scan.tiles import BUILDING, GROUND, UNASSIGNED

HOUSE = box(100, 100, 130, 140)
SEA_LEVEL = 50.0


def _points(shape, height, kind=BUILDING, spacing=0.6):
    """Points over a shape. `height` is feet above the ground, or a function of x and y."""
    west, south, east, north = shape.bounds
    x, y = (each.ravel() for each in np.meshgrid(np.arange(west + spacing / 2, east, spacing),
                                                 np.arange(south + spacing / 2, north, spacing)))
    inside = shapely.contains_xy(shape, x, y)
    x, y = x[inside], y[inside]
    z = height(x, y) if callable(height) else np.full(len(x), float(height))
    return np.column_stack([x, y, z + SEA_LEVEL, np.full(len(x), kind), np.ones(len(x))])


def _yard(around=HOUSE, height=0):
    return _points(around.buffer(15).difference(around), height, GROUND)


def _gable(x, _y):
    """Eaves 20 ft up along the long sides of HOUSE and a ridge at 30 ft."""
    return 30 - np.abs(x - 115) * 10 / 15


def _hip(x, y):
    inward = np.minimum.reduce([x - 100, 130 - x, y - 100, 140 - y])
    return 20 + inward * 10 / 15


def _measure(*points, outline=HOUSE):
    return roofs.measure_roof(outline, np.vstack([_yard(outline), *points]))


def _height(roof, outline=HOUSE, **options):
    return building_height(Home(outline, roof=roof.faces), **options)


def test_gable_roof_has_two_faces_with_measured_eaves_and_ridge():
    roof = _measure(_points(HOUSE, _gable))
    assert roof.reading == CLEAR and len(roof.faces) == 2
    assert roof.ground == pytest.approx(SEA_LEVEL)
    for face in roof.faces:
        assert face.slope == pytest.approx(33.7, abs=1)
        assert face.eaves == pytest.approx(20, abs=0.6) and face.top == pytest.approx(30, abs=0.6)
        assert not face.ends_high
    assert sorted(round(face.uphill) % 360 for face in roof.faces) == pytest.approx([0, 180], abs=2)
    found = _height(roof)
    assert found.shape == PITCHED and found.measured
    assert found.height == pytest.approx(25, abs=0.5)


def test_hip_roof_has_four_faces_that_fill_the_outline_and_share_corners():
    roof = _measure(_points(HOUSE, _hip))
    assert len(roof.faces) == 4
    shapes = [face.shape for face in roof.faces]
    assert shapely.union_all(shapes).area == pytest.approx(HOUSE.area, rel=0.01)
    assert sum(shape.area for shape in shapes) == pytest.approx(HOUSE.area, rel=0.01)
    heights = {}
    for x, y, z in shapely.get_coordinates(shapes, include_z=True):
        heights.setdefault((round(x, 1), round(y, 1)), set()).add(round(z, 3))
    assert all(len(found) == 1 for found in heights.values())


def test_a_turned_house_reads_the_same():
    turned = rotate(HOUSE, 30, origin=(115, 120))
    points = _points(HOUSE, _gable)
    points[:, :2] = shapely.get_coordinates(
        rotate(shapely.multipoints(points[:, :2]), 30, origin=(115, 120)))
    roof = _measure(points, outline=turned)
    assert _height(roof, turned).height == pytest.approx(25, abs=0.5)
    assert sorted(round(face.uphill) for face in roof.faces) == pytest.approx([30, 210], abs=2)


def test_flat_roof_with_a_little_drainage_is_measured_at_its_top():
    found = _height(_measure(_points(HOUSE, lambda x, y: 30 + (y - 100) / 40)))
    assert found.shape == FLAT and found.height == pytest.approx(31, abs=0.3)


def test_ground_is_averaged_along_the_walls_on_a_slope():
    # The ground falls 8 ft from the front of the house to the back.
    points = np.vstack([_yard(height=lambda x, y: (120 - y) / 5), _points(HOUSE, 30)])
    assert roofs.measure_roof(HOUSE, points).ground == pytest.approx(SEA_LEVEL, abs=0.4)


def test_a_strip_of_the_neighbors_taller_roof_is_left_out():
    strip = box(127, 100, 145, 140)
    roof = _measure(_points(box(100, 100, 127, 140), 25), _points(strip, 33))
    assert _height(roof).peak == pytest.approx(25, abs=0.3)


def test_branches_over_part_of_a_roof_do_not_raise_it():
    random = np.random.default_rng(3)
    under = box(100, 100, 109, 109)
    roof = _measure(_points(HOUSE.difference(under), _gable),
                    _points(under, lambda x, y: random.uniform(28, 45, len(x)), UNASSIGNED))
    assert roof.reading == CLEAR
    assert _height(roof).height == pytest.approx(25, abs=0.6)


def test_treetops_are_not_taken_for_a_roof():
    random = np.random.default_rng(5)
    corner = box(100, 100, 112, 110)
    # A dense crown whose top is smooth, with most points scattered below it.
    scattered = _points(corner, lambda x, y: random.uniform(25, 58, len(x)), UNASSIGNED, 0.4)
    roof = _measure(_points(HOUSE, _gable), _points(corner, 60, UNASSIGNED), scattered)
    assert max(face.top for face in roof.faces) < 32
    # One that no pulse got through, floating over the roof.
    roof = _measure(_points(HOUSE.difference(corner), _gable), _points(corner, 60, UNASSIGNED))
    assert max(face.top for face in roof.faces) < 32


def test_treetops_at_several_heights_are_all_dropped():
    low, high = box(100, 100, 112, 106), box(100, 106, 112, 112)
    roof = _measure(_points(HOUSE.difference(box(100, 100, 112, 112)), _gable),
                    _points(low, 60, UNASSIGNED), _points(high, 66, UNASSIGNED))
    assert max(face.top for face in roof.faces) < 32


def test_ground_seen_along_only_a_little_of_the_walls_is_not_trusted():
    corner = _points(box(85, 85, 99, 104), 0, GROUND)
    points = np.vstack([corner, _points(HOUSE, _gable)])
    assert roofs.measure_roof(HOUSE, points).reading == NO_GROUND


def test_bare_ground_or_no_ground_is_not_a_clear_reading():
    assert _measure(_points(HOUSE, 0, GROUND)).reading == NOT_THERE
    assert roofs.measure_roof(HOUSE, _points(HOUSE, _gable)).reading == NO_GROUND


def _dormered(width):
    """The gable with a flat-topped dormer on its west side, its front wall 5 ft in from the eaves."""
    dormer = box(105, 120 - width / 2, 113, 120 + width / 2)
    return [_points(HOUSE.difference(dormer), _gable), _points(dormer, 28.2)]


def test_wide_dormers_count_only_where_asked_and_are_noted_elsewhere():
    roof = _measure(*_dormered(20))
    assert max(face.dormer_width for face in roof.faces) == pytest.approx(20, abs=2)
    plain, counted = _height(roof), _height(roof, count_dormers=True)
    assert plain.height == pytest.approx(25, abs=0.6)
    [reading] = plain.other_readings
    assert reading.height == pytest.approx(29, abs=0.6) and not reading.flat
    assert counted.height == pytest.approx(29, abs=0.6) and not counted.other_readings
    assert "dormers wider than 30%" in counted.why
    assert counted.tallest.dormer_share == pytest.approx(0.5, abs=0.06)


def test_narrow_dormers_do_not_count():
    found = _height(_measure(*_dormered(6)), count_dormers=True)
    assert found.height == pytest.approx(25, abs=0.6) and not found.other_readings


@pytest.mark.parametrize("shift", [0, 0.5, 1.0])
def test_a_cross_gable_flush_with_the_wall_is_not_a_dormer(shift):
    # A 45 degree roof rises as much as one square is wide, so the grid's place matters most here.
    def roof(x, y):
        main = 35 - np.abs(x - 115 - shift)
        cross = 32 - np.abs(y - 120)
        return np.where((x < 115) & (np.abs(y - 120) < 7), np.maximum(main, cross), main)
    house = translate(HOUSE, shift)
    measured = _measure(_points(house, roof), outline=house)
    assert all(face.dormer_width == 0 for face in measured.faces)


def test_gambrel_roof_is_measured_halfway_up_its_upper_slope():
    def gambrel(x, _y):
        inward = 15 - np.abs(x - 115)
        return np.where(inward < 5, 14 + inward * 2, 24 + (inward - 5) * 0.4)
    found = _height(_measure(_points(HOUSE, gambrel)))
    assert "gambrel" in found.why
    assert found.height == pytest.approx(26, abs=0.6)


def test_mansard_roof_is_measured_at_its_top():
    def mansard(x, y):
        inward = np.minimum.reduce([x - 100, 130 - x, y - 100, 140 - y])
        return np.minimum(20 + inward * 1.8, 30)
    found = _height(_measure(_points(HOUSE, mansard)))
    assert found.shape == FLAT and found.height == pytest.approx(30, abs=0.3)


def test_a_roof_that_slopes_one_way_may_be_measured_at_its_highest_point():
    found = _height(_measure(_points(HOUSE, lambda x, y: 20 + (x - 100) / 3)))
    assert found.height == pytest.approx(25, abs=0.5)
    [reading] = found.other_readings
    assert reading.height == pytest.approx(30, abs=0.5) and reading.flat
    assert "slopes only one way" in reading.why


def test_a_gable_with_one_nearly_flat_side_is_not_a_one_way_roof():
    def lopsided(x, _y):
        return np.where(x < 118, 20 + (x - 100) * 0.5, 29 - (x - 118) * 0.07)
    found = _height(_measure(_points(HOUSE, lopsided)))
    assert found.height == pytest.approx(24.5, abs=0.6)
    assert not any("one way" in reading.why for reading in found.other_readings)


def test_half_of_a_gable_shared_with_a_neighbor_is_still_a_gable():
    half = box(100, 100, 115, 140)
    neighbor = box(115, 100, 130, 140)
    points = np.vstack([_yard(), _points(half, _gable), _points(neighbor, _gable)])
    roof = roofs.measure_roof(half, points)
    found = _height(roof, half)
    assert found.height == pytest.approx(25, abs=0.6) and not found.other_readings


def _homes(shapes, **columns):
    return gpd.GeoDataFrame({"is_home": True, "YEARBLT": 1950.0, **columns}, index=range(len(shapes)),
                            geometry=list(shapes), crs="EPSG:2283")


def _measured(shape):
    roof = _measure(_points(shape, _gable), outline=shape)
    return (shape.centroid.x, shape.centroid.y, shape.area, roof.faces)


def test_faces_survive_the_table(tmp_path):
    path = tmp_path / "faces.jsonl.xz"
    home = _measured(HOUSE)
    faces.write_faces([home, (0.0, 0.0, 5.0, [])], path)
    first = path.read_bytes()
    faces.write_faces([home], path)
    assert path.read_bytes() == first
    [(x, y, area, read)] = faces.read_faces(path)
    assert (x, y, area) == home[:3] and len(read) == len(home[3])
    before, after = _height(roofs.Roof(CLEAR, faces=home[3])), _height(roofs.Roof(CLEAR, faces=read))
    assert after.height == pytest.approx(before.height, abs=0.1)
    assert all(face.shape.has_z and face.shape.is_valid for face in read)


def test_homes_redrawn_or_built_since_the_scan_get_no_roof():
    away = [translate(HOUSE, 200 * i) for i in range(5)]
    table = [(shape.centroid.x, shape.centroid.y, shape.area, ["a roof"]) for shape in away]
    now = [away[0], away[1].buffer(3), *away[2:]]
    found = faces.add_roofs(_homes(now, YEARBLT=[1950, 1950, 2022, None, 2021]), table)
    assert found["roof"].tolist() == [["a roof"], [], [], ["a roof"], ["a roof"]]
    sheds = faces.add_roofs(_homes(now[:1], is_home=False), table)
    assert sheds["roof"].tolist() == [[]]


def test_command_measures_homes_face_by_face(monkeypatch):
    points = np.vstack([_yard(), _points(HOUSE, _gable)])
    monkeypatch.setattr(collect, "tiles_over", lambda shapes, cube: ["0-0-0-0"])
    monkeypatch.setattr(collect, "scan_cube", lambda: (-1e9, -1e9, 2e9))
    monkeypatch.setattr(collect, "read_points", lambda names, bounds: points)
    homes = _homes([HOUSE], BTYPE="Detached house", height=[38.0], sections=[[(HOUSE, 38.0)]])
    table, measured = collect.measure_all(homes, workers=1)
    row = table.iloc[0]
    assert row["scan_height"] == pytest.approx(30, abs=0.6) and row["label"] == "differs"
    assert row["eaves"] == pytest.approx(20, abs=0.6) and row["shape"] == PITCHED
    assert row["ordinance_height"] == pytest.approx(25, abs=0.6)
    assert len(measured) == 1 and len(measured[0][3]) == 2


def test_the_map_build_gives_homes_their_roofs(monkeypatch):
    home = _measured(HOUSE)
    buildings = _homes([HOUSE], BTYPE="Detached house", height=[38.0], height_from_scan=False,
                       sections=[[]], STORIES=2.0, BSIZE=1000.0, BUNITS=1.0, share=1.0,
                       footprint=HOUSE.area, ground_floor_retail=None)
    monkeypatch.setattr(analyze.loader, "load_buildings", lambda: buildings)
    monkeypatch.setattr(faces, "read_faces", lambda: [home])
    loaded = analyze._load_buildings()
    built = analyze._home(loaded.iloc[0], [], 0)
    assert building_height(built).height == pytest.approx(25, abs=0.5)
