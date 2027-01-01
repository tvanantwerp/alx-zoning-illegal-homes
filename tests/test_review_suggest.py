import json

import numpy as np

from alx_zoning_illegal_homes.review import suggest

CITY, SCAN = "City's data", "Laser scan"
SQUARE = [[-100, -100], [100, -100], [100, 100], [-100, 100]]   # 20 by 20 ft, in tenths


def _file(points, city=20.0, scan=30.0):
    """A points file for one 20 by 20 ft building at the origin."""
    packed = [int(round(v * 10)) if i % 4 != 3 else int(v)
              for row in points for i, v in enumerate(row)]
    return {"outlines": [SQUARE], "buildings": [{"city": city, "scan": scan}], "points": packed}


def _item(kind, city=20.0, scan=30.0):
    return {"kind": kind, "buildings": [{"city_height": city, "scan_height": scan}]}


def _grid(height, code, share=1.0):
    """One point per 2 ft square over the first `share` of the building, at `height`."""
    spots = [(x, y) for x in np.arange(-9, 10, 2) for y in np.arange(-9, 10, 2)]
    return [(x, y, height, code) for x, y in spots[:int(len(spots) * share)]]


def test_a_roof_mostly_above_the_city_height_suggests_the_scan():
    points = _grid(30, suggest.ROOF) + _grid(0, suggest.GROUND)
    made = suggest.suggest(_item("home-height"), _file(points))
    assert made["answer"] == SCAN
    assert "100% of the roof" in made["reason"]


def test_a_sliver_above_the_city_height_needs_a_look():
    points = _grid(30, suggest.ROOF, share=0.05) + _grid(18, suggest.ROOF)
    made = suggest.suggest(_item("home-height"), _file(points))
    assert made["answer"] is None
    assert made["reason"].startswith("Only ")


def test_tree_points_above_the_roof_do_not_count_as_roof():
    points = _grid(40, suggest.OTHER) + _grid(18, suggest.ROOF)
    assert suggest.suggest(_item("home-height"), _file(points))["answer"] is None


def test_a_scan_lower_than_the_city_needs_a_look():
    points = _grid(25, suggest.ROOF)
    made = suggest.suggest(_item("home-height", city=30.0, scan=25.0), _file(points, 30.0, 25.0))
    assert made["answer"] is None
    assert "lower than the city's" in made["reason"]


def test_points_at_the_sheds_height_suggest_the_city():
    points = _grid(6, suggest.OTHER, share=0.8) + _grid(0, suggest.GROUND)
    made = suggest.suggest(_item("missing-garage", city=8.0, scan=None), _file(points, 8.0, None))
    assert made["answer"] == CITY
    assert made["reason"].startswith("Points at the shed's height cover ")


def test_bare_ground_where_the_city_has_a_shed_needs_a_look():
    points = _grid(0, suggest.GROUND) + _grid(30, suggest.PASSED_THROUGH)
    made = suggest.suggest(_item("missing-garage", city=8.0, scan=None), _file(points, 8.0, None))
    assert made["answer"] is None


def test_garage_heights_get_no_suggestion():
    assert suggest.suggest(_item("garage-height"), _file(_grid(30, suggest.ROOF))) is None


def test_an_item_without_points_gets_no_suggestion():
    assert suggest.suggest(_item("home-height"), _file([])) is None


def test_scoring_counts_agreements_and_misses():
    review = {"items": [
        {"id": "a", "kind": "home-height", "suggestion": {"answer": SCAN}},
        {"id": "b", "kind": "home-height", "suggestion": {"answer": SCAN}},
        {"id": "c", "kind": "home-height", "suggestion": {"answer": None}},
        {"id": "d", "kind": "home-height", "suggestion": {"answer": SCAN}}]}
    answers = {"a": {"answer": SCAN}, "b": {"answer": CITY}, "c": {"answer": CITY}}
    assert suggest.score(review, answers) == {"agreed": 1, "disagreed": 1, "sent to you": 1}
