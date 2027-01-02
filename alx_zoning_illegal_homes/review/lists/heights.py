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
import numpy as np
import pandas as pd

from alx_zoning_illegal_homes.mapper import loader
from alx_zoning_illegal_homes.mapper.analyze import analyze, lots_with_buildings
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
    """The lots whose status differs between the two runs.

    Raises ValueError when the runs don't number the same lots the same way,
    which would pair up different lots.
    """
    if not (base.index.equals(switched.index)
            and base.geometry.geom_equals(switched.geometry).all()):
        raise ValueError("The two runs didn't divide the city into the same lots.")
    return base.index[base["status"] != switched["status"]].tolist()


def row_lots(targets: pd.Series, buildings: gpd.GeoDataFrame,
             placed: pd.DataFrame) -> pd.DataFrame:
    """Each switched row with every lot its building stands on, as "row" and "lot_id".

    `targets` maps a building's label to its row, and `placed` is the
    analysis's placement of buildings on lots. A building drawn across several
    lots, such as a row of townhouses, stands on each of them.
    """
    ids = pd.DataFrame({"building_id": buildings.loc[targets.index, "building_id"].values,
                        "row": targets.values})
    return ids.merge(placed[["building_id", "lot_id"]], on="building_id")[["row", "lot_id"]]


def _number(value):
    return None if pd.isna(value) else float(value)


def _building(row) -> dict:
    """What the points step needs to find one building and draw its heights."""
    return {key: _number(row[key])
            for key in ("x", "y", "area", "city_height", "scan_height", "ground")}


# The rules that measure a building's height, whose measured values the page shows.
HEIGHT_RULES = ("height", "height_near_street", "height_at_rear", "accessory_height")


def _checked(results, lot_id) -> list[dict]:
    """The heights the lot's height rules measured, and their limits."""
    rules = results.loc[lot_id, "rule_results"] if "rule_results" in results else None
    if not isinstance(rules, list):
        return []
    return [{"name": row.name, "measured": round(row.measured, 1),
             "required": None if row.required is None else round(row.required, 1),
             "status": row.status}
            for row in rules if row.rule in HEIGHT_RULES and row.measured is not None]


def _lot_answers(results, lot_id) -> tuple[str, list[str]]:
    lot = results.loc[lot_id]
    return lot["status"], list(lot["reasons"]) + list(lot["close_reasons"])


def items_for(kind: Kind, rows: pd.DataFrame, on: pd.DataFrame, base: gpd.GeoDataFrame,
              switched: gpd.GeoDataFrame) -> list[dict]:
    """One item for each lot that a switched building stands on and whose status changed.

    `on` pairs each of `rows` with the lots its building stands on (see `row_lots`).
    An item's id is the kind and the first building's center. When that building
    stands on several lots, the lot's own center is added, so each lot's item
    keeps its own answer.
    """
    changed = set(changed_lots(base, switched))
    on = on[on["lot_id"].isin(changed)]
    lots_per_row = on.groupby("row")["lot_id"].nunique()
    other = SCAN if kind.map_uses == CITY else CITY
    items = []
    for lot_id, pairs in on.groupby("lot_id"):
        group = rows.loc[pairs["row"].unique()].sort_values(["x", "y"])
        first = group.iloc[0]
        point = gpd.GeoSeries(gpd.points_from_xy([first["x"]], [first["y"]]), crs=base.crs)
        lon_lat = point.to_crs("EPSG:4326").iloc[0]
        item_id = f"{kind.name}:{first['x']:.1f},{first['y']:.1f}"
        if lots_per_row[group.index[0]] > 1:
            center = base.geometry.loc[lot_id].representative_point()
            item_id += f"@{center.x:.0f},{center.y:.0f}"
        shown = [kind.values(row) for _, row in group.iterrows()]
        now, now_reasons = _lot_answers(base, lot_id)
        then, then_reasons = _lot_answers(switched, lot_id)
        items.append({
            "id": item_id,
            "kind": kind.name,
            "address": base.loc[lot_id, "address"],
            "lot_id": int(lot_id),
            "question": kind.question,
            "values": {source: "; ".join(v[source] for v in shown) for source in (CITY, SCAN)},
            "status": {kind.map_uses: now, other: then},
            "reasons": {kind.map_uses: now_reasons, other: then_reasons},
            "checked": {kind.map_uses: _checked(base, lot_id), other: _checked(switched, lot_id)},
            "lat": round(lon_lat.y, 6),
            "lon": round(lon_lat.x, 6),
            "ground": float(first["ground"]),
            "buildings": [_building(row) for _, row in group.iterrows()],
        })
    return items


