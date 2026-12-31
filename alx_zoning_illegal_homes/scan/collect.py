"""The ``measure-buildings`` command: measure every building from the laser scan.

It downloads the parts of the scan over the city's buildings (about 6 GB, kept
in the data folder), measures each building, and rewrites the two committed
tables that the map build reads. One holds every building's height, with the
city's beside it. The other holds the faces of each home's roof. A garage or
shed is measured as one simple roof (`scan.measure`), and a home face by face
(`scan.roofs`). Run it again after the city updates its building
layer, so that newly drawn buildings are measured too. It uses the copy of
that layer already in the data folder, so refresh the city's data first.
"""
from concurrent.futures import ProcessPoolExecutor

import geopandas as gpd
import pandas as pd
import shapely

from alx_zoning_illegal_homes.downloader.download import get_data
from alx_zoning_illegal_homes.mapper import loader
from alx_zoning_illegal_homes.mapper.checks import Home
from alx_zoning_illegal_homes.mapper.heights import building_height
from alx_zoning_illegal_homes.scan.faces import FACES_PATH, write_faces
from alx_zoning_illegal_homes.scan.heights import (
    LABELS, TABLE_PATH, compare_heights, write_table)
from alx_zoning_illegal_homes.scan.measure import RING_OUTER, measure
from alx_zoning_illegal_homes.scan.roofs import measure_roof
from alx_zoning_illegal_homes.scan.tiles import (
    SCAN_CRS, download_tiles, read_points, scan_cube, tile_box, tiles_over)

# Buildings are measured in blocks this wide, in feet, to keep memory use low.
BLOCK = 750.0
# Slightly wider than the ring of ground measured around each building.
MARGIN = RING_OUTER + 2.0
WORKERS = 6
# What the table says about a home's roof only. It is blank for garages and sheds.
HOME_COLUMNS = ["eaves", "shape", "ordinance_height", "dormers"]


def _measure_home(outline, sections: list, apartment: bool, points) -> dict:
    """Measure a home's roof face by face, and sum up its tallest part."""
    roof = measure_roof(outline, points)
    row = {"reading": roof.reading, "ground": roof.ground, "faces": roof.faces}
    found = building_height(Home(outline, sections=sections, roof=roof.faces), apartment)
    if found is None or not found.measured:
        return row
    return row | {"height": found.peak, "eaves": found.eaves, "shape": found.shape,
                  "ordinance_height": found.height,
                  "dormers": max(face.dormer_share for face in roof.faces)}


def _measure_block(jobs: list[tuple], names: list[str], bounds: tuple) -> list[dict]:
    """Measure the buildings of one block. Each job is an outline, and for a home,
    its roof sections and whether it is an apartment building."""
    points = read_points(names, bounds)
    near = shapely.STRtree(shapely.points(points[:, :2]))
    rows = []
    for outline, *home in jobs:
        around = points[near.query(shapely.box(*outline.buffer(MARGIN).bounds))]
        if home:
            rows.append(_measure_home(outline, *home, around))
        else:
            found = measure(outline, around)
            rows.append({"reading": found.reading, "ground": found.ground, "height": found.height})
    return rows


def _job(building) -> tuple:
    if not building.is_home:
        return (building.geometry,)
    return building.geometry, building.sections, building.BTYPE not in loader.HOUSE_TYPES


def _blocks(buildings: gpd.GeoDataFrame, names: list[str]):
    """Yield each block's building labels and what `_measure_block` needs for them."""
    cube = scan_cube()
    boxes = shapely.STRtree([tile_box(name, cube) for name in names])
    centers = buildings.geometry.centroid
    for _, block in buildings.groupby([centers.x // BLOCK, centers.y // BLOCK]):
        around = block.geometry.buffer(MARGIN).to_crs(SCAN_CRS)
        bounds = tuple(around.total_bounds)
        touching = boxes.query(shapely.box(*bounds), predicate="intersects")
        yield block.index, ([_job(building) for building in block.itertuples()],
                            [names[i] for i in touching], bounds)


def measure_all(buildings: gpd.GeoDataFrame,
                workers: int = WORKERS) -> tuple[pd.DataFrame, list[tuple]]:
    """Measure every building from downloaded tiles.

    Returns the height table's rows, and each home's place, size and roof
    faces for `faces.write_faces`.
    """
    around = buildings.geometry.buffer(MARGIN).to_crs(SCAN_CRS)
    names = tiles_over(around.values, scan_cube())
    labels, jobs = zip(*_blocks(buildings, names))
    if workers == 1:
        results = [_measure_block(*job) for job in jobs]
    else:
        with ProcessPoolExecutor(workers) as pool:
            results = list(pool.map(_measure_block, *zip(*jobs)))
    found = pd.DataFrame(
        [row for rows in results for row in rows],
        index=[label for block in labels for label in block],
        columns=["reading", "ground", "height", *HOME_COLUMNS, "faces"]).reindex(buildings.index)
    centers = buildings.geometry.centroid
    table = pd.DataFrame({
        "x": centers.x.round(1),
        "y": centers.y.round(1),
        "area": buildings.geometry.area.round(1),
        "type": buildings["BTYPE"],
        "ground": found["ground"].astype(float).round(1),
        "city_height": buildings["height"].astype(float),
        "scan_height": found["height"].astype(float).round(1),
        "label": [compare_heights(city, scan) for city, scan
                  in zip(buildings["height"], found["height"].astype(float).round(1))],
        "reading": found["reading"],
        "eaves": found["eaves"].astype(float).round(1),
        "shape": found["shape"],
        "ordinance_height": found["ordinance_height"].astype(float).round(1),
        "dormers": found["dormers"].astype(float).round(2),
    })
    homes = [(x, y, area, faces) for x, y, area, faces
             in zip(table["x"], table["y"], table["area"], found["faces"])
             if isinstance(faces, list) and faces]
    return table, homes


def summary(table: pd.DataFrame) -> str:
    """Count the labels for each type of building, as a small table."""
    return pd.crosstab(table["type"].fillna("not given"), table["label"]).reindex(
        columns=list(LABELS), fill_value=0).to_string()


def main() -> None:
    """Run ``measure-buildings`` from the command line."""
    get_data()
    buildings = loader.load_buildings()
    around = buildings.geometry.buffer(MARGIN).to_crs(SCAN_CRS)
    names = tiles_over(around.values, scan_cube())
    print(f"The scan has {len(names):,} pieces over the city's buildings.", flush=True)
    print(f"Downloaded {download_tiles(names):,} new pieces.", flush=True)
    table, homes = measure_all(buildings)
    write_table(table)
    write_faces(homes)
    print(f"Measured {len(table):,} buildings in {TABLE_PATH}.")
    print(f"Wrote the roof faces of {len(homes):,} homes to {FACES_PATH}.\n\n{summary(table)}")


if __name__ == "__main__":
    main()
