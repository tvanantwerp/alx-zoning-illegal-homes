"""Cut the laser scan's points out around each review item's buildings, for the page to draw.

Each item gets a small file in the review's `points` folder. Points are whole
tenths of a foot, measured from the item's first building's center and from
its ground level, packed four numbers per point: x, y, height and what the
laser hit (see `pack`). The files can be remade from the scan, so they stay
out of git.
"""
import json
from collections.abc import Callable
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from alx_zoning_illegal_homes.mapper import loader
from alx_zoning_illegal_homes.mapper.analyze import joined_lots
from alx_zoning_illegal_homes.scan.heights import match_table
from alx_zoning_illegal_homes.scan.tiles import (BUILDING, GROUND, SCAN_CRS, download_tiles,
                                                 read_points, scan_cube, tiles_over)

# How far around the buildings to show, in feet.
MARGIN = 15.0
GROUND_CODE, ROOF_CODE, OTHER_CODE, PASSED_THROUGH_CODE = 0, 1, 2, 3


def pack(points: np.ndarray, origin: tuple[float, float], ground: float) -> list[int]:
    """Flatten `read_points` rows into [x, y, height, code, ...] in tenths of a foot.

    The code is 3 where the pulse went on to something lower, as through
    leaves, else 0 for ground, 1 for roof and 2 for anything else.
    """
    if not len(points):
        return []
    codes = np.where(points[:, 4] == 0, PASSED_THROUGH_CODE,
                     np.where(points[:, 3] == GROUND, GROUND_CODE,
                              np.where(points[:, 3] == BUILDING, ROOF_CODE, OTHER_CODE)))
    packed = np.column_stack([np.round((points[:, 0] - origin[0]) * 10),
                              np.round((points[:, 1] - origin[1]) * 10),
                              np.round((points[:, 2] - ground) * 10), codes])
    return packed.astype(int).ravel().tolist()


def long_side(outlines: list) -> float:
    """The direction of the long side of the smallest rectangle around the outlines, in degrees."""
    rectangle = shapely.union_all(outlines).minimum_rotated_rectangle
    corners = np.asarray(rectangle.exterior.coords)[:3]
    sides = np.diff(corners, axis=0)
    longest = sides[np.argmax(np.hypot(sides[:, 0], sides[:, 1]))]
    return float(np.degrees(np.arctan2(longest[1], longest[0])))


def _local(shape, origin) -> list[list[int]]:
    ring = np.asarray(shape.exterior.coords) - origin
    return np.round(ring * 10).astype(int).tolist()


def _parts(shape) -> list:
    return list(getattr(shape, "geoms", [shape]))


def _lot_marks(lot, origin, angle: float) -> list[float]:
    """Where the line along the buildings' long side crosses a lot's boundary,
    in feet from the origin along that line."""
    a = np.radians(angle)
    step = np.array([np.cos(a), np.sin(a)]) * 1000
    line = shapely.LineString([np.array(origin) - step, np.array(origin) + step])
    crossings = line.intersection(lot.boundary)
    found = [point for part in _parts(crossings) for point in part.coords] if not crossings.is_empty else []
    return sorted(float((x - origin[0]) * np.cos(a) + (y - origin[1]) * np.sin(a)) for x, y in found)


def points_file(item: dict, outlines: list, points: np.ndarray, lots: list | None = None,
                others: list | None = None) -> dict:
    """What the page needs to draw one item: outlines, heights above ground, and points.

    `lots` holds (shape, is_this_lot) pairs for the lot lines in view, and
    `others` holds (outline, city height) pairs for the city's other buildings there.
    """
    lots, others = lots or [], others or []
    first = item["buildings"][0]
    origin = (first["x"], first["y"])
    ground = first["ground"] if first["ground"] is not None else float(np.median(points[:, 2]))
    parts = [part for shape in outlines for part in _parts(shape)]
    angle = long_side(outlines) if outlines else 0.0
    return {
        "origin": [origin[0], origin[1]],
        "ground": ground,
        "angle": angle,
        "lots": [{"ring": _local(part, origin), "this": is_this}
                 for shape, is_this in lots for part in _parts(shape)],
        "lot_marks": [mark for shape, is_this in lots if is_this
                      for mark in _lot_marks(shape, origin, angle)],
        "others": [{"ring": _local(part, origin), "height": height}
                   for shape, height in others for part in _parts(shape)],
        "outlines": [_local(part, origin) for part in parts],
        "buildings": [{"city": b["city_height"], "scan": b["scan_height"]}
                      for b in item["buildings"]],
        "points": pack(points, origin, ground),
    }


