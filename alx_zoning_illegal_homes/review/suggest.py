"""Suggest an answer for a review row from what the laser scan saw, or send it to the owner.

A suggestion is made only where the scan's points say something plain:

- A house whose scan is taller than the city's height, with much of its roof
  above that height: the city recorded a lower section, so the scan is right.
- A garage or shed the scan found nothing at, with points at the shed's height
  over most of its outline: something stands there that the scan didn't take
  for a building, often under a tree, so the city is right.

Everything else, and every garage height, is left for the owner to judge. The
thresholds were set against the owner's first 60 answers, where they agreed
with every answer they gave a suggestion for.
"""

import numpy as np
import shapely
from shapely.geometry import Polygon

from alx_zoning_illegal_homes.review.points import (
    GROUND_CODE as GROUND, OTHER_CODE as OTHER, PASSED_THROUGH_CODE as PASSED_THROUGH,
    ROOF_CODE as ROOF)

CITY, SCAN = "City's data", "Laser scan"
CELL = 2.0               # ft, the side of the squares the outline is cut into
ROOF_SLACK = 3.0         # ft a roof must stand above the city's height to count as higher
MIN_SHARE_ABOVE = 0.10   # of a house's outline with roof above the city's height
SHED_SLACK = 2.0         # ft above the city's height a shed's points may reach
MIN_SHARE_AT_SHED = 0.5  # of a shed's outline with points at the shed's height
MIN_EDGE_AREA = 20.0     # sq ft an outline must keep after its edge is trimmed

__all__ = ["CITY", "SCAN", "GROUND", "ROOF", "OTHER", "PASSED_THROUGH", "suggest", "score"]


def _outline(file) -> shapely.Geometry:
    """The buildings' outline in feet, less a foot at the edge where walls and gutters blur."""
    shape = shapely.union_all([Polygon(np.asarray(ring) / 10) for ring in file["outlines"]])
    trimmed = shape.buffer(-1)
    return trimmed if trimmed.area >= MIN_EDGE_AREA else shape


def _share(points: np.ndarray, shape, keep) -> float:
    """The share of the outline's 2 ft squares that hold a point `keep` accepts."""
    low_x, low_y, high_x, high_y = shape.bounds
    xs, ys = np.meshgrid(np.arange(low_x, high_x, CELL) + CELL / 2,
                         np.arange(low_y, high_y, CELL) + CELL / 2)
    centers = shapely.contains_xy(shape, xs.ravel(), ys.ravel())
    squares = {(int(i), int(j)) for i, j, inside in zip(
        np.floor((xs.ravel() - low_x) / CELL), np.floor((ys.ravel() - low_y) / CELL), centers)
        if inside}
    if not squares:
        return 0.0
    kept = points[keep(points[:, 2], points[:, 3])]
    held = {(int(i), int(j)) for i, j in zip(np.floor((kept[:, 0] - low_x) / CELL),
                                             np.floor((kept[:, 1] - low_y) / CELL))}
    return len(squares & held) / len(squares)


def _percent(share: float) -> str:
    return f"{round(share * 100)}%"


def _home(building, points, shape) -> dict:
    city, scan = building["city_height"], building["scan_height"]
    if scan <= city:
        return {"answer": None, "reason": "The scan's peak is lower than the city's height, "
                                          "so the city may have a part the scan missed."}
    above = _share(points, shape, lambda z, code: (code == ROOF) & (z > city + ROOF_SLACK))
    if above >= MIN_SHARE_ABOVE:
        return {"answer": SCAN, "reason": f"{_percent(above)} of the roof is more than "
                                          f"{ROOF_SLACK:g} ft above the city's height."}
    return {"answer": None, "reason": f"Only {_percent(above)} of the roof is above the city's "
                                      "height: a chimney, a tree, or a small part."}


def _missing_shed(building, points, shape) -> dict:
    top = building["city_height"] + SHED_SLACK
    at_shed = _share(points, shape, lambda z, code: ((code == ROOF) | (code == OTHER))
                     & (z >= SHED_SLACK) & (z <= top))
    if at_shed >= MIN_SHARE_AT_SHED:
        return {"answer": CITY, "reason": f"Points at the shed's height cover {_percent(at_shed)} "
                                          "of its outline."}
    return {"answer": None, "reason": f"Points at the shed's height cover only "
                                      f"{_percent(at_shed)} of its outline."}


RULES = {"home-height": _home, "missing-garage": _missing_shed}


def suggest(item: dict, file: dict) -> dict | None:
    """A suggested answer for one row, with its reason; an answer of None sends it to the owner.

    Returns None for a kind of row no rule covers, or a row with no points.
    """
    rule = RULES.get(item.get("kind"))
    if rule is None or not file["points"] or not file["outlines"]:
        return None
    points = np.asarray(file["points"], dtype=float).reshape(-1, 4)
    points[:, :3] /= 10
    building = max(item["buildings"], key=lambda b: abs((b["city_height"] or 0)
                                                        - (b["scan_height"] or 0)))
    return rule(building, points, _outline(file))


def score(review: dict, answers: dict) -> dict:
    """How the suggestions did against the owner's answers."""
    tally = {"agreed": 0, "disagreed": 0, "sent to you": 0}
    for item in review["items"]:
        made, given = item.get("suggestion"), answers.get(item["id"])
        if not made or not given:
            continue
        if made["answer"] is None:
            tally["sent to you"] += 1
        else:
            tally["agreed" if made["answer"] == given["answer"] else "disagreed"] += 1
    return tally
