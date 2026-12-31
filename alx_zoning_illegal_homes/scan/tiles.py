"""Download the parts of the federal laser scan that cover the city's buildings.

The US Geological Survey publishes the scan as "Entwine Point Tiles": a cube
around the whole area, cut in half along each side again and again. Each
tile is one small file named "depth-x-y-z". A tile holds a thin sample of the
points in its cube, and its eight children hold more of them, so every point
near a building means reading the tiles of every depth over it. The index
files under "ept-hierarchy" say which tiles exist and how many points each
holds. A count of -1 means that the tile's own index file has the rest.

Tiles are kept in the data folder, so a stopped download picks up where it
left off, and later work can read them again without downloading.
"""
import json
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests
import shapely
from pyproj import Transformer

from alx_zoning_illegal_homes.downloader.download import DATA_DIR, download_file
from alx_zoning_illegal_homes.mapper.loader import FEET_CRS

SCAN_URL = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/VA_NorthernVA_1_B22"
SCAN_DIR = DATA_DIR / "laser_scan"
# The scan's map grid. Its heights are in meters too.
SCAN_CRS = "EPSG:3857"
FEET_PER_METER = 3937 / 1200
DOWNLOADS_AT_ONCE = 16
RETRY_WAIT = 5

# What the scan's makers call each kind of point. They marked most house roofs
# as buildings, but left trees and many garages and sheds "unassigned".
UNASSIGNED, GROUND, BUILDING = 1, 2, 6


def _download(url: str, path: Path) -> None:
    """Download one of the scan's files, trying again if the connection drops."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(5):
        try:
            download_file(url, path)
            return
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(RETRY_WAIT)


def _index_page(name: str) -> dict[str, int]:
    """Read one of the scan's index files, keeping a copy in the data folder."""
    path = SCAN_DIR / "index" / f"{name}.json"
    if not path.exists():
        _download(f"{SCAN_URL}/ept-hierarchy/{name}.json", path)
    return json.loads(path.read_text(encoding="utf-8"))


def scan_cube() -> tuple[float, float, float]:
    """The west edge, south edge and width of the cube that the tiles divide."""
    path = SCAN_DIR / "ept.json"
    if not path.exists():
        _download(f"{SCAN_URL}/ept.json", path)
    west, south, _, east, _, _ = json.loads(path.read_text(encoding="utf-8"))["bounds"]
    return west, south, east - west


def tile_box(name: str, cube: tuple[float, float, float]):
    """The ground a tile covers, as a rectangle in the scan's grid."""
    west, south, width = cube
    depth, x, y, _ = map(int, name.split("-"))
    size = width / 2 ** depth
    return shapely.box(west + x * size, south + y * size,
                       west + (x + 1) * size, south + (y + 1) * size)


def tiles_over(shapes: Iterable, cube: tuple[float, float, float],
               read_page=_index_page) -> list[str]:
    """Name every tile, at every depth, that touches one of `shapes` and holds points."""
    tree = shapely.STRtree(list(shapes))
    touches = {}
    found = []

    def over(name):
        column = name.rsplit("-", 1)[0]
        if column not in touches:
            touches[column] = len(tree.query(tile_box(name, cube), predicate="intersects")) > 0
        return touches[column]

    pages = ["0-0-0-0"]
    with ThreadPoolExecutor(DOWNLOADS_AT_ONCE) as pool:
        while pages:
            entries = [entry for page in pool.map(read_page, pages) for entry in page.items()]
            wanted = [(name, count) for name, count in entries if count != 0 and over(name)]
            pages = [name for name, count in wanted if count == -1]
            found += [name for name, count in wanted if count > 0]
    return sorted(set(found))


def tile_path(name: str) -> Path:
    """Where a tile is kept in the data folder."""
    return SCAN_DIR / "tiles" / f"{name}.laz"


def _fetch(name: str) -> None:
    _download(f"{SCAN_URL}/ept-data/{name}.laz", tile_path(name))


def download_tiles(names: Iterable[str]) -> int:
    """Download the tiles that aren't in the data folder yet, and return how many that was."""
    missing = [name for name in names if not tile_path(name).exists()]
    with ThreadPoolExecutor(DOWNLOADS_AT_ONCE) as pool:
        for done, _ in enumerate(pool.map(_fetch, missing), start=1):
            if done % 1000 == 0:
                print(f"Downloaded {done:,} of {len(missing):,} pieces of the scan...", flush=True)
    return len(missing)


def read_points(names: Iterable[str], bounds: tuple[float, float, float, float]) -> np.ndarray:
    """Read the ground, building and unassigned points inside `bounds` from downloaded tiles.

    `bounds` is in the scan's grid. Returns one row per point: x, y and
    height in feet on the city's grid, the kind of point, and 1 if the laser
    pulse went no farther than this point, or 0 if it carried on to something
    lower, as it does through a tree. Points marked as noise, water or bridges
    are left out.
    """
    import laspy  # Only this command needs it, so the map build does without.

    west, south, east, north = bounds
    rows = [np.empty((0, 5))]
    for name in names:
        tile = laspy.read(tile_path(name))
        x, y, kind = np.asarray(tile.x), np.asarray(tile.y), np.asarray(tile.classification)
        keep = ((x >= west) & (x <= east) & (y >= south) & (y <= north)
                & np.isin(kind, (UNASSIGNED, GROUND, BUILDING)))
        last = np.asarray(tile.return_number) >= np.asarray(tile.number_of_returns)
        rows.append(np.column_stack([x, y, np.asarray(tile.z), kind, last])[keep])
    points = np.vstack(rows)
    to_feet = Transformer.from_crs(SCAN_CRS, FEET_CRS, always_xy=True)
    points[:, 0], points[:, 1] = to_feet.transform(points[:, 0], points[:, 1])
    points[:, 2] *= FEET_PER_METER
    return points
