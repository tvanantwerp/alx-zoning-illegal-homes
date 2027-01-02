"""Tests for the list of lots where the city's data or the laser scan decides the answer."""
import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.review.build import write_list
from alx_zoning_illegal_homes.review.lists import heights

CITY, SCAN = "City's data", "Laser scan"
KINDS = {kind.name: kind for kind in heights.KINDS}
LOTS = [box(0, 0, 100, 100), box(200, 0, 300, 100)]


def _results(statuses, reasons=None):
    reasons = reasons or [[] for _ in statuses]
    return gpd.GeoDataFrame(
        {"address": ["1 A ST", "2 B ST"][:len(statuses)], "status": statuses,
         "reasons": reasons, "close_reasons": [[] for _ in statuses]},
        geometry=LOTS[:len(statuses)], crs="EPSG:2283")


def _row(**values):
    row = {"x": 50.0, "y": 50.0, "area": 200.0, "type": "Garage or shed", "ground": 50.0,
           "city_height": 9.0, "scan_height": 16.3, "label": "differs", "reading": "clear"}
    return {**row, **values}


def _table(*rows):
    return pd.DataFrame([_row(**row) for row in rows])


def _on(*pairs):
    """Which lot each row's building stands on, as (row, lot) pairs."""
    return pd.DataFrame(pairs, columns=["row", "lot_id"])


def _buildings(kinds, is_home):
    return gpd.GeoDataFrame(
        {"BTYPE": kinds, "height": 9.0, "height_from_scan": False, "is_home": is_home,
         "roof": [["face"] for _ in kinds]},
        geometry=[box(40, 40, 60, 60), box(240, 40, 260, 60)][:len(kinds)], crs="EPSG:2283")


def test_changed_lots_lists_only_lots_whose_status_moves():
    assert heights.changed_lots(_results(["ok", "illegal"]),
                                _results(["illegal", "illegal"])) == [0]


def test_garage_rows_are_garages_that_differ():
    table = _table({}, {"label": "same"}, {"type": "Townhouse"})
    assert KINDS["garage-height"].rows(table).index.tolist() == [0]


def test_missing_garage_rows_are_city_only_with_no_building():
    table = _table({"label": "only city", "reading": "no building there", "scan_height": None},
                   {"label": "only city", "reading": "no single clear roof", "scan_height": None},
                   {})
    assert KINDS["missing-garage"].rows(table).index.tolist() == [0]


def test_home_rows_need_a_clear_reading_more_than_3_ft_apart():
    table = _table({"type": "Townhouse", "city_height": 30.0, "scan_height": 33.0},
                   {"type": "Townhouse", "city_height": 30.0, "scan_height": 33.1},
                   {"type": "Townhouse", "city_height": 30.0, "scan_height": 40.0,
                    "reading": "too few points"})
    assert KINDS["home-height"].rows(table).index.tolist() == [1]


def test_garage_switch_uses_the_scan_height_and_marks_it():
    table = _table({})
    buildings = _buildings(["Garage or shed"], [False])
    switched = KINDS["garage-height"].switch(buildings, pd.Series({0: 0}), table)
    assert switched["height"].tolist() == [16.3]
    assert switched["height_from_scan"].tolist() == [True]
    assert buildings["height"].tolist() == [9.0]


def test_missing_garage_switch_drops_the_building():
    buildings = _buildings(["Garage or shed", "Garage or shed"], [False, False])
    switched = KINDS["missing-garage"].switch(buildings, pd.Series({1: 0}), _table({}))
    assert switched.index.tolist() == [0]


def test_home_switch_empties_only_home_roofs():
    buildings = _buildings(["Townhouse", "Garage or shed"], [True, False])
    kind = KINDS["home-height"]
    targets = kind.targets(buildings, pd.Series({0: 0, 1: 1}))
    assert targets.to_dict() == {0: 0}
    switched = kind.switch(buildings, targets, _table({}, {}))
    assert switched["roof"].tolist() == [[], ["face"]]


def test_item_keys_status_by_source():
    base, switched = _results(["ok"]), _results(["illegal"], [["Too tall."]])
    garage = heights.items_for(KINDS["garage-height"], _table({}), _on((0, 0)), base, switched)[0]
    assert garage["status"] == {CITY: "ok", SCAN: "illegal"}
    assert garage["reasons"] == {CITY: [], SCAN: ["Too tall."]}
    assert garage["values"] == {CITY: "9 ft", SCAN: "16.3 ft"}
    home_rows = _table({"type": "Townhouse", "city_height": 34.0, "scan_height": 38.24})
    home = heights.items_for(KINDS["home-height"], home_rows, _on((0, 0)), base, switched)[0]
    assert home["status"] == {CITY: "illegal", SCAN: "ok"}
    assert home["values"] == {CITY: "Peak 34 ft", SCAN: "Peak 38.2 ft"}


def test_missing_garage_values_say_no_building():
    rows = _table({"label": "only city", "reading": "no building there", "scan_height": None,
                   "city_height": 12.0})
    item = heights.items_for(KINDS["missing-garage"], rows, _on((0, 0)),
                             _results(["illegal"]), _results(["ok"]))[0]
    assert item["values"] == {CITY: "12 ft", SCAN: "No building"}


