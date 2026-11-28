"""Matching permit cases to lots."""
import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely.geometry import box

from alx_zoning_illegal_homes.mapper.loader import FEET_CRS, addresses_of, parcel_ids_of
from alx_zoning_illegal_homes.permits.match import CaseMatch, match_cases, normalize_address

TO_LON_LAT = Transformer.from_crs(FEET_CRS, "EPSG:4326", always_xy=True)

# Two side-by-side lots near Old Town, in feet.
X, Y = 11_900_000, 6_990_000


def make_lots(first_address="105 N UNION ST", second_address="200 KING ST",
              first_others=(), second_others=()):
    """Two lots; the "others" are addresses of records stacked under each lead address."""
    return gpd.GeoDataFrame(
        {"address": [first_address, second_address],
         "addresses": [sorted({first_address, *first_others}),
                       sorted({second_address, *second_others})],
         "parcel_ids": [["075.01-04-08", "50618820"], ["075.01-04-09", "50618830"]]},
        geometry=[box(X, Y, X + 50, Y + 100), box(X + 50, Y, X + 100, Y + 100)],
        crs=FEET_CRS,
    )


lots = make_lots()
no_projects = gpd.GeoDataFrame({"PERMIT_PLAN_CASE": []}, geometry=[], crs=FEET_CRS)


def lots_with_address(address):
    return make_lots(address)


def projects_with(*cases):
    """Project outlines that each cover lot 0 and stop short of lot 1."""
    return gpd.GeoDataFrame({"PERMIT_PLAN_CASE": list(cases)},
                            geometry=[box(X - 10, Y - 10, X + 40, Y + 110)] * len(cases),
                            crs=FEET_CRS)


def case(addresses=(), parcel_ids=(), points=()):
    return {"addresses": list(addresses), "parcel_ids": list(parcel_ids), "points": list(points)}


def to_lon_lat(point):
    return TO_LON_LAT.transform(point.x, point.y)


def test_address_forms_agree():
    assert normalize_address("2121 JAMIESON AVE UNIT 809") == normalize_address("2121 Jamieson Av")
    assert normalize_address("3314 JEFFERSON DAVIS HY") == "3314 RICHMOND HWY"
    assert normalize_address("105 NORTH UNION STREET") == normalize_address("105 N UNION ST")


def test_address_odd_spellings():
    assert normalize_address("1601 MT VERNON AV") == "1601 MOUNT VERNON AVE"
    assert normalize_address("1000 ST STEPHENS RD") == "1000 SAINT STEPHENS RD"
    assert normalize_address("701 SLATERS LA") == "701 SLATERS LN"
    assert normalize_address("44Canal Center Plaza") == "44 CANAL CENTER PLZ"
    assert normalize_address("4600 DUKE ST # 621") == "4600 DUKE ST"
    assert normalize_address("King Street") is None
    assert normalize_address("") is None and normalize_address(None) is None


def test_address_trailing_words_and_city():
    assert normalize_address("100 KING ST REAR") == "100 KING ST REAR"
    assert normalize_address("100 KING ST, ALEXANDRIA, VA 22314") == "100 KING ST"
    assert normalize_address("100 King St Alexandria VA 22314-1234") == "100 KING ST"
    assert normalize_address("412 ALEXANDRIA AV") == "412 ALEXANDRIA AVE"
    assert normalize_address("628 N ST ASAPH ST") == "628 N SAINT ASAPH ST"


def test_parcel_match_beats_address():
    m = match_cases(lots, {"SUP2001-00001": case(parcel_ids=["075.01-04-08"], addresses=["9 ELSEWHERE ST"])}, no_projects)
    assert m[0] == [CaseMatch("SUP2001-00001", "parcel")]


def test_parcel_match_by_account_number():
    m = match_cases(lots, {"BZA2001-00003": case(parcel_ids=[" 50618830 "], addresses=["105 N UNION ST"])},
                    no_projects)
    assert m[1] == [CaseMatch("BZA2001-00003", "parcel")]
    assert m[0] == [CaseMatch("BZA2001-00003", "address")]


def test_parcel_zero_never_matches():
    m = match_cases(lots, {"SUP2001-00002": case(parcel_ids=["0"], addresses=[])}, no_projects)
    assert m.get(0, []) == [] and m.get(1, []) == []


