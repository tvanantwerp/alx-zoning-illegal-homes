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


def points_file(item: dict, outlines: list, points: np.ndarray) -> dict:
    """What the page needs to draw one item: outlines, heights above ground, and points."""
    first = item["buildings"][0]
    origin = (first["x"], first["y"])
    ground = first["ground"] if first["ground"] is not None else float(np.median(points[:, 2]))
    parts = [part for shape in outlines
             for part in getattr(shape, "geoms", [shape])]
    return {
        "origin": [origin[0], origin[1]],
        "ground": ground,
        "angle": long_side(outlines) if outlines else 0.0,
        "outlines": [_local(part, origin) for part in parts],
        "buildings": [{"city": b["city_height"], "scan": b["scan_height"]}
                      for b in item["buildings"]],
        "points": pack(points, origin, ground),
    }


def _outline_finder() -> Callable[[dict], list]:
    """Find an item's building outlines in the city's building layer."""
    buildings = loader.load_buildings()

    def outlines_for(item):
        rows = pd.DataFrame(item["buildings"])
        matched = match_table(buildings, rows)
        return list(buildings.geometry.loc[matched.index])
    return outlines_for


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
                 read_area: Callable = _read_area) -> None:
    """Write a points file for every item, and name it in the item's "points"."""
    outlines_for = outlines_for or _outline_finder()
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
        made = points_file(item, outlines, found)
        name = f"{number}.json"
        (target / name).write_text(json.dumps(made, separators=(",", ":")), encoding="utf-8")
        item["points"] = name
