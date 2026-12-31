"""The table of roof faces measured from the laser scan, and how homes are matched to it.

The table is a committed, compressed file with one line per home, because
measuring means downloading several gigabytes. It holds the faces of every
roof the scan shows clearly. As in `scan.heights`, a home gets a measurement
only when its outline has the same center and size as the one measured.
"""
import json
import lzma
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import MultiPolygon, Polygon

from alx_zoning_illegal_homes.scan.heights import MAX_CENTER_SHIFT, MAX_SIZE_CHANGE

FACES_PATH = Path(__file__).with_name("roof_faces.jsonl.xz")
# The scan was flown in December 2022. The city's year is the best hint of
# what was built since, and nearly every home it dates to 2023 or later shows
# as bare ground. A home dated 2022 may not have been finished.
FIRST_YEAR_NOT_SCANNED = 2022
# A roof flatter than this, in degrees, is a flat roof with some drainage. It is
# a little over 2 inches of rise per foot.
FLAT_SLOPE = 10.0


@dataclass
class Face:
    """One flat face of a roof.

    `shape` is its outline on the city's grid, with each corner's height
    above the ground. `slope` is in degrees, and `uphill` is the direction
    it rises toward, in degrees counterclockwise from east. `eaves` and
    `top` are the heights of its low and high edges. `dormer_share` is the
    width of the dormers on it as a share of its own, and `dormer_eaves` how
    high those dormers' eaves are. `ends_high` means nothing carries on past
    its top edge, as with a roof that slopes one way.
    """

    shape: Polygon | MultiPolygon
    slope: float
    uphill: float
    eaves: float
    top: float
    dormer_share: float = 0.0
    dormer_eaves: float | None = None
    ends_high: bool = False


def _rings(shape, x: float, y: float) -> list:
    """A shape's corners as whole tenths of a foot from (x, y), to keep the table small."""
    parts = shape.geoms if shape.geom_type == "MultiPolygon" else [shape]
    return [[np.rint((np.array(ring.coords)[:-1] - (x, y, 0)) * 10).astype(int).tolist()
             for ring in (part.exterior, *part.interiors)] for part in parts]


def _shape(parts: list, x: float, y: float) -> Polygon | MultiPolygon:
    polygons = []
    for rings in parts:
        shell, *holes = (np.array(ring) / 10 + (x, y, 0) for ring in rings)
        polygons.append(Polygon(shell, holes))
    return MultiPolygon(polygons) if len(polygons) > 1 else polygons[0]


def write_faces(homes: list[tuple], path: Path = FACES_PATH) -> None:
    """Write each home's (x, y, area, faces), sorted by place, leaving out homes with no faces."""
    lines = []
    for x, y, area, faces in sorted(homes, key=lambda home: home[:3]):
        if faces:
            lines.append(json.dumps([x, y, area, [
                [_rings(face.shape, x, y), round(face.slope, 1), round(face.uphill),
                 round(face.eaves, 1), round(face.top, 1), round(face.dormer_share, 2),
                 None if face.dormer_eaves is None else round(face.dormer_eaves, 1),
                 int(face.ends_high)] for face in faces]], separators=(",", ":")))
    path.write_bytes(lzma.compress(("\n".join(lines) + "\n").encode()))


def read_faces(path: Path = FACES_PATH) -> list[tuple]:
    """Read back what `write_faces` wrote."""
    homes = []
    for line in lzma.decompress(path.read_bytes()).decode().splitlines():
        x, y, area, faces = json.loads(line)
        homes.append((x, y, area, [Face(_shape(parts, x, y), *numbers, bool(ends_high))
                                   for parts, *numbers, ends_high in faces]))
    return homes


def add_roofs(buildings: gpd.GeoDataFrame, homes: list[tuple] | None = None) -> gpd.GeoDataFrame:
    """Add a "roof" column: a home's roof faces, or an empty list where the scan can't say.

    That is where its reading wasn't clear, where the city has redrawn the
    home since it was measured, and where the city says it was built after
    the scan.
    """
    homes = read_faces() if homes is None else homes
    buildings = buildings.copy()
    roofs = {}
    wanted = buildings[buildings["is_home"]
                       & ~(buildings["YEARBLT"].fillna(0) >= FIRST_YEAR_NOT_SCANNED)]
    if homes and len(wanted):
        measured = gpd.GeoDataFrame(
            {"row": range(len(homes)), "measured_area": [home[2] for home in homes]},
            geometry=gpd.points_from_xy([home[0] for home in homes], [home[1] for home in homes]),
            crs=buildings.crs)
        centers = gpd.GeoDataFrame({"size": wanted.geometry.area},
                                   geometry=wanted.geometry.centroid, crs=buildings.crs)
        found = gpd.sjoin_nearest(centers, measured, max_distance=MAX_CENTER_SHIFT)
        same = (found["measured_area"] - found["size"]).abs() <= MAX_SIZE_CHANGE * found["size"]
        roofs = {label: homes[row][3] for label, row in found.loc[same, "row"].items()}
    buildings["roof"] = [roofs.get(label, []) for label in buildings.index]
    return buildings