def test_lots_whose_status_stays_are_left_out():
    rows = _table({}, {"x": 250.0})
    items = heights.items_for(KINDS["garage-height"], rows, _on((0, 0), (1, 1)),
                              _results(["ok", "ok"]), _results(["illegal", "ok"]))
    assert [item["address"] for item in items] == ["1 A ST"]


def test_two_rows_on_one_lot_make_one_item():
    rows = _table({"x": 30.0, "scan_height": 15.0}, {"x": 20.0})
    items = heights.items_for(KINDS["garage-height"], rows, _on((0, 0), (1, 0)),
                              _results(["ok"]), _results(["illegal"]))
    assert len(items) == 1
    assert items[0]["id"] == "garage-height:20.0,50.0"
    assert items[0]["values"] == {CITY: "9 ft; 9 ft", SCAN: "16.3 ft; 15 ft"}


def test_item_id_is_kind_and_rounded_center():
    rows = _table({"x": 11869414.74, "y": 6981019.86})
    lot = box(11869400, 6981000, 11869430, 6981030)
    base = _results(["ok"]).set_geometry([lot], crs="EPSG:2283")
    switched = _results(["illegal"]).set_geometry([lot], crs="EPSG:2283")
    item = heights.items_for(KINDS["garage-height"], rows, _on((0, 0)), base, switched)[0]
    assert item["id"] == "garage-height:11869414.7,6981019.9"
    assert item["lat"] == pytest.approx(38.8, abs=0.1)
    assert item["lon"] == pytest.approx(-77.1, abs=0.1)
    assert item["ground"] == 50.0


def test_rebuilding_keeps_answers(tmp_path):
    answers = tmp_path / "answers.json"
    answers.write_bytes(b'{"x": {"answer": "Laser scan"}}')
    write_list({"name": "t", "items": []}, tmp_path)
    write_list({"name": "t", "items": []}, tmp_path)
    assert answers.read_bytes() == b'{"x": {"answer": "Laser scan"}}'
    assert (tmp_path / "items.json").exists()


def test_a_building_across_two_lots_lists_each_lot_that_changes():
    rows = _table({"type": "Townhouse", "x": 100.0, "city_height": 30.0, "scan_height": 40.0})
    items = heights.items_for(KINDS["home-height"], rows, _on((0, 0), (0, 1)),
                              _results(["ok", "ok"]), _results(["illegal", "close"]))
    assert [item["address"] for item in items] == ["1 A ST", "2 B ST"]
    assert len({item["id"] for item in items}) == 2
    assert all(item["id"].startswith("home-height:100.0,50.0@") for item in items)


def test_a_building_on_one_lot_keeps_the_plain_id():
    item = heights.items_for(KINDS["garage-height"], _table({}), _on((0, 0)),
                             _results(["ok"]), _results(["illegal"]))[0]
    assert item["id"] == "garage-height:50.0,50.0"


def test_rows_are_placed_where_the_analysis_placed_their_buildings():
    buildings = _buildings(["Townhouse", "Garage or shed"], [True, False])
    buildings["building_id"] = [7, 8]
    placed = pd.DataFrame({"building_id": [7, 7, 8], "lot_id": [0, 1, 1]})
    on = heights.row_lots(pd.Series({0: 3, 1: 4}), buildings, placed)
    assert sorted(map(tuple, on[["row", "lot_id"]].values.tolist())) == [(3, 0), (3, 1), (4, 1)]


def test_runs_that_number_lots_differently_are_refused():
    moved = _results(["ok", "illegal"]).set_geometry(LOTS[::-1], crs="EPSG:2283")
    with pytest.raises(ValueError):
        heights.changed_lots(_results(["ok", "ok"]), moved)


def test_items_list_their_buildings():
    rows = _table({"x": 20.0, "scan_height": None, "label": "only city"})
    item = heights.items_for(KINDS["missing-garage"], rows, _on((0, 0)),
                             _results(["illegal"]), _results(["ok"]))[0]
    assert item["buildings"] == [{"x": 20.0, "y": 50.0, "area": 200.0, "city_height": 9.0,
                                  "scan_height": None, "ground": 50.0}]


def test_items_carry_the_heights_the_rules_check_under_each_source():
    from alx_zoning_illegal_homes.mapper.rule_results import RuleResult
    def with_rules(statuses, measured):
        results = _results(statuses)
        results["rule_results"] = [[
            RuleResult("height", "Height", "passes", measured=m, required=35.0, unit="ft",
                       limit="max"),
            RuleResult("lot_area", "Lot size", "passes", measured=5000, required=5000)]
            for m in measured]
        return results
    home_rows = _table({"type": "Townhouse", "city_height": 27.0, "scan_height": 37.9})
    item = heights.items_for(KINDS["home-height"], home_rows, _on((0, 0)),
                             with_rules(["close"], [32.5]), with_rules(["ok"], [24.1]))[0]
    assert item["checked"] == {
        SCAN: [{"name": "Height", "measured": 32.5, "required": 35.0, "status": "passes"}],
        CITY: [{"name": "Height", "measured": 24.1, "required": 35.0, "status": "passes"}]}


def test_items_without_rule_results_check_nothing():
    item = heights.items_for(KINDS["garage-height"], _table({}), _on((0, 0)),
                             _results(["ok"]), _results(["illegal"]))[0]
    assert item["checked"] == {CITY: [], SCAN: []}