def test_outline_match_lists_every_overlapping_case():
    m = match_cases(lots, {}, projects_with("DSP2002-00029", "DSUP2003-00018"))
    assert {c.case for c in m[0]} == {"DSP2002-00029", "DSUP2003-00018"}
    assert 1 not in m


def test_address_beats_outline_for_the_same_case():
    m = match_cases(lots, {"DSP2002-00029": case(addresses=["105 N UNION ST"])}, projects_with("DSP2002-00029"))
    assert m[0] == [CaseMatch("DSP2002-00029", "address")]


def test_address_match_with_old_street_name():
    m = match_cases(lots_with_address("3314 RICHMOND HWY"),
                    {"SUP2005-00035": case(addresses=["3314 JEFFERSON DAVIS HY"])}, no_projects)
    assert m[0] == [CaseMatch("SUP2005-00035", "address")]


def test_address_without_direction_matches_the_only_directional_form():
    m = match_cases(lots, {"BZA2002-00089": case(addresses=["105 UNION ST"])}, no_projects)
    assert m[0] == [CaseMatch("BZA2002-00089", "address")]


def test_address_without_direction_skips_when_both_directions_exist():
    both = make_lots("100 N WASHINGTON ST", "100 S WASHINGTON ST")
    m = match_cases(both, {"BZA2002-00090": case(addresses=["100 WASHINGTON ST"])}, no_projects)
    assert m == {}


def test_address_matches_a_stacked_record_not_only_the_lead():
    stacked = make_lots(first_others=["1 CAMERON MEWS UNIT 3"])
    m = match_cases(stacked, {"SUP2010-00001": case(addresses=["1 Cameron Mews"])}, no_projects)
    assert m[0] == [CaseMatch("SUP2010-00001", "address")]


def test_address_without_direction_skips_when_other_direction_is_only_a_stacked_record():
    hidden = make_lots("106 N UNION ST", "500 KING ST", second_others=["106 S UNION ST UNIT 2"])
    m = match_cases(hidden, {"SUP2001-00013": case(addresses=["106 UNION ST"])}, no_projects)
    assert m == {}


def test_point_inside_lot_matches_when_nothing_else_does():
    lon, lat = to_lon_lat(lots.geometry.iloc[1].centroid)
    m = match_cases(lots, {"SUP2003-00007": case(points=[[lon, lat]])}, no_projects)
    assert m[1] == [CaseMatch("SUP2003-00007", "point")] and 0 not in m


def test_lot_addresses_take_every_record():
    group = pd.DataFrame({"ADDRESS_GI": ["1 A ST UNIT 2", " 1 A ST", None, "", "1 A ST UNIT 2"]})
    assert addresses_of(group) == ["1 A ST", "1 A ST UNIT 2"]


def test_lot_parcel_ids_take_both_forms():
    group = pd.DataFrame({"PID_RE": ["075.01-04-08", " 075.01-04-08", None, ""],
                          "ACCOUNTNO": [50618820.0, "0", None, "50618821"]})
    assert parcel_ids_of(group) == ["075.01-04-08", "50618820", "50618821"]


def test_an_address_match_keeps_settling_lot_rules_when_an_outline_also_covers_the_lot():
    from shapely.geometry import box

    from alx_zoning_illegal_homes.mapper.permits import apply_permits
    from alx_zoning_illegal_homes.mapper.rule_results import FAILS, PERMIT_ON_FILE
    from tests.helpers import between_neighbors, check

    m = match_cases(lots, {"SUP1990-00001": case(addresses=["105 N UNION ST"])},
                    projects_with("SUP1990-00001"))
    lot = box(0, 0, 40, 100)
    findings = check(lot, box(8, 30, 32, 70), "R-5", neighbors=between_neighbors(lot))[1]
    lot_area = next(row for row in findings.results if row.rule == "lot_area")
    assert lot_area.status == FAILS
    apply_permits(findings, [{"case": "SUP1990-00001", "year": 1990, "tags": ["undersized_lot"]}],
                  m[0], year_built=1991)
    assert lot_area.status == PERMIT_ON_FILE
