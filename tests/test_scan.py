"""Tests for measuring buildings from the laser scan and using the results."""
import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.affinity import translate
from shapely.geometry import box

from alx_zoning_illegal_homes.scan import collect, heights, measure, tiles
from alx_zoning_illegal_homes.scan.tiles import BUILDING, GROUND, UNASSIGNED

SHED = box(100, 100, 112, 120)
GROUND_HEIGHT = 50.0


def _grid(shape, spacing=0.5):
    west, south, east, north = shape.bounds
    x, y = np.meshgrid(np.arange(west + spacing / 2, east, spacing),
                       np.arange(south + spacing / 2, north, spacing))
    x, y = x.ravel(), y.ravel()
    inside = shapely.contains_xy(shape, x, y)
    return x[inside], y[inside]


def _points(shape, height, kind=UNASSIGNED, ended=1, spacing=0.5):
    """Points over a shape. `height` is feet above the ground, or a function of x and y."""
    x, y = _grid(shape, spacing)
    z = height(x, y) if callable(height) else np.full(len(x), float(height))
    return np.column_stack([x, y, z + GROUND_HEIGHT, np.full(len(x), kind),
                            np.full(len(x), ended)])


def _yard(around=SHED):
    return _points(around.buffer(15).difference(around), 0, GROUND)


def _gable(x, _y):
    """A ridge 12 ft up along the middle of SHED, falling to 9 ft at its long sides."""
    return 12 - np.abs(x - 106) / 2


def _branches(shape, low, high, ended, seed=1):
    random = np.random.default_rng(seed)
    return _points(shape, lambda x, y: random.uniform(low, high, len(x)), ended=ended)


def test_flat_roof():
    found = measure.measure(SHED, np.vstack([_yard(), _points(SHED, 9)]))
    assert found.reading == measure.CLEAR
    assert found.height == pytest.approx(9)
    assert found.ground == pytest.approx(GROUND_HEIGHT)


def test_sloped_roof_is_measured_near_its_ridge():
    found = measure.measure(SHED, np.vstack([_yard(), _points(SHED, _gable)]))
    assert found.reading == measure.CLEAR
    assert 11 <= found.height <= 12


def test_branches_that_let_the_laser_through_are_ignored():
    found = measure.measure(SHED, np.vstack([
        _yard(), _points(SHED, _gable), _branches(SHED, 18, 35, ended=0),
        _branches(box(100, 100, 104, 104), 18, 35, ended=1)]))
    assert found.reading == measure.CLEAR
    assert 11 <= found.height <= 12


def test_roof_half_hidden_by_branches_is_not_trusted():
    hidden, seen = box(100, 100, 106, 120), box(106, 100, 112, 120)
    found = measure.measure(SHED, np.vstack([
        _yard(), _points(seen, _gable), _branches(hidden, 17, 30, ended=1)]))
    assert found.reading == measure.NO_CLEAR_ROOF and found.height is None


def test_bare_ground_under_a_tree_is_no_building():
    found = measure.measure(SHED, np.vstack([
        _yard(), _points(SHED, 0, GROUND), _branches(SHED, 15, 30, ended=0)]))
    assert found.reading == measure.NOT_THERE and found.height is None


def test_new_building_bigger_than_the_one_scanned_is_not_trusted():
    old = box(100, 100, 112, 110)
    found = measure.measure(SHED, np.vstack([
        _yard(), _points(old, 9), _points(SHED.difference(old), 0, GROUND)]))
    assert found.reading == measure.NOT_THERE


def test_pulses_that_slip_under_the_eaves_do_not_hide_the_roof():
    edge = SHED.difference(SHED.buffer(-2.5))
    found = measure.measure(SHED, np.vstack([
        _yard(), _points(SHED, 9), _points(edge, 0, GROUND, spacing=1)]))
    assert found.reading == measure.CLEAR
    assert found.height == pytest.approx(9)