def _finders() -> tuple[Callable, Callable]:
    """Find an item's building outlines, and the lot lines and other buildings around
    them, in the city's layers. Lots are joined the way the map joins them, so an
    item's "lot_id" names its lot."""
    buildings = loader.load_buildings()
    lots = joined_lots(loader.load_lots(), buildings)
    lot_tree, building_tree = shapely.STRtree(lots.geometry.values), shapely.STRtree(buildings.geometry.values)

    def outlines_for(item):
        matched = match_table(buildings, pd.DataFrame(item["buildings"]))
        return list(buildings.geometry.loc[matched.index])

    def context_for(item, area, outlines):
        near_lots = [(lots.geometry.iloc[i], lots.index[i] == item["lot_id"])
                     for i in lot_tree.query(area, predicate="intersects")]
        own = [shape.wkb for shape in outlines]
        others = [(buildings.geometry.iloc[i], _height(buildings["height"].iloc[i]))
                  for i in building_tree.query(area, predicate="intersects")
                  if buildings.geometry.iloc[i].wkb not in own]
        return near_lots, others
    return outlines_for, context_for


def _height(value):
    return None if pd.isna(value) else float(value)


def _read_area(area) -> np.ndarray:
    """Every ground, roof and unsorted point over `area`, a shape in the city's feet."""
    in_scan = gpd.GeoSeries([area], crs=loader.FEET_CRS).to_crs(SCAN_CRS)
    names = tiles_over(in_scan.values, scan_cube())
    # The margin can reach past the tiles measuring buildings needed.
    download_tiles(names)
    points = read_points(names, tuple(in_scan.total_bounds))
    inside = shapely.contains_xy(area, points[:, 0], points[:, 1])
    return points[inside]


def write_points(review: dict, folder: Path, outlines_for: Callable[[dict], list] | None = None,
                 read_area: Callable = _read_area, context_for: Callable | None = None) -> None:
    """Write a points file for every item, and name it in the item's "points".

    With no `outlines_for`, outlines, lot lines and other buildings come from
    the city's layers. Given `outlines_for` alone, no lot lines or other
    buildings are drawn.
    """
    # Imported here because the rules read this module's point codes.
    from alx_zoning_illegal_homes.review.suggest import suggest
    if outlines_for is None:
        outlines_for, context_for = _finders()
    context_for = context_for or (lambda item, area, outlines: ([], []))
    target = folder / "points"
    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("*.json"):
        old.unlink()
    for number, item in enumerate(review["items"]):
        outlines = outlines_for(item)
        center = shapely.Point(item["buildings"][0]["x"], item["buildings"][0]["y"])
        area = shapely.box(*shapely.union_all(outlines or [center]).buffer(MARGIN).bounds)
        try:
            found = read_area(area)
        except OSError as error:
            # One lot's missing view shouldn't cost the whole list. The page
            # says the lot has no view.
            print(f"No scan view for {item.get('address')}: {error}")
            item.pop("points", None)
            continue
        made = points_file(item, outlines, found, *context_for(item, area, outlines))
        name = f"{number}.json"
        (target / name).write_text(json.dumps(made, separators=(",", ":")), encoding="utf-8")
        item["points"] = name
        suggestion = suggest(item, made)
        if suggestion:
            item["suggestion"] = suggestion
        else:
            item.pop("suggestion", None)
