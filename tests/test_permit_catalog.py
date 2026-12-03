import json

import pytest

from alx_zoning_illegal_homes.permits.catalog import (
    case_kind,
    case_year,
    load_catalog,
    merge_case,
    normalize_case,
    save_catalog,
)


@pytest.mark.parametrize("text", ["SUP2005-00035", "SUP 2005-0035", "SUP#2005-35", "sup2005-00035 "])
def test_one_case_many_spellings(text):
    assert normalize_case(text) == "SUP2005-00035"


def test_old_case_numbers_keep_their_letters():
    assert normalize_case("SUP1232D") == "SUP1232D"
    assert normalize_case("SUP98-00167") == "SUP1998-00167"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("SUP95-0120", "SUP1995-00120"),
        ("SUP0991", "SUP0991"),
        ("SUP1748A", "SUP1748A"),
        ("BZA57", "BZA57"),
        ("BZA1000", "BZA1000"),
        ("DSP98-0020", "DSP1998-00020"),
        ("SUP05-0012", "SUP2005-00012"),
        ("DSUP2003-18", "DSUP2003-00018"),
    ],
)
def test_other_forms_in_the_archive(text, expected):
    assert normalize_case(text) == expected


@pytest.mark.parametrize("text", ["SP94-0021", "CDD2014-0002", "2014-00123", "", None])
def test_unknown_kinds_give_none(text):
    assert normalize_case(text) is None


def test_kind_prefers_the_longest_prefix():
    assert case_kind("DSUP2003-00018") == "DSUP"
    assert case_kind("DSP2002-00029") == "DSP"
    assert case_kind("BZA2019-00012") == "BZA"


def test_years():
    assert case_year("SUP2005-00035") == 2005 and case_year("SUP98-00167") == 1998
    assert case_year("SUP10-00001") == 2010
    assert case_year("SUP1232D") is None


def test_merge_fills_in_but_never_blanks():
    old = {"case": "SUP2005-00035", "descriptions": ["convenience store"], "status": "Approved",
           "documents": [{"id": 1, "name": "a", "type": "Other", "pages": 3}],
           "sources": ["sup_layer"], "first_seen": "2026-11-01", "last_seen": "2026-11-01"}
    new = {"case": "SUP2005-00035", "descriptions": [], "status": None,
           "documents": [{"id": 2, "name": "b", "type": "Staff Report", "pages": None}],
           "sources": ["archive"]}
    merged = merge_case(old, new, today="2026-11-24")
    assert merged["descriptions"] == ["convenience store"]
    assert merged["status"] == "Approved"
    assert [d["id"] for d in merged["documents"]] == [1, 2]
    assert merged["sources"] == ["archive", "sup_layer"]
    assert merged["first_seen"] == "2026-11-01" and merged["last_seen"] == "2026-11-24"


def test_merge_into_nothing_starts_a_record():
    merged = merge_case(None, {"case": "SUP2005-00035", "status": "Approved"}, today="2026-11-24")
    assert merged["first_seen"] == merged["last_seen"] == "2026-11-24"
    assert merged["status"] == "Approved"


def test_merge_fills_document_gaps_and_points():
    old = {"case": "X", "documents": [{"id": 1, "name": "a", "type": "Other", "pages": None}],
           "points": [[-77.0, 38.8]]}
    new = {"case": "X", "documents": [{"id": 1, "name": "", "type": "Other", "pages": 4}],
           "points": [[-77.0, 38.8], [-77.1, 38.9]]}
    merged = merge_case(old, new, today="2026-11-24")
    assert merged["documents"] == [{"id": 1, "name": "a", "type": "Other", "pages": 4}]
    assert merged["points"] == [[-77.0, 38.8], [-77.1, 38.9]]


def test_save_and_load_round_trip_sorted(tmp_path):
    path = tmp_path / "catalog.jsonl"
    save_catalog({"SUP2010-00001": {"case": "SUP2010-00001"}, "BZA2001-00001": {"case": "BZA2001-00001"}}, path)
    assert [json.loads(l)["case"] for l in path.read_text().splitlines()] == ["BZA2001-00001", "SUP2010-00001"]
    assert set(load_catalog(path)) == {"BZA2001-00001", "SUP2010-00001"}


def test_saving_twice_changes_nothing(tmp_path):
    path = tmp_path / "catalog.jsonl"
    cases = {"SUP2010-00001": {"case": "SUP2010-00001", "addresses": ["1 KING ST"]}}
    save_catalog(cases, path); first = path.read_bytes()
    save_catalog(load_catalog(path), path)
    assert path.read_bytes() == first


def test_missing_catalog_loads_empty(tmp_path):
    assert load_catalog(tmp_path / "nope.jsonl") == {}


@pytest.mark.parametrize(
    "text",
    [
        "SUP 2005-35 (amended)",
        "SUP2005\u201335",
        "SUP2005\u201435",
        "SUP2005-000035",
        "SUP 2005 - 35, revised",
    ],
)
def test_extra_text_dashes_and_zeros_still_give_the_same_case(text):
    assert normalize_case(text) == "SUP2005-00035"


def test_old_letter_suffix_survives_trailing_text():
    assert normalize_case("SUP1748A (old)") == "SUP1748A"


@pytest.mark.parametrize("text", ["SUPERIOR", "DSPX", "BZAR2005-1"])
def test_kind_must_be_followed_by_a_digit(text):
    assert normalize_case(text) is None


def test_duplicate_lines_are_merged_on_load(tmp_path):
    path = tmp_path / "catalog.jsonl"
    lines = [
        {"case": "SUP2005-00035", "addresses": ["1 KING ST"], "status": "Approved",
         "first_seen": "2026-11-05", "last_seen": "2026-11-06"},
        {"case": "SUP2005-35", "addresses": ["2 KING ST"], "status": None,
         "first_seen": "2026-11-01", "last_seen": "2026-11-20"},
    ]
    path.write_text("".join(json.dumps(l) + "\n" for l in lines))
    cases = load_catalog(path)
    assert list(cases) == ["SUP2005-00035"]
    record = cases["SUP2005-00035"]
    assert record["case"] == "SUP2005-00035"
    assert record["addresses"] == ["1 KING ST", "2 KING ST"]
    assert record["status"] == "Approved"
    assert record["first_seen"] == "2026-11-01" and record["last_seen"] == "2026-11-20"


def test_two_and_four_digit_years_are_one_case_on_load(tmp_path):
    path = tmp_path / "catalog.jsonl"
    lines = [
        {"case": "SUP1997-00029", "addresses": ["2932 KING ST"], "year": 1997,
         "documents": [{"id": 205780, "name": "SUP97-0029_16 LF", "pages": 13, "type": "BMP"}]},
        {"case": "SUP97-00029", "addresses": ["2932 KING ST"], "year": 1997,
         "descriptions": ["SUP (DSUP) to improve existing surface parking facility"],
         "documents": [{"id": 13268, "name": "SUP97-0029", "pages": 340, "type": "Other"}]},
    ]
    path.write_text("".join(json.dumps(l) + "\n" for l in lines))
    cases = load_catalog(path)
    assert list(cases) == ["SUP1997-00029"]
    record = cases["SUP1997-00029"]
    assert [d["id"] for d in record["documents"]] == [13268, 205780]
    assert record["descriptions"] == ["SUP (DSUP) to improve existing surface parking facility"]


def test_archive_spellings_cover_both_year_forms():
    from alx_zoning_illegal_homes.permits.catalog import archive_spellings
    assert archive_spellings("SUP1997-00029") == ["SUP1997-00029", "SUP97-00029"]
    assert archive_spellings("BZA57") == ["BZA57"]
