"""Tests for cutting the laser scan's points out around a review item's buildings."""
import json

import numpy as np
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.review import points
from alx_zoning_illegal_homes.scan.tiles import BUILDING, GROUND, UNASSIGNED

ITEM = {"id": "garage-height:50.0,50.0", "lat": 0, "lon": 0, "ground": 100.0,
        "buildings": [{"x": 50.0, "y": 50.0, "area": 200.0, "city_height": 9.0,
                       "scan_height": 16.3, "ground": 100.0}]}


def _rows(*rows):
    return np.array(rows, dtype=float)


def test_pack_codes_ground_roof_other_and_passed_through():
    rows = _rows([50, 50, 100, GROUND, 1], [50, 50, 116, BUILDING, 1],
                 [50, 50, 110, UNASSIGNED, 1], [50, 50, 130, UNASSIGNED, 0])
    codes = points.pack(rows, (50, 50), 100)[3::4]
    assert codes == [0, 1, 2, 3]


def test_pack_is_relative_to_center_and_ground_in_tenths():
    packed = points.pack(_rows([51.26, 48.0, 116.34, BUILDING, 1]), (50, 50), 100)
    assert packed == [13, -20, 163, 1]


def test_long_side_of_a_wide_box_is_0_and_of_a_tall_box_is_90():
    assert points.long_side([box(0, 0, 40, 10)]) % 180 == pytest.approx(0, abs=0.01)
    assert points.long_side([box(0, 0, 10, 40)]) % 180 == pytest.approx(90, abs=0.01)


def test_every_building_of_an_item_is_outlined():
    item = {**ITEM, "buildings": ITEM["buildings"] * 2}
    made = points.points_file(item, [box(40, 45, 60, 55), box(70, 45, 80, 55)],
                              _rows([50, 50, 110, BUILDING, 1]))
    assert len(made["outlines"]) == 2
    assert [-100, -50] in made["outlines"][0]
    assert made["buildings"][0] == {"city": 9.0, "scan": 16.3}
    assert made["origin"] == [50.0, 50.0] and made["ground"] == 100.0


def test_an_empty_area_still_writes_a_file(tmp_path):
    review = {"items": [dict(ITEM)]}
    points.write_points(review, tmp_path, outlines_for=lambda item: [box(40, 45, 60, 55)],
                        read_area=lambda area: np.empty((0, 5)))
    assert review["items"][0]["points"] == "0.json"
    made = json.loads((tmp_path / "points" / "0.json").read_text())
    assert made["points"] == []


def test_a_failed_read_leaves_the_item_without_a_view(tmp_path, capsys):
    review = {"items": [dict(ITEM), dict(ITEM)]}

    def read(area, calls=[]):
        calls.append(area)
        if len(calls) == 1:
            raise FileNotFoundError("tile missing")
        return np.empty((0, 5))
    points.write_points(review, tmp_path, outlines_for=lambda item: [box(40, 45, 60, 55)],
                        read_area=read)
    assert "points" not in review["items"][0]
    assert review["items"][1]["points"] == "1.json"
    assert "tile missing" in capsys.readouterr().out
