"""Copy the assessor's property records out of the alexandria-va-property-taxes project.

That project collects the city's real estate assessment pages into one JSON
file. Only the facts about buildings and land are copied. Owners, sales and
assessed values stay behind, because no zoning rule uses them. The copy goes
in the data folder, which git ignores.
"""
import html
import json
import re
from pathlib import Path

import pandas as pd

from alx_zoning_illegal_homes.downloader.download import DATA_DIR

SOURCE_PATH = (DATA_DIR.parent.parent / "alexandria-va-property-taxes"
               / "data" / "properties.json")
RECORDS_PATH = DATA_DIR / "Assessment_Records.csv"
# Years before this are typing mistakes, such as 197.
EARLIEST_YEAR = 1600
# The living area written when the real one is missing, in square feet.
PLACEHOLDER_AREA = 1

# Our column names, and what the scraper calls each one.
SCRAPED_NAMES = {
    "account": "account",
    "property_class": "type",
    "building_type": "buildingType",
    "living_area": "livingArea",
    "total_basement": "totalBasement",
    "finished_basement": "finishedBasement",
    "full_baths": "fullBaths",
    "half_baths": "halfBaths",
    "year_built": "yearBuilt",
    "lot_size": "lotSize",
}
COLUMNS = [*SCRAPED_NAMES, "stories"]

_NUMBER_WORDS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4}
_STORIES = re.compile(r"(\d+(?:\.\d+)?|ONE|TWO|THREE|FOUR)(?:\s+(\d)/(\d))?\s+STORY\b")


def stories_from(building_type) -> float | None:
    """Read the number of stories from a building type, or None when it gives none.

    The assessor writes it several ways: "1.75 STORY FIN", "2½ STORY",
    "TOWNHOUSE 3 1/2 STORY" and "TOWNHOUSE TWO STORY". Condo types such as
    "CONDO <= 3 STORIES" give only a range, so they have no story count.
    """
    if not isinstance(building_type, str):
        return None
    match = _STORIES.search(building_type.replace("½", " 1/2"))
    if match is None:
        return None
    whole, top, bottom = match.groups()
    stories = float(_NUMBER_WORDS.get(whole) or whole)
    return stories + int(top) / int(bottom) if top else stories


def _record(scraped: dict) -> dict:
    """Pick the wanted facts out of one scraped property."""
    record = {name: scraped.get(key) for name, key in SCRAPED_NAMES.items()}
    if record["building_type"]:
        record["building_type"] = html.unescape(record["building_type"])
    if record["year_built"] and record["year_built"] < EARLIEST_YEAR:
        record["year_built"] = None
    if record["living_area"] == PLACEHOLDER_AREA:
        record["living_area"] = None
    record["lot_size"] = record["lot_size"] or None
    record["stories"] = stories_from(record["building_type"])
    return record


def copy_records(source: Path, destination: Path) -> int:
    """Copy the wanted facts from the scraper's file, and return how many properties it held.

    The scraper leaves an empty entry for each property it skipped, and those
    are dropped.
    """
    properties = json.loads(source.read_text(encoding="utf-8"))
    records = pd.DataFrame([_record(each) for each in properties if each], columns=COLUMNS)
    records.sort_values("account").to_csv(destination, index=False)
    return len(records)


def load_records(path: Path) -> pd.DataFrame:
    """Read the copied records, one row per account."""
    return pd.read_csv(path)
