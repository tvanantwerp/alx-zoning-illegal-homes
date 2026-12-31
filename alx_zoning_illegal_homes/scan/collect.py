"""The ``measure-buildings`` command: measure every building's height from the laser scan.

It downloads the parts of the scan over the city's buildings (about 6 GB, kept
in the data folder), measures each building, and rewrites the committed table
that the map build reads. Run it again after the city updates its building
layer, so that newly drawn buildings are measured too. It uses the copy of
that layer already in the data folder, so refresh the city's data first.
"""
from concurrent.futures import ProcessPoolExecutor

import geopandas as gpd
import pandas as pd
import shapely

from alx_zoning_illegal_homes.downloader.download import get_data
from alx_zoning_illegal_homes.mapper import loader
from alx_zoning_illegal_homes.scan.heights import (
    LABELS, TABLE_PATH, compare_heights, write_table)
from alx_zoning_illegal_homes.scan.measure import RING_OUTER, measure
from alx_zoning_illegal_homes.scan.tiles import (
    SCAN_CRS, download_tiles, read_points, scan_cube, tile_box, tiles_over)

# Buildings are measured in blocks this wide, in feet, to keep memory use low.
BLOCK = 750.0
# Slightly wider than the ring of ground measured around each building.
MARGIN = RING_OUTER + 2.0
WORKERS = 6


def _measure_block(outlines: list, names: list[str], bounds: tuple) -> list[dict]:
    points = read_points(names, bounds)
    near = shapely.STRtree(shapely.points(points[:, :2]))
    return [vars(measure(outline, points[near.query(shapely.box(*outline.buffer(MARGIN).bounds))]))
            for outline in outlines]


def _blocks(buildings: gpd.GeoDataFrame, names: list[str]):
    """Yield each block's building labels and what `_measure_block` needs for them."""
    cube = scan_cube()
    boxes = shapely.STRtree([tile_box(name, cube) for name in names])
    centers = buildings.geometry.centroid
    for _, block in buildings.groupby([centers.x // BLOCK, centers.y // BLOCK]):
        around = block.geometry.buffer(MARGIN).to_crs(SCAN_CRS)
        bounds = tuple(around.total_bounds)
        touching = boxes.query(shapely.box(*bounds), predicate="intersects")
        yield block.index, (list(block.geometry), [names[i] for i in touching], bounds)


def measure_all(buildings: gpd.GeoDataFrame, workers: int = WORKERS) -> pd.DataFrame:
    """Measure every building from downloaded tiles and return the table's rows."""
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
        index=[label for block in labels for label in block]).reindex(buildings.index)
    centers = buildings.geometry.centroid
    return pd.DataFrame({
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
    })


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
    table = measure_all(buildings)
    write_table(table)
    print(f"Measured {len(table):,} buildings in {TABLE_PATH}.\n\n{summary(table)}")


if __name__ == "__main__":
    main()
