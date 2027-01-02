import json

import geopandas as gpd
from shapely.geometry import box

from alx_zoning_illegal_homes.review import decisions
from alx_zoning_illegal_homes.review.lists import heights

CITY, SCAN = "City's data", "Laser scan"


def _buildings():
    """Two garages, at (50, 50) and (250, 50), each 20 by 20 ft."""
    return gpd.GeoDataFrame(
        {"BTYPE": "Garage or shed", "height": 9.0, "height_from_scan": False, "is_home": False,
         "roof": [["face"], ["face"]]},
        geometry=[box(40, 40, 60, 60), box(240, 40, 260, 60)], crs="EPSG:2283")


def _item(id, x, kind="garage-height", values=None):
    return {"id": id, "kind": kind, "address": f"{id} A ST",
            "values": values or {CITY: "9 ft", SCAN: "16.3 ft"},
            "buildings": [{"x": x, "y": 50.0, "area": 400.0, "city_height": 9.0,
                           "scan_height": 16.3, "ground": 50.0}]}


def _answer(choice, values=None):
    return {"answer": choice, "note": "", "values": values or {CITY: "9 ft", SCAN: "16.3 ft"}}


def test_an_answer_for_the_other_source_switches_only_its_building():
    review = {"items": [_item("a", 50.0), _item("b", 250.0)]}
    switch, report = heights.decided(review, {"a": _answer(SCAN), "b": _answer(CITY)})
    switched = switch(_buildings())
    assert switched["height"].tolist() == [16.3, 9.0]
    assert switched["height_from_scan"].tolist() == [True, False]
    assert report["switched"] == ["a A ST"]


def test_each_kind_uses_its_own_switch():
    review = {"items": [_item("a", 50.0, kind="missing-garage",
                              values={CITY: "9 ft", SCAN: "No building"})]}
    switch, _ = heights.decided(review, {"a": _answer(SCAN, {CITY: "9 ft", SCAN: "No building"})})
    assert switch(_buildings()).index.tolist() == [1]


def test_an_answer_whose_row_changed_is_skipped_and_reported():
    review = {"items": [_item("a", 50.0, values={CITY: "9 ft", SCAN: "20 ft"})]}
    switch, report = heights.decided(review, {"a": _answer(SCAN)})
    assert switch(_buildings())["height"].tolist() == [9.0, 9.0]
    assert report["changed since answered"] == ["a A ST"]


def test_a_building_two_answers_disagree_on_is_left_alone():
    review = {"items": [_item("a", 50.0), _item("b", 50.0)]}
    switch, report = heights.decided(review, {"a": _answer(SCAN), "b": _answer(CITY)})
    assert switch(_buildings())["height"].tolist() == [9.0, 9.0]
    assert report["answers disagree"] == ["a A ST", "b A ST"]


def test_too_close_to_call_keeps_the_maps_source():
    review = {"items": [_item("a", 50.0)]}
    switch, report = heights.decided(review, {"a": _answer("Too close to call")})
    assert switch(_buildings())["height"].tolist() == [9.0, 9.0]
    assert report["switched"] == []


def test_no_answers_file_means_no_switch(tmp_path):
    (tmp_path / "heights").mkdir()
    (tmp_path / "heights" / "items.json").write_text(json.dumps({"items": [_item("a", 50.0)]}))
    assert decisions.load(tmp_path) is None


def test_answers_on_file_make_one_switch(tmp_path, capsys):
    folder = tmp_path / "heights"
    folder.mkdir()
    (folder / "items.json").write_text(json.dumps({"items": [_item("a", 50.0)]}))
    (folder / "answers.json").write_text(json.dumps({"a": _answer(SCAN)}))
    switch = decisions.load(tmp_path)
    assert switch(_buildings())["height"].tolist() == [16.3, 9.0]
    assert "1 switched" in capsys.readouterr().out


def test_the_map_build_runs_with_the_owners_answers(monkeypatch):
    from alx_zoning_illegal_homes.mapper import main
    seen = {}

    def stop(**kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop")
    answers = object()
    monkeypatch.setattr(main, "get_data", lambda: None)
    monkeypatch.setattr(main, "analyze", stop)
    monkeypatch.setattr(decisions, "load", lambda: answers)
    try:
        main.main()
    except RuntimeError:
        pass
    assert seen["switch"] is answers


def test_an_answer_is_skipped_when_the_citys_height_has_changed_since(capsys):
    """The map is built from the city's latest data, which can move on from what the owner saw."""
    review = {"items": [_item("a", 50.0)]}
    switch, _ = heights.decided(review, {"a": _answer(SCAN)})
    buildings = _buildings()
    buildings.loc[0, "height"] = 12.0
    assert switch(buildings)["height"].tolist() == [12.0, 9.0]
    assert "city's height has changed" in capsys.readouterr().out