def test_missing_ground_or_missing_roof_points_give_no_height():
    no_ground = measure.measure(SHED, _points(SHED, 9))
    assert no_ground.reading == measure.NO_GROUND and no_ground.height is None
    no_roof = measure.measure(SHED, _yard())
    assert no_roof.reading == measure.FEW_POINTS and no_roof.height is None
    sliver = box(100, 100, 102, 120)
    assert measure.measure(sliver, np.vstack([_yard(sliver), _points(sliver, 9)])
                           ).reading == measure.FEW_POINTS


def test_ground_is_taken_near_the_building_on_a_slope():
    slope = _points(SHED.buffer(15).difference(SHED), lambda x, y: (y - 110) / 5, GROUND)
    found = measure.measure(SHED, np.vstack([slope, _points(SHED, 9)]))
    assert found.ground == pytest.approx(GROUND_HEIGHT, abs=0.3)
    assert found.height == pytest.approx(9, abs=0.3)


def test_only_tiles_over_buildings_are_listed_and_index_pages_are_followed():
    cube = (0, 0, 100)
    pages = {
        "0-0-0-0": {"0-0-0-0": 5, "1-0-0-0": -1, "1-1-1-0": 9, "1-0-0-1": 0},
        "1-0-0-0": {"1-0-0-0": 7, "2-0-0-0": 3, "2-1-1-0": 4},
    }
    assert tiles.tiles_over([box(1, 1, 5, 5)], cube, pages.__getitem__) == [
        "0-0-0-0", "1-0-0-0", "2-0-0-0"]


def test_download_skips_tiles_already_here_and_tries_again(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "SCAN_DIR", tmp_path)
    monkeypatch.setattr(tiles, "RETRY_WAIT", 0)
    asked = []

    def flaky(url, destination):
        asked.append(url.rsplit("/", 1)[1])
        if len(asked) == 1:
            raise tiles.requests.ConnectionError("dropped")
        destination.write_bytes(b"points")

    monkeypatch.setattr(tiles, "download_file", flaky)
    assert tiles.download_tiles(["1-0-0-0"]) == 1
    assert tiles.download_tiles(["1-0-0-0"]) == 0
    assert asked == ["1-0-0-0.laz", "1-0-0-0.laz"]


def test_a_dropped_index_download_is_tried_again(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "SCAN_DIR", tmp_path)
    monkeypatch.setattr(tiles, "RETRY_WAIT", 0)
    asked = []

    def flaky(url, destination):
        asked.append(url)
        if len(asked) == 1:
            raise tiles.requests.ConnectionError("dropped")
        destination.write_text(json.dumps({"bounds": [0, 0, 0, 100, 100, 100]}))

    monkeypatch.setattr(tiles, "download_file", flaky)
    assert tiles.scan_cube() == (0, 0, 100)
    assert len(asked) == 2


def test_reading_a_tile_keeps_roofs_marked_as_buildings_and_drops_noise(tmp_path, monkeypatch):
    laspy = pytest.importorskip("laspy")
    monkeypatch.setattr(tiles, "SCAN_DIR", tmp_path)
    tile = laspy.create(point_format=1)
    tile.header.scales = [0.001, 0.001, 0.001]
    tile.header.offsets = [-8578000, 4695000, 0]
    kinds = [UNASSIGNED, GROUND, BUILDING, 7, 9, BUILDING]
    west, south = -8578000.0, 4695000.0
    tile.x = west + np.array([1.0, 2, 3, 4, 5, 500])
    tile.y = np.full(6, south + 1)
    tile.z = np.full(6, 10.0)
    tile.classification = np.array(kinds)
    tile.return_number = np.array([1, 2, 1, 1, 1, 1])
    tile.number_of_returns = np.array([2, 2, 1, 1, 1, 1])
    path = tiles.tile_path("1-0-0-0")
    path.parent.mkdir()
    tile.write(path)
    points = tiles.read_points(["1-0-0-0"], (west, south, west + 50, south + 50))
    assert points[:, 3].tolist() == [UNASSIGNED, GROUND, BUILDING]
    assert points[:, 4].tolist() == [0, 1, 1]
    assert points[:, 2] == pytest.approx(32.81, abs=0.01)


