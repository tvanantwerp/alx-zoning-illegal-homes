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


def test_lot_lines_and_other_buildings_are_kept_with_this_lot_marked():
    this_lot, neighbor = box(0, 0, 55, 100), box(55, 0, 110, 100)
    made = points.points_file(ITEM, [box(40, 45, 60, 55)], _rows([50, 50, 110, BUILDING, 1]),
                              lots=[(this_lot, True), (neighbor, False)],
                              others=[(box(70, 20, 90, 40), 22.0)])
    assert [lot["this"] for lot in made["lots"]] == [True, False]
    assert [50, -500] in made["lots"][0]["ring"]
    assert made["others"] == [{"ring": made["others"][0]["ring"], "height": 22.0}]


def test_side_view_marks_where_this_lots_line_crosses():
    # The building runs along x through the middle; this lot's line is at x = 55.
    made = points.points_file(ITEM, [box(40, 45, 60, 55)], _rows([50, 50, 110, BUILDING, 1]),
                              lots=[(box(0, 0, 55, 100), True)], others=[])
    assert 5.0 in [round(mark, 1) for mark in made["lot_marks"]]


def test_refreshing_points_keeps_the_list_and_answers(tmp_path, monkeypatch):
    from alx_zoning_illegal_homes.review import build
    review = {"name": "t", "items": [dict(ITEM)]}
    build.write_list(review, tmp_path)
    (tmp_path / "answers.json").write_text('{"x": 1}')
    monkeypatch.setattr(build, "write_points",
                        lambda review, folder: review["items"][0].update(points="0.json"))
    build.refresh_points(tmp_path)
    assert json.loads((tmp_path / "items.json").read_text())["items"][0]["points"] == "0.json"
    assert (tmp_path / "answers.json").read_text() == '{"x": 1}'


def test_each_item_gets_the_suggestion_its_points_support(tmp_path):
    home = dict(ITEM, kind="home-height",
                buildings=[dict(ITEM["buildings"][0], city_height=10.0, scan_height=30.0)])
    roof = [[x, y, 100 + 30, BUILDING, 1] for x in np.arange(41, 60, 2) for y in (46, 48, 50, 52, 54)]
    review = {"items": [home, dict(ITEM, kind="garage-height")]}
    points.write_points(review, tmp_path, outlines_for=lambda item: [box(40, 45, 60, 55)],
                        read_area=lambda area: _rows(*roof))
    assert review["items"][0]["suggestion"]["answer"] == "Laser scan"
    assert "suggestion" not in review["items"][1]


def test_refreshing_prints_how_the_suggestions_did(tmp_path, monkeypatch, capsys):
    from alx_zoning_illegal_homes.review import build
    review = {"name": "t", "items": [dict(ITEM)]}
    build.write_list(review, tmp_path)
    (tmp_path / "answers.json").write_text(json.dumps({ITEM["id"]: {"answer": "Laser scan"}}))
    monkeypatch.setattr(build, "write_points", lambda review, folder: review["items"][0].update(
        suggestion={"answer": "Laser scan", "reason": ""}))
    build.refresh_points(tmp_path)
    assert "agreed 1, disagreed 0, sent to you 0" in capsys.readouterr().out
