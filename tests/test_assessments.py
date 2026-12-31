"""Tests for copying the assessor's records and setting them beside the city's map records."""
import json

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from alx_zoning_illegal_homes.assessments.compare import (
    DIFFERS, NEITHER, NOT_COMPARABLE, ONLY_ASSESSOR, ONLY_CITY, SAME, compare, compare_values)
from alx_zoning_illegal_homes.assessments.records import (
    COLUMNS, copy_records, load_records, stories_from)


@pytest.mark.parametrize("building_type, stories", [
    ("2 STORY", 2),
    ("1.75 STORY FIN", 1.75),
    ("2½ STORY UNFIN", 2.5),
    ("TOWNHOUSE TWO STORY", 2),
    ("TOWNHOUSE 3  STORY", 3),
    ("TOWNHOUSE  1 1/2 STORY", 1.5),
    ("TOWNHOUSE 3 3/4 STORY", 3.75),
    ("CONDO <= 3 STORIES", None),
    ("CHURCH", None),
    (None, None),
])
def test_stories_are_read_from_the_building_type(building_type, stories):
    assert stories_from(building_type) == stories


def scraped(account, **values):
    """One property as the scraper writes it, with an owner and sales that must not be copied."""
    return {"account": account, "owner": "A PERSON", "streetNumber": "1", "streetName": "ELM ST",
            "type": "DETACHED HOUSE (100)", "studyGroup": 1, "lotSize": 5000,
            "description": "LOT 1", "assessments": [{"year": 2026}],
            "sales": [{"grantee": "A PERSON"}], **values}


def copied(tmp_path, *properties):
    """Copy made-up properties and read the copy back."""
    source, destination = tmp_path / "properties.json", tmp_path / "records.csv"
    source.write_text(json.dumps(properties), encoding="utf-8")
    copy_records(source, destination)
    return destination, load_records(destination)


def test_the_copy_leaves_out_owners_sales_and_skipped_properties(tmp_path):
    path, records = copied(tmp_path, scraped(1, livingArea=1200), None)
    assert list(records.columns) == COLUMNS
    assert len(records) == 1
    assert "A PERSON" not in path.read_text(encoding="utf-8")


def test_the_copy_tidies_types_and_drops_impossible_years_and_empty_lot_sizes(tmp_path):
    _, records = copied(tmp_path, scraped(
        1, buildingType="CONDO &gt; 3 STORIES", yearBuilt=197, lotSize=0))
    record = records.iloc[0]
    assert record["building_type"] == "CONDO > 3 STORIES"
    assert pd.isna(record["year_built"])
    assert pd.isna(record["lot_size"])


@pytest.mark.parametrize("city, assessor, status", [
    (1500, 1500, SAME),
    (1500, 1500.4, SAME),
    (1500, 1900, DIFFERS),
    (0, 1900, ONLY_ASSESSOR),
    (float("nan"), 1900, ONLY_ASSESSOR),
    (1500, None, ONLY_CITY),
    (0, None, NEITHER),
])
def test_two_values_are_labeled_without_picking_one(city, assessor, status):
    assert compare_values(city, assessor, tolerance=0.5) == status


def lots_of(*accounts):
    """Lots in a row, each with the given list of parcel IDs."""
    return gpd.GeoDataFrame({
        "address": [f"{i} ELM ST" for i in range(len(accounts))],
        "parcel_ids": list(accounts),
        "recorded_area": [5000.0] * len(accounts),
    }, geometry=[box(i * 100, 0, i * 100 + 50, 100) for i in range(len(accounts))],
        crs="EPSG:2283")


def home(lot_id, building_id=0, **values):
    """One home as the map places it on a lot."""
    return {"lot_id": lot_id, "building_id": building_id, "is_home": True, "share": 1.0,
            "BSIZE": 1500.0, "STORIES": 2.0, "YEARBLT": 1950.0, **values}


def records_of(*rows):
    """Assessment records with blanks for anything not given."""
    return pd.DataFrame(rows, columns=COLUMNS)


def test_both_values_are_kept_when_the_sources_differ():
    found = compare(lots_of(["00000001", "075.01-04-08"]), pd.DataFrame([home(0)]), records_of(
        {"account": 1, "living_area": 1900, "stories": 2, "year_built": 1950, "lot_size": 5000,
         "total_basement": 800}))
    row = found.iloc[0]
    assert (row["city_floor_space"], row["assessor_floor_space"]) == (1500, 1900)
    assert row["floor_space"] == DIFFERS
    assert row["stories"] == row["year_built"] == row["lot_size"] == SAME
    assert row["total_basement"] == 800


def test_floor_space_of_a_building_drawn_across_lots_is_not_compared():
    found = compare(lots_of(["1"]), pd.DataFrame([home(0, share=0.5)]),
                    records_of({"account": 1, "living_area": 1900, "stories": 3}))
    row = found.iloc[0]
    assert row["floor_space"] == NOT_COMPARABLE
    assert row["assessor_floor_space"] == 1900
    assert row["stories"] == DIFFERS


def test_slivers_cut_off_a_building_do_not_stop_the_comparison():
    found = compare(lots_of(["1"]), pd.DataFrame([home(0, share=0.9999)]),
                    records_of({"account": 1, "living_area": 1900}))
    assert found.iloc[0]["floor_space"] == DIFFERS


def test_only_one_home_with_one_record_is_compared():
    """Lots with several homes, several accounts or no record can't be matched one to one."""
    lots = lots_of(["1"], ["2", "3"], ["4"], ["5"])
    placed = pd.DataFrame([
        home(0, 0), home(0, 1), home(1, 2), home(2, 3), home(3, 4),
        home(3, 5, is_home=False)])
    found = compare(lots, placed, records_of(
        *({"account": n, "living_area": 1000} for n in (1, 2, 3, 5))))
    assert found["account"].tolist() == [5]
