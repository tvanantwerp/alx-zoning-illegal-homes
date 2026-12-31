"""The ``compare-assessments`` command: set the assessor's records beside the city's map records.

The city's building layer and the assessor both give a home's floor space,
stories and year built, and they often disagree. Neither is known to be right
every time, so this keeps both values and labels each pair. It doesn't pick
one, and the map's answers don't use the assessor's values.

A home is compared only when it is the only home on its lot and the lot has
only one assessment record. Otherwise there is no telling which record
belongs to which home. Every record is still in ``RECORDS_PATH``.
"""
import argparse
from pathlib import Path

import pandas as pd

from alx_zoning_illegal_homes.assessments.records import (
    RECORDS_PATH, SOURCE_PATH, copy_records, load_records)
from alx_zoning_illegal_homes.downloader.download import DATA_DIR
from alx_zoning_illegal_homes.mapper import loader
from alx_zoning_illegal_homes.mapper.analyze import WHOLE_BUILDING_SHARE, lots_with_buildings

COMPARISON_PATH = DATA_DIR / "Assessment_Comparison.csv"

SAME, DIFFERS = "same", "differs"
ONLY_ASSESSOR, ONLY_CITY, NEITHER = "only assessor", "only city", "neither"
# Floor space differs, but the building is drawn across a lot line, so the
# city's figure may cover more than this home.
NOT_COMPARABLE = "not comparable"
LABELS = (SAME, DIFFERS, ONLY_ASSESSOR, ONLY_CITY, NEITHER, NOT_COMPARABLE)

# Each fact both sources give: its name, the assessor's column, and the
# largest gap that is only rounding.
FACTS = (
    ("floor_space", "living_area", 0.5),
    ("stories", "stories", 0.01),
    ("year_built", "year_built", 0),
    ("lot_size", "lot_size", 0.5),
)
# Facts only the assessor gives.
ASSESSOR_ONLY = ("total_basement", "finished_basement", "full_baths", "half_baths",
                 "building_type")


def _known(value) -> bool:
    return not pd.isna(value) and value > 0


def compare_values(city, assessor, tolerance: float) -> str:
    """Label one pair of values. Blanks and zeros count as missing."""
    if _known(city) and _known(assessor):
        return SAME if abs(city - assessor) <= tolerance else DIFFERS
    if _known(assessor):
        return ONLY_ASSESSOR
    return ONLY_CITY if _known(city) else NEITHER


def _accounts(parcel_ids: list[str]) -> list[int]:
    """The assessor's account numbers among a lot's parcel IDs.

    The others are map, block and lot numbers, such as "075.01-04-08".
    """
    return [int(each) for each in parcel_ids if each.isdigit()]


def compare(lots: pd.DataFrame, placed: pd.DataFrame, records: pd.DataFrame) -> pd.DataFrame:
    """Return one row per matched home, with both sources' values and a label for each pair.

    `lots` and `placed` come from `analyze.lots_with_buildings`. `building_id`
    is the building's row in the city's layer as `loader.load_buildings`
    numbers it.
    """
    by_account = records.set_index("account")
    homes = placed[placed["is_home"]]
    homes = homes[~homes["lot_id"].duplicated(keep=False)]
    rows = []
    for _, home in homes.iterrows():
        lot = lots.loc[home["lot_id"]]
        accounts = _accounts(lot["parcel_ids"])
        if len(accounts) != 1 or accounts[0] not in by_account.index:
            continue
        record = by_account.loc[accounts[0]]
        city = {"floor_space": home["BSIZE"], "stories": home["STORIES"],
                "year_built": home["YEARBLT"], "lot_size": lot["recorded_area"]}
        row = {"account": accounts[0], "address": lot["address"],
               "building_id": home["building_id"]}
        for fact, column, tolerance in FACTS:
            row[f"city_{fact}"] = city[fact] if _known(city[fact]) else None
            row[f"assessor_{fact}"] = record[column]
            row[fact] = compare_values(city[fact], record[column], tolerance)
        if home["share"] < WHOLE_BUILDING_SHARE and row["floor_space"] == DIFFERS:
            row["floor_space"] = NOT_COMPARABLE
        row.update({name: record[name] for name in ASSESSOR_ONLY})
        rows.append(row)
    return pd.DataFrame(rows)


def summary(comparison: pd.DataFrame) -> str:
    """Count the labels for each fact, as a small table."""
    facts = [fact for fact, _, _ in FACTS]
    return comparison[facts].apply(lambda labels: labels.value_counts()).reindex(
        LABELS).fillna(0).astype(int).to_string()


def main() -> None:
    """Run ``compare-assessments`` from the command line."""
    parser = argparse.ArgumentParser(
        description="Copy the assessor's records and set them beside the city's map records.")
    parser.add_argument("--source", type=Path, default=SOURCE_PATH,
                        help="the properties.json file written by the "
                             "alexandria-va-property-taxes project (default: %(default)s)")
    args = parser.parse_args()
    if not args.source.exists():
        parser.exit(2, f"{args.source} is missing. Use --source to say where it is.\n")
    print(f"Copied {copy_records(args.source, RECORDS_PATH)} records to {RECORDS_PATH}.")
    lots, placed = lots_with_buildings(loader.load_lots(), loader.load_buildings())
    comparison = compare(lots, placed, load_records(RECORDS_PATH))
    comparison.to_csv(COMPARISON_PATH, index=False)
    print(f"Compared {len(comparison)} homes in {COMPARISON_PATH}.\n\n{summary(comparison)}")


if __name__ == "__main__":
    main()
