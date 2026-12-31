"""Lots where the city's data or the laser scan decides the answer on a building's height.

Three kinds of conflict are listed. For each, the map's analysis is run once
as it is, and once with every such building switched to the other source. A
lot goes in the list only when its status (illegal, too close to call, no
problem found) changes.

- Garage or shed height: the two sources differ. The map uses the city's.
- A garage or shed the city has a height for, where the scan sees no
  building. The map keeps the building.
- Home height: the two peaks are more than 3 ft apart. The map uses the
  scan's roof, and the city's guess is the other choice.
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import geopandas as gpd
import pandas as pd

from alx_zoning_illegal_homes.mapper.analyze import analyze
from alx_zoning_illegal_homes.scan.heights import (DIFFERS, FILLED_TYPE, ONLY_CITY, load_table,
                                                   match_table)

CITY, SCAN = "City's data", "Laser scan"
# The slack the map gives a height measured by the scan, in feet.
HOME_GAP = 3.0


def _feet(value) -> str:
    return f"{round(float(value), 1):g} ft"


@dataclass(frozen=True)
class Kind:
    """One kind of conflict: which rows it covers and how the other source is put in.

    `map_uses` is the source the map uses today. `targets` narrows the
    buildings matched to rows down to those the switch acts on.
    """
    name: str
    question: str
    map_uses: str
    rows: Callable[[pd.DataFrame], pd.DataFrame]
    targets: Callable[[gpd.GeoDataFrame, pd.Series], pd.Series]
    switch: Callable[[gpd.GeoDataFrame, pd.Series, pd.DataFrame], gpd.GeoDataFrame]
    values: Callable[[pd.Series], dict[str, str]]


def _garages(buildings, matched):
    return matched[buildings.loc[matched.index, "BTYPE"].eq(FILLED_TYPE).values]


def _homes(buildings, matched):
    return matched[buildings.loc[matched.index, "is_home"].astype(bool).values]


def _use_scan_height(buildings, targets, table):
    buildings = buildings.copy()
    buildings["height"] = buildings["height"].astype(float)
    buildings.loc[targets.index, "height"] = table.loc[targets.values, "scan_height"].values
    buildings.loc[targets.index, "height_from_scan"] = True
    return buildings


def _drop(buildings, targets, _table):
    return buildings.drop(index=targets.index)


def _without_roofs(buildings, targets, _table):
    buildings = buildings.copy()
    buildings["roof"] = [[] if label in targets.index else roof
                         for label, roof in buildings["roof"].items()]
    return buildings


KINDS = (
    Kind("garage-height", "Garage or shed height", CITY,
         rows=lambda t: t[(t["type"] == FILLED_TYPE) & (t["label"] == DIFFERS)],
         targets=_garages, switch=_use_scan_height,
         values=lambda r: {CITY: _feet(r["city_height"]), SCAN: _feet(r["scan_height"])}),
    Kind("missing-garage", "Is this garage or shed there?", CITY,
         rows=lambda t: t[(t["type"] == FILLED_TYPE) & (t["label"] == ONLY_CITY)
                          & (t["reading"] == "no building there")],
         targets=_garages, switch=_drop,
         values=lambda r: {CITY: _feet(r["city_height"]), SCAN: "No building"}),
    Kind("home-height", "Home height", SCAN,
         rows=lambda t: t[(t["label"] == DIFFERS) & (t["reading"] == "clear")
                          & ((t["city_height"] - t["scan_height"]).abs() > HOME_GAP)],
         targets=_homes, switch=_without_roofs,
         values=lambda r: {CITY: f"Peak {_feet(r['city_height'])}",
                           SCAN: f"Peak {_feet(r['scan_height'])}"}),
)


def changed_lots(base: gpd.GeoDataFrame, switched: gpd.GeoDataFrame) -> list[int]:
    """The lots whose status differs between the two runs."""
    return base.index[base["status"] != switched["status"]].tolist()


def _lot_answers(results, lot_id) -> tuple[str, list[str]]:
    lot = results.loc[lot_id]
    return lot["status"], list(lot["reasons"]) + list(lot["close_reasons"])


def items_for(kind: Kind, rows: pd.DataFrame, base: gpd.GeoDataFrame,
              switched: gpd.GeoDataFrame) -> list[dict]:
    """One item for each lot that holds some of `rows` and whose status changed."""
    changed = set(changed_lots(base, switched))
    points = gpd.GeoDataFrame(rows.reset_index(drop=True),
                              geometry=gpd.points_from_xy(rows["x"], rows["y"]), crs=base.crs)
    placed = gpd.sjoin(points, base[["geometry"]], predicate="within")
    placed = placed[placed["index_right"].isin(changed)]
    lon_lat = placed.geometry.to_crs("EPSG:4326")
    other = SCAN if kind.map_uses == CITY else CITY
    items = []
    for lot_id, group in placed.sort_values(["x", "y"]).groupby("index_right", sort=False):
        first = group.iloc[0]
        shown = [kind.values(row) for _, row in group.iterrows()]
        now, now_reasons = _lot_answers(base, lot_id)
        then, then_reasons = _lot_answers(switched, lot_id)
        items.append({
            "id": f"{kind.name}:{first['x']:.1f},{first['y']:.1f}",
            "kind": kind.name,
            "address": base.loc[lot_id, "address"],
            "lot_id": int(lot_id),
            "question": kind.question,
            "values": {source: "; ".join(v[source] for v in shown) for source in (CITY, SCAN)},
            "status": {kind.map_uses: now, other: then},
            "reasons": {kind.map_uses: now_reasons, other: then_reasons},
            "lat": round(lon_lat.loc[group.index[0]].y, 6),
            "lon": round(lon_lat.loc[group.index[0]].x, 6),
            "ground": float(first["ground"]),
        })
    return items


def build() -> dict:
    """Run the analysis as is and once per kind, and list the lots whose answer changes."""
    table = load_table()
    base = analyze()
    items = []
    for kind in KINDS:
        rows = kind.rows(table)
        used = {}

        def switch(buildings, kind=kind, rows=rows, used=used):
            targets = kind.targets(buildings, match_table(buildings, rows))
            used["rows"] = rows.loc[sorted(set(targets.values))]
            return kind.switch(buildings, targets, table)

        switched = analyze(switch=switch)
        found = items_for(kind, used["rows"], base, switched)
        print(f"{kind.question}: {len(rows)} conflicts, {len(found)} lots change")
        items.extend(found)
    return {
        "name": "heights",
        "title": "Building heights where the source decides the answer",
        "built": date.today().isoformat(),
        "sources": [CITY, SCAN],
        "items": sorted(items, key=lambda item: (item["address"] or "", item["id"])),
    }