def build() -> dict:
    """Run the analysis as is and once per kind, and list the lots whose answer changes."""
    table = load_table()
    base = analyze()
    items = []
    placed = None
    for kind in KINDS:
        rows = kind.rows(table)
        used = {}

        def switch(buildings, kind=kind, rows=rows, used=used):
            used["buildings"] = buildings
            used["targets"] = kind.targets(buildings, match_table(buildings, rows))
            return kind.switch(buildings, used["targets"], table)

        switched = analyze(switch=switch)
        if placed is None:
            # Every run loads the same buildings, so they are placed the way the
            # first run placed them.
            placed = lots_with_buildings(loader.load_lots(), used["buildings"])[1]
        on = row_lots(used["targets"], used["buildings"], placed)
        found = items_for(kind, rows, on, base, switched)
        changed = changed_lots(base, switched)
        listed = {item["lot_id"] for item in found}
        print(f"{kind.question}: {len(rows)} conflicts, {len(changed)} lots change, "
              f"{len(found)} listed")
        if len(changed) > len(listed):
            print(f"  {len(changed) - len(listed)} lots change without a switched building "
                  "of their own, likely through a neighbor's roof. They aren't listed.")
        items.extend(found)
    return {
        "name": "heights",
        "title": "Building heights where the source decides the answer",
        "built": date.today().isoformat(),
        "sources": [CITY, SCAN],
        "items": sorted(items, key=lambda item: (item["address"] or "", item["id"])),
    }


def decided(review: dict, answers: dict) -> tuple[Callable, dict[str, list[str]]]:
    """The switch that puts the owner's answers into the map, and a report of what it does.

    An answer naming the source the map doesn't use switches that row's
    buildings, with the same switch the list was built with. Any other answer
    keeps the map's source. An answer is skipped when its row shows different
    values than the owner saw, and when two answered rows share a building but
    one switches it and the other keeps it. When the map is built, a building
    keeps the map's source if the city's height for it is no longer the one
    its row showed.
    """
    kinds = {kind.name: kind for kind in KINDS}
    report = {"switched": [], "changed since answered": [], "answers disagree": []}
    chosen = []   # (item, switches?) for every answer that still applies
    for item in review["items"]:
        given = answers.get(item["id"])
        if not given:
            continue
        if given.get("values") != item["values"]:
            report["changed since answered"].append(item["address"])
            continue
        kind = kinds[item["kind"]]
        other = SCAN if kind.map_uses == CITY else CITY
        chosen.append((item, given["answer"] == other))

    def keys(item):
        return {(item["kind"], round(b["x"], 1), round(b["y"], 1)) for b in item["buildings"]}
    switching = set().union(*[keys(item) for item, switches in chosen if switches])
    keeping = set().union(*[keys(item) for item, switches in chosen if not switches])
    disputed = switching & keeping
    rows = {name: [] for name in kinds}
    for item, switches in chosen:
        if keys(item) & disputed:
            report["answers disagree"].append(item["address"])
        elif switches:
            report["switched"].append(item["address"])
            rows[item["kind"]].extend(item["buildings"])

    def switch(buildings: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        for name, found in rows.items():
            if not found:
                continue
            table = pd.DataFrame(found).drop_duplicates(["x", "y"]).reset_index(drop=True)
            kind = kinds[name]
            targets = kind.targets(buildings, match_table(buildings, table))
            if len(targets) < len(table):
                print(f"{len(table) - len(targets)} answered {kind.question.lower()} buildings "
                      "weren't found in the city's data, so they keep the map's source.")
            # The map is built from the city's latest data. An answer holds only
            # while the city still says what the owner was shown.
            live = buildings.loc[targets.index, "height"].to_numpy(dtype=float)
            seen = table.loc[targets.values, "city_height"].to_numpy(dtype=float)
            same = np.isclose(live, seen, atol=0.05) | (np.isnan(live) & np.isnan(seen))
            if not same.all():
                print(f"{(~same).sum()} answered {kind.question.lower()} buildings keep the "
                      "map's source, because the city's height has changed since the answer.")
            buildings = kind.switch(buildings, targets[same], table)
        return buildings
    return switch, report
