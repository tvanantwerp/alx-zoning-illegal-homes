"""The table of building heights measured from the laser scan, and how the map uses it.

The table is a committed file, because measuring means downloading several
gigabytes. It keeps the city's height beside the scan's and labels where they
agree or differ. Neither is known to be right every time. The map uses the
scan's height only for a garage or shed the city has no height for.

The city renumbers and redraws buildings, so the table holds no city ID. A
building gets a measurement only when its outline has the same center and
size as the one measured.
"""
from pathlib import Path

import geopandas as gpd
import pandas as pd

TABLE_PATH = Path(__file__).with_name("heights.csv")
FILLED_TYPE = "Garage or shed"

SAME, DIFFERS = "same", "differs"
ONLY_SCAN, ONLY_CITY, NEITHER = "only scan", "only city", "neither"
LABELS = (SAME, DIFFERS, ONLY_SCAN, ONLY_CITY, NEITHER)
# The city gives whole feet, and both sources are a little off, so heights
# this close, in feet, agree.
AGREE_WITHIN = 2.0

# How far a building's center may move, in feet, and its size change, as a
# share, before it is taken for a different building.
MAX_CENTER_SHIFT = 2.0
MAX_SIZE_CHANGE = 0.05


def compare_heights(city, scan) -> str:
    """Label one pair of heights. Blanks count as missing."""
    if pd.notna(city) and pd.notna(scan):
        return SAME if abs(city - scan) <= AGREE_WITHIN else DIFFERS
    if pd.notna(scan):
        return ONLY_SCAN
    return ONLY_CITY if pd.notna(city) else NEITHER


def write_table(table: pd.DataFrame, path: Path = TABLE_PATH) -> None:
    """Write the measurements, sorted by place so that a new run changes few lines."""
    table.sort_values(["x", "y", "area"]).to_csv(path, index=False)


def load_table(path: Path = TABLE_PATH) -> pd.DataFrame:
    """Read the measurements, one row per building."""
    return pd.read_csv(path)


def match_table(buildings: gpd.GeoDataFrame, table: pd.DataFrame) -> pd.Series:
    """Pair each building with the table row measured where it stands.

    A row matches when its center is within `MAX_CENTER_SHIFT` of the
    building's and its area within `MAX_SIZE_CHANGE` of the building's. The
    result maps a building's index to its row's index. Buildings with no
    match are left out.
    """
    rows = gpd.GeoDataFrame({"row": table.index, "area": table["area"].values},
                            geometry=gpd.points_from_xy(table["x"], table["y"]),
                            crs=buildings.crs)
    centers = gpd.GeoDataFrame({"size": buildings.geometry.area},
                               geometry=buildings.geometry.centroid, crs=buildings.crs)
    found = gpd.sjoin_nearest(centers, rows, max_distance=MAX_CENTER_SHIFT)
    found = found[(found["area"] - found["size"]).abs() <= MAX_SIZE_CHANGE * found["size"]]
    return found.groupby(level=0)["row"].first()


def fill_missing_heights(buildings: gpd.GeoDataFrame,
                         table: pd.DataFrame | None = None) -> gpd.GeoDataFrame:
    """Give each garage or shed with no city height the scan's, where it has a clear one.

    Those rows get True in "height_from_scan". Every other row is unchanged.
    """
    table = load_table() if table is None else table
    known = table[table["scan_height"].notna()]
    blank = buildings[(buildings["BTYPE"] == FILLED_TYPE) & buildings["height"].isna()]
    matched = match_table(blank, known)
    measured = known.loc[matched.values, "scan_height"].set_axis(matched.index)
    buildings = buildings.copy()
    buildings["height"] = buildings["height"].astype(float)
    buildings.loc[measured.index, "height"] = measured
    buildings.loc[measured.index, "height_from_scan"] = True
    return buildings