def _buildings(shapes, city, kind="Garage or shed"):
    frame = gpd.GeoDataFrame({"BTYPE": [kind] * len(shapes), "height": city,
                              "height_from_scan": False, "is_home": False},
                             geometry=list(shapes), crs="EPSG:2283")
    frame["footprint"] = frame.geometry.area
    return frame


def _table(shapes, scanned):
    centers = [shape.centroid for shape in shapes]
    return pd.DataFrame({"x": [c.x for c in centers], "y": [c.y for c in centers],
                         "area": [shape.area for shape in shapes],
                         "scan_height": scanned})


def test_scan_fills_only_garages_and_sheds_the_city_has_no_height_for():
    shapes = [translate(SHED, 100 * i) for i in range(3)]
    filled = heights.fill_missing_heights(
        _buildings(shapes, [None, 14.0, None]), _table(shapes, [9.5, 11.0, None]))
    assert filled["height"].tolist()[:2] == [9.5, 14.0] and pd.isna(filled["height"].iloc[2])
    assert filled["height_from_scan"].tolist() == [True, False, False]
    homes = heights.fill_missing_heights(
        _buildings(shapes, None, "Detached house"), _table(shapes, [9.5, 11.0, 9.0]))
    assert homes["height"].isna().all() and not homes["height_from_scan"].any()


@pytest.mark.parametrize("now", [
    translate(SHED, 6), SHED.buffer(2), box(100, 100, 124, 110).buffer(1)])
def test_a_redrawn_building_does_not_get_an_old_measurement(now):
    filled = heights.fill_missing_heights(_buildings([now], None), _table([SHED], [9.5]))
    assert filled["height"].isna().all()


def test_a_nudged_outline_still_matches():
    filled = heights.fill_missing_heights(
        _buildings([translate(SHED, 0.5, 0.5)], None), _table([SHED], [9.5]))
    assert filled["height"].tolist() == [9.5]


def test_match_table_pairs_a_building_with_the_row_at_its_center():
    table = _table([translate(SHED, 1), translate(SHED, 10)], [9.0, 12.0])
    matched = heights.match_table(_buildings([SHED], None), table)
    assert matched.to_dict() == {0: 0}


def test_match_table_skips_a_row_of_a_different_size():
    table = _table([SHED], [9.0])
    table["area"] *= 1.1
    assert heights.match_table(_buildings([SHED], None), table).empty


@pytest.mark.parametrize("city,scan,label", [
    (10, 11.9, "same"), (10, 12.1, "differs"), (3, 11.0, "differs"), (None, 9.0, "only scan"),
    (9, None, "only city"), (float("nan"), None, "neither")])
def test_both_heights_are_kept_and_labeled(city, scan, label):
    assert heights.compare_heights(city, scan) == label


def test_command_measures_each_building_and_writes_both_heights(tmp_path, monkeypatch):
    shapes = [SHED, translate(SHED, 5000)]
    points = np.vstack([_yard(), _points(SHED, 9)])
    monkeypatch.setattr(collect, "tiles_over", lambda shapes, cube: ["0-0-0-0"])
    monkeypatch.setattr(collect, "scan_cube", lambda: (-1e9, -1e9, 2e9))
    monkeypatch.setattr(collect, "read_points", lambda names, bounds: points)
    buildings = _buildings(shapes, [8.0, 7.0])
    table, homes = collect.measure_all(buildings, workers=1)
    assert homes == []
    path = tmp_path / "heights.csv"
    heights.write_table(table, path)
    read = heights.load_table(path)
    assert read["scan_height"].tolist()[0] == 9.0 and pd.isna(read["scan_height"].iloc[1])
    assert read["city_height"].tolist() == [8.0, 7.0]
    assert read["label"].tolist() == ["same", "only city"]
    assert read["reading"].tolist() == [measure.CLEAR, measure.NO_GROUND]
