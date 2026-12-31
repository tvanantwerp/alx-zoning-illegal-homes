"""Compare one lot and its homes against the zone's rules.

Every check returns plain-language reasons. Map data is never exact (lot
lines and building outlines come from different surveys, and outlines are
traced from roofs, eaves included), so each check leaves a margin and only
reports a problem when the home misses the rule by more than that margin.
"""
import math
from dataclasses import dataclass, field, replace

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString
from shapely.ops import nearest_points, substring, unary_union

from . import lot_lines
from .heights import FLAT, MIN_PART_AREA, BuildingHeight, RoofHeight, building_height
from .lot_lines import (LotLines, StreetCenterline, front_for_yard, largest_polygon,
                        lot_width, lot_width_line, parallel_shared_walls)
from .ridges import (ACROSS, has_both_sides, has_other_ridge, line_angles,
                     neighbors_slope_range, ridge_and_streets)
from .rule_results import (
    CORNER_NO_REAR, CROSSES_LOT_LINE, FAILS, MAPPING_ERROR, NO_FLOOR_AREA, NO_HEIGHT,
    NO_OUTLINES, NO_REAR_FOUND, NO_RULE, NO_SIDE_LINE, NO_STREET, NOT_CHECKED, NOT_REQUIRED,
    CLOSE, OLDER_LOT, PASSES, RULE_IDS,
    SHARED_LOT, SHARED_WALL, TOO_SHALLOW, TWO_UNIT_LOT, YARD_EAVES_NOTE,
    FLOOR_AREA_MEASURED, HEIGHT_MEASURED, HEIGHT_NEAR_STREET_ABOUT,
    RuleResult,
    eisenhower_older_home_note, eisenhower_special_permit_explanation,
    EXCEPTION_ORDER, ExceptionCondition, deciding_exception_path, exception_explanation,
    show_pair, show_value,
    TOO_CLOSE, WITHIN_ERROR, explain_close_calls, judge, format_feet as _feet, front_yard_explanation, frontage_about,
    height_explanation, height_map_explanation, height_near_street_explanation,
    height_near_street_waived_explanation, height_winner_explanation,
    named_street_setback_about, named_street_setback_explanation, named_street_setback_reason,
    close_explanation, no_front_yard_explanation, no_height_limit_explanation,
    block_average_front_yard_explanation,
    contextual_front_yard_explanation, contextual_front_yard_reason,
    corner_no_rear_yard_explanation, corner_rear_yard_explanation,
    corner_wall_not_found_explanation,
    corner_side_as_rear_explanation,
    historic_front_yard_explanation, no_block_face_explanation,
    no_rule_explanation, other_reading_explanation, outbuildings_explanation, pitched_roof_height_explanation,
    slope_stands_out_explanation, zone_height_source_explanation,
    older_lot_explanation, older_lot_limit_explanation,
    older_rules_explanation, open_space_about, side_count_explanation,
    substandard_lot_explanation, substandard_lot_note,
    ROW_LENGTH_ABOUT, long_row_explanation, long_row_reason, row_length_summary,
    row_no_townhouses_explanation, row_set_by_plan_explanation,
    split_twin_explanation, split_twin_reason, unplaced_divided_explanation,
    yard_height_explanation, yard_other_reading_explanation)
from .rules import (HOME_TYPE_NAMES, HOUSE_LIKE, MAX_TOWNHOUSE_ROW_LENGTH,
                    MAX_TOWNHOUSES_IN_ROW, OLDER_LOTS, HeightMapLimit, OlderHomeAllowance,
                    SUBSTANDARD_LOTS, ZoneRules, dormers_must_be_wide, outbuilding_allowance)

# Slack given to distance measurements, in feet. Covers measuring error and
# the 30 inches that eaves and roof overhangs may reach into a yard, since
# building outlines are traced from roof edges.
DISTANCE_MARGIN = 2.5
AREA_MARGIN = 0.03
WIDTH_MARGIN = 0.05
FLOOR_AREA_MARGIN = 0.10
HEIGHT_MARGIN = 5.0
# For a roof the laser scan shows, where nothing about its shape is guessed.
SCAN_HEIGHT_MARGIN = 3.0
COVERAGE_MARGIN = 0.03
# Open space must be at least this wide and long to count.
MIN_OPEN_WIDTH = 8.0
OVERLAY_GRID = 0.01
OPEN_SPACE_LEFT_OUT = ("once buildings, roads, driveways, parking and strips "
                       "narrower than 8 ft are left out")
# In every height district a building may be at most this many times as
# tall as its distance from the center of the street it faces.
STREET_HEIGHT_RATIO = 2.0
# Section 7-202(E) allows an at-grade or first-floor single-story front
# porch, up to 10 ft deep, that leaves 10 ft of front yard. The 3D layer
# has no porch category, so use a low roof section as a proxy.
MAX_FRONT_PORCH_HEIGHT = 16.0
MAX_FRONT_PORCH_DEPTH = 10.0
MIN_YARD_IN_FRONT_OF_PORCH = 10.0
# Slack given to the distance from a building to the center of the street,
# in feet: the roof overhangs and measuring error the distance slack covers,
# plus a few feet for a street map centerline that follows the middle of
# the pavement rather than the middle of the public street.
CENTERLINE_MARGIN = 5.0
# Half of a typical alley. Credited toward a rear yard when the lot line
# borders open land but the city's map traces no alley paving there.
ESTIMATED_ALLEY_CREDIT = 5.0
# Lot lines closer than this to both a home and its neighbor's home are
# treated as a shared wall, where no yard is expected.
SHARED_WALL_GAP = 3.0
# A lot line within 45 degrees of the front runs along it, not down a side.
ALONG_FRONT_DIRECTION = np.cos(np.radians(45))
# A free-standing home drawn closer than this to a lot line is treated as
# a mapping error, not a real zero-foot yard.
TOUCHING_GAP = 0.5
# A building with more than this share of its outline outside the lot is
# probably one outline drawn across several lots; its yards can't be judged.
MAX_SHARE_OUTSIDE_LOT = 0.12

YARD_ROLES = ("front", "left", "right", "rear")
# Rows the rule for older lots can excuse: lot size (or land per home),
# lot width and street frontage.
LOT_RULES = ("lot_area", "width", "frontage")
YARD_NAMES = {"front": "Front yard", "left": "Left side yard",
              "right": "Right side yard", "rear": "Rear yard",
              "nearest": "Closest lot line"}
_STATUS_RANK = {NO_RULE: 0, NOT_REQUIRED: 1, NOT_CHECKED: 2, PASSES: 3, CLOSE: 4, FAILS: 5}
# Zones where floor space and land per home may be judged across a whole
# development tract under a development special use permit (section
# 1-400(B)(3)(c)), rather than lot by lot.
TRACT_ZONES = frozenset({"CRMU-L", "CRMU-M", "CRMU-H", "CRMU-X"})


@dataclass
class Home:
    """A residential building on the lot being checked."""

    shape: object
    # Height to the top of the roof, from the city's 3D data.
    height: float | None = None
    floor_area: float | None = None
    # Roof sections from the city's 3D data, as (shape, height) pairs.
    sections: list = field(default_factory=list)
    year_built: int | None = None
    # Number of stories from the city's building records, or None.
    stories: float | None = None
    # Whether city building records mark shops on the ground floor, or None
    # when they don't say.
    ground_floor_retail: bool | None = None
    height_areas: list = field(default_factory=list)  # (intersection or whole outline, map rule)
    gross_floor_area: float | None = None
    # Recorded count for this building, or None if the data does not give one.
    dwelling_units: int | None = None
    # Roof faces from the laser scan (`scan.faces.Face`), or empty where its
    # reading isn't clear or the home was built since.
    roof: list = field(default_factory=list)


@dataclass
class Outbuilding:
    """A building on the lot that isn't a home: a garage, a shed or the like.

    index:      where its outline sits in LotFacts.all_buildings.
    floor_area: its floor space, from city records or estimated from its outline.
    label:      what to call it, e.g. "garage or shed".
    height:     mapped height to the roof peak, when available.
    height_from_scan: whether that height comes from the laser scan, because
                the city has none.
    """

    index: int
    floor_area: float
    label: str = "outbuilding"
    height: float | None = None
    height_from_scan: bool = False


@dataclass(frozen=True)
class BlockFaceLot:
    """A developed lot in the same zone on a lot's contextual block face.

    The rule for undersized lots (section 12-402(B)) compares a lot's size,
    width and street frontage with these. Width and frontage are None when
    the map couldn't measure them.
    """

    area: float
    width: float | None = None
    frontage: float | None = None


@dataclass
class TownhouseRow:
    """The row of attached homes a lot's homes stand in, found by shared walls.

    homes:        how many homes the row holds, this lot's included.
    length:       the row's overall length in feet.
    outlines:     outlines of the row's buildings on other lots, for drawing.
                  Filled in only for rows too long to pass.
    all_outlined: False when `outlines` leaves out the buildings furthest
                  from this lot, to keep the drawing small.
    """

    homes: int
    length: float
    outlines: list = field(default_factory=list)
    all_outlined: bool = True

    @property
    def exceeds_permit_length(self):
        """Whether the row is longer than even a special permit allows, past the eaves at each end."""
        return self.length > MAX_TOWNHOUSE_ROW_LENGTH + 2 * DISTANCE_MARGIN

    @property
    def severity(self):
        return (self.homes > MAX_TOWNHOUSES_IN_ROW and self.exceeds_permit_length,
                self.homes, self.length)


@dataclass(frozen=True)
class TownhouseDevelopment:
    """Net site area and dwelling count documented in a development approval."""

    name: str
    area: float
    homes: int


@dataclass
class LotFacts:
    """Everything known about a lot before checking it."""

    shape: object
    area: float
    rules: ZoneRules
    home_type: str
    homes: list[Home]
    lines: LotLines
    units: int = 1
    # Outlines of every building on the lot, sheds included.
    all_buildings: list = field(default_factory=list)
    # Roof sections from the city's 3D data, one list per entry in
    # all_buildings, each a list of (shape, height) pairs. Used only for
    # drawing; empty or missing when there is no 3D data.
    building_sections: list = field(default_factory=list)
    # Buildings on the lot other than homes, for the floor space rule.
    outbuildings: list[Outbuilding] = field(default_factory=list)
    # Homes on other lots that touch this lot's homes.
    attached_neighbors: object = None
    # Shared fraction of the shorter facing wall on a mapped twin pair.
    twin_wall_share: float | None = None
    # Outlines of abutting residential lots, for the KR rear stepback.
    residential_abutters: object = None
    in_historic_district: bool = False
    # Year the oldest home on the lot was built, from city records.
    year_built: int | None = None
    # Whether the lot lies within 1,000 ft of Eisenhower Avenue's centerline.
    near_eisenhower_avenue: bool = False
    in_mount_vernon_overlay: bool = False
    parking_spaces: list | None = None  # Individual stall outlines, when surveyed.
    # Roads, alleys, driveways and parking lots on the lot, from the city's
    # map, or None. None of this counts as open space.
    paved: object = None
    # Nearby alley paving polygons, used to estimate alley widths at rear lot lines.
    alleys: object = None
    # The parking part of `paved`, for zones that count some parking as
    # open space (RD).
    parking: object = None
    # The height district map's rule for the area the lot is in, or None.
    height_map: HeightMapLimit | None = None
    # The neighbors along each street the lot faces, keyed by street name,
    # each a list of `FrontSetback`s: the contextual block face (lots beside
    # and across the street), and every other building on the same side of
    # the block. Filled in only for zones whose front yard rule uses them.
    contextual_block_face: dict = field(default_factory=dict)
    block_side: dict = field(default_factory=dict)
    # The developed lots in the same zone on the contextual block face, as
    # `BlockFaceLot`s, along every street the lot faces. Filled in only in
    # the zones whose rule for undersized lots compares with them.
    block_face_lots: list = field(default_factory=list)
    # The row of attached homes this lot's homes stand in, or None when they
    # share a wall with no home on another lot.
    row: TownhouseRow | None = None
    # The extra setbacks along named streets (section 7-1006) that cover this
    # lot's location, as NamedStreetSetbacks keyed by street name.
    street_setbacks: dict = field(default_factory=dict)
    townhouse_development: TownhouseDevelopment | None = None
    # How steep nearby homes' roofs are on other lots, in degrees, with 0 for
    # flat ones. Filled in only in zones that compare a roof's slope with them.
    neighbor_slopes: list[float] = field(default_factory=list)
    # The measured roof faces of homes on other lots that touch this lot's
    # homes. Filled in only in the same zones.
    attached_roofs: list = field(default_factory=list)


@dataclass
class Reason:
    """One way a home breaks today's rules."""

    kind: str
    text: str


@dataclass
class Findings:
    """The outcome of checking a lot."""

    reasons: list[Reason] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    measurements: dict = field(default_factory=dict)
    results: list[RuleResult] = field(default_factory=list)
    close_calls: list[Reason] = field(default_factory=list)


def _square_feet(value: float) -> str:
    return f"{value:,.0f} sq ft"


def _for_whole_house(kind: str) -> str:
    """Words that make clear a lot rule covers a whole two-unit house, or nothing."""
    return " for a two-unit house" if kind == "two_unit" else ""


def check_lot(facts: LotFacts) -> Findings:
    """Run every check on a lot and collect the reasons it fails."""
    findings = Findings()
    position = _position(facts)
    findings.measurements["position"] = position
    auxiliary_units = _auxiliary_unit_count(facts)
    development_minimum = None
    if auxiliary_units is not None:
        facts = _check_auxiliary_dwellings(facts, findings, auxiliary_units)
        older_lot = False
    else:
        allowance = _check_home_type(facts, findings)
        _check_row_length(facts, findings)
        if allowance is not None and allowance.older_rules:
            note = older_rules_explanation(facts.rules.label, allowance.before)
            rows = [("lot_area", "Lot size"), ("frontage", "Street frontage"),
                    ("width", "Lot width"), ("yard:front", "Front yard"),
                    ("yard:left", "Left side yard"), ("yard:right", "Right side yard"),
                    ("yard:rear", "Rear yard"), ("floor_area", "Floor space"),
                    ("height", "Height"), ("open_space", "Open space")]
            if facts.rules.named_street_setbacks:
                rows += [("yard:street", f"Setback from {label}")
                         for label in list(_named_streets_faced(facts))[:1]]
            for rule, name in rows:
                findings.results.append(RuleResult(rule, name, NOT_CHECKED, explanation=note))
            findings.results.sort(key=lambda row: RULE_IDS.index(row.rule))
            return findings
        development_minimum = (facts.rules.townhouse_development_area_per_home
                               if facts.home_type == "townhouse" else None)
        if development_minimum is None:
            _check_lot_area(facts, findings, position)
        width = _check_width_and_frontage(facts, findings, position)
        # The older-lot rule rests on the lot being short. A lot only too close to
        # call may or may not be, so floor space and height are judged both ways.
        only_close = (any(row.rule in LOT_RULES and row.status == CLOSE
                          for row in findings.results)
                      and not any(row.rule in LOT_RULES and row.status == FAILS
                                  for row in findings.results))
        older_lot = _excuse_older_lot(facts, findings)
        _check_yards(facts, findings, width, position)
        _check_accessory_yards(facts, findings, width, position)
    _check_named_street_setbacks(facts, findings)
    _check_twin_wall(facts, findings)
    _check_accessory_sizes(facts, findings)
    marginal = older_lot and only_close
    if marginal:
        older_lot = False
    for check_bulk in (_check_floor_area, _check_height):
        listed = len(findings.reasons), len(findings.close_calls)
        check_bulk(facts, findings, older_lot)
        if marginal:
            alternative = Findings()
            check_bulk(facts, alternative, True)
            _judge_under_either_limit(facts, findings, listed, findings.results[-1],
                                      alternative.results[-1])
    _check_height_near_street(facts, findings)
    if facts.rules.residential_rear_stepback:
        _check_height_at_rear(facts, findings)
    if auxiliary_units is None:
        _check_open_space(facts, findings)
    if development_minimum is not None:
        _check_townhouse_development(facts.townhouse_development, findings, development_minimum)
    # Before the site plan note, which would otherwise leave a close row no room for its own.
    explain_close_calls(findings.results)
    if facts.home_type in {"multi", "townhouse"}:
        _note_site_plan_relief(findings.results)
    findings.results.sort(key=lambda row: RULE_IDS.index(row.rule))
    return findings


def _verdict_under_either_limit(first: str, second: str) -> str:
    """The answer for a row judged under two limits when the map can't tell which applies.

    `first` is the answer under one limit and `second` under the other.
    When they agree, or either isn't a pass, a close call or a fail,
    `first` stands. A clear break under one limit and a close call under
    the other is too close to call, not a clear break. Any other mix (a
    pass against a fail or a close call) can't be judged: not checked.
    """
    judged = (PASSES, CLOSE, FAILS)
    if first == second or first not in judged or second not in judged:
        return first
    if {first, second} == {FAILS, CLOSE}:
        return CLOSE
    return NOT_CHECKED


def _judge_under_either_limit(facts, findings, listed: tuple[int, int],
                              row: RuleResult, other: RuleResult) -> None:
    """Settle a floor space or height row on a lot that may or may not count as an older lot.

    `row` was judged under the zone's own limit and `other` under the
    older-lot limit. `listed` is how many reasons and close calls
    `findings` held before `row` was judged, so only the ones `row` added
    are replaced; outbuilding results of the same kind stay.

    A clear break under one limit and a close call under the other is too
    close to call, and the row and its close call say which limit it
    clearly breaks. The new verdict is put ahead of what the row already
    said, less the row's own close call sentence, which the verdict replaces.
    """
    verdict = _verdict_under_either_limit(row.status, other.status)
    split = {row.status, other.status} == {FAILS, CLOSE}
    if verdict == row.status and not split:
        return
    del findings.reasons[listed[0]:]
    del findings.close_calls[listed[1]:]
    said = row.explanation or ""
    if row.status == CLOSE:
        said = said.replace(close_explanation(row), "").strip()
    row.status = verdict
    if verdict == NOT_CHECKED:
        row.explanation = " ".join(filter(None, [
            "The lot falls below a minimum by less than the map's measuring error. The "
            "outcome depends on whether the older-lot limit applies.", said]))
        return
    show = _feet if row.unit == "ft" else _square_feet
    breaks, close = "breaks the rule", "is too close to call"
    zone_breaks = other.status == CLOSE
    row.explanation = " ".join(filter(None, [
        "The lot falls below a minimum by less than the map's measuring error, so the "
        f"older-lot limit may apply. Under the zone's own limit this "
        f"{breaks if zone_breaks else close}; under the older-lot limit it "
        f"{close if zone_breaks else breaks}.", said]))
    # A home can also be close because the rules can be read as measuring it higher.
    past = "over" if zone_breaks else (
        "a little over" if judge(row.measured, row.required, 0.0, row.limit) != PASSES
        else "possibly over")
    _add_close_call(findings, row.rule, (
        f"{row.name} is about {show(row.measured)}, "
        f"{past} the {facts.rules.label}'s limit of "
        f"{show(row.required)}. But this lot may fall short of the zone's minimums for new "
        f"lots, and then the older-lot limit of {show(other.required)} would apply, which "
        f"it is {'only a little' if zone_breaks else 'clearly'} over."))


def _auxiliary_unit_count(facts: LotFacts) -> int | None:
    """Find small apartment buildings with ground-floor shops and a recorded count."""
    rules = facts.rules.auxiliary_dwellings
    if rules is None or facts.home_type != "multi" or len(facts.homes) != 1:
        return None
    home = facts.homes[0]
    if not home.ground_floor_retail or home.dwelling_units is None:
        return None
    limit = rules.max_units
    if facts.in_mount_vernon_overlay and rules.mount_vernon_max_units is not None:
        limit = rules.mount_vernon_max_units
    return home.dwelling_units if 0 < home.dwelling_units <= limit else None


def _check_auxiliary_dwellings(facts: LotFacts, findings: Findings, units: int) -> LotFacts:
    """Show the auxiliary use and select the zone's nonresidential floor space limit."""
    rules = facts.rules
    homes = "home" if units == 1 else "homes"
    note = (f"City records show ground-floor shops and {units} {homes} in this building. "
            "The map treats the homes as auxiliary dwellings and applies the "
            "nonresidential area and bulk rules.")
    findings.notes.append(note)
    findings.results.append(RuleResult(
        "home_type", "Home type", PASSES,
        summary=f"auxiliary dwellings allowed in the {rules.label}", explanation=note))
    exemptions = [("lot_area", "Lot size"), ("frontage", "Street frontage"),
                  ("width", "Lot width"), ("open_space", "Open space")]
    explanation = f"The {rules.label} has no requirement for this under its nonresidential rules."
    findings.results.extend(RuleResult(rule, name, NOT_REQUIRED, explanation=explanation)
                            for rule, name in exemptions)
    findings.results.extend(_yard_row(facts, role, NOT_REQUIRED, explanation=explanation)
                            for role in YARD_ROLES)
    return replace(facts, rules=replace(
        rules, max_floor_area_ratio=rules.auxiliary_dwellings.far_for(facts.area),
        historic_floor_area_ratio={},
        floor_area_note=f"The {rules.label} applies its nonresidential floor space limit here."))


def _note_site_plan_relief(results):
    """Note that a site plan may relax a minimum the lot fails or is too close to call on.

    Section 11-416(A)(1) lets a site plan relax minimum frontage, yards, open
    space and other minimums, but (A)(2) rules out maximums. Lot size is left
    out because (A)(2) also rules out density rules that mix the two.
    """
    for row in results:
        if row.status not in (FAILS, CLOSE) or row.limit == "max":
            continue
        if (row.rule in {"frontage", "width", "open_space"}
                or (row.rule.startswith("yard:") and row.rule != "yard:street")):
            note = ("An approved site plan may relax this minimum under section 11-416. "
                    "The map has no record of any change to the requirement.")
            row.explanation = " ".join(filter(None, [row.explanation, note]))


def _side_of(facts: LotFacts, point, home) -> int:
    """Say whether a point is left (-1) or right (+1) of a home.

    "Left" and "right" run along the front lot line.
    """
    along = facts.lines.front_direction
    center = np.array(home.shape.centroid.coords[0])
    return 1 if (np.asarray(point) - center) @ along >= 0 else -1


def _wall_runs(line, outline):
    """Project each connected footprint portion beside the lot line onto it."""
    band = line.buffer(SHARED_WALL_GAP, cap_style="flat")
    runs = []
    for part in shapely.get_parts(outline.intersection(band)):
        points = shapely.points(shapely.get_coordinates(part)[:, :2])
        distances = shapely.line_locate_point(line, points)
        if len(distances):
            runs.append((distances.min(), distances.max()))
    return runs


def _shared_line(line, shape, neighbor, min_run=4):
    """Return the runs of lot line alongside both outlines for at least four feet."""
    if neighbor is None or line.distance(shape) >= SHARED_WALL_GAP or line.distance(
            neighbor) >= SHARED_WALL_GAP:
        return shapely.LineString()
    other_runs = _wall_runs(line, neighbor)
    shared = []
    for start, end in _wall_runs(line, shape):
        for other_start, other_end in other_runs:
            lo, hi = max(start, other_start), min(end, other_end)
            if hi - lo >= min_run:
                shared.append(substring(line, lo, hi))
    return unary_union(shared)


def _townhouse_side_walls(facts, home) -> dict:
    """Identify townhouse side attachments directly from the building outlines."""
    sides = {}
    if facts.home_type != "townhouse" or facts.attached_neighbors is None:
        return sides
    along = facts.lines.front_direction
    for neighbor in shapely.get_parts(facts.attached_neighbors):
        for wall in parallel_shared_walls(home.shape, neighbor):
            start, end = np.asarray(wall.coords)[[0, -1]]
            # A wall running across the lot attaches at the back or front,
            # where it does not exempt a side yard.
            if abs((end - start) @ along) < wall.length / math.sqrt(2):
                side = _side_of(facts, wall.centroid.coords[0], home)
                sides.setdefault(side, []).append(wall)
    return sides


def _attached_sides(facts: LotFacts) -> set[int]:
    """Which left and right sides of the lot's homes share a wall."""
    along = facts.lines.front_direction
    if facts.attached_neighbors is None or along is None:
        return set()
    sides = set()
    for home in facts.homes:
        sides.update(_townhouse_side_walls(facts, home))
        for piece in facts.lines.pieces:
            if piece.kind == "street" or abs(piece.direction @ along) > ALONG_FRONT_DIRECTION:
                continue
            wall = _shared_line(piece.line, home.shape, facts.attached_neighbors)
            if not wall.is_empty:
                sides.add(_side_of(facts, wall.centroid.coords[0], home))
    return sides


def _position(facts: LotFacts) -> str:
    """Classify the lot as corner, end-of-row, interior, or unknown.

    A townhouse lot with no attached homes on other lots holds its whole row,
    so it is judged as an interior lot and both side yards are checked. It is
    "unknown" only when attached homes exist but no shared wall was placed.
    """
    if facts.lines.is_corner:
        return "corner"
    if facts.home_type == "townhouse" and facts.attached_neighbors is not None:
        return ("unknown", "end", "interior")[len(_attached_sides(facts))]
    return "interior"


def _older_home_allowance(facts) -> OlderHomeAllowance | None:
    """The zone's exception for older homes of this type, if this lot's homes are old enough."""
    allowance = facts.rules.allowed_if_built_before.get(facts.home_type)
    if (allowance is None or facts.year_built is None
            or facts.year_built >= allowance.before_year):
        return None
    return allowance


def _check_home_type(facts, findings) -> OlderHomeAllowance | None:
    """Check the kind of home against the zone.

    Returns the zone's exception for older homes when that is what lets this
    home pass, so the other rows can say the older limits apply.
    """
    rules, kind = facts.rules, facts.home_type
    name = HOME_TYPE_NAMES[kind]
    status, summary = PASSES, f"{name} allowed in the {rules.label}"
    allowance = None if kind in rules.allowed else _older_home_allowance(facts)
    explanation, permit_tags = None, ()
    if allowance is not None:
        summary = f"older {name} allowed in the {rules.label}"
        explanation = " ".join(filter(None, [
            f"This kind of home ({name}) isn't normally allowed in the {rules.label}.",
            allowance.rule,
            f"The oldest home on this lot was built in {facts.year_built}, so it counts.",
            allowance.unconfirmed,
        ]))
    elif kind not in rules.allowed:
        status, summary = FAILS, f"{name} not allowed in the {rules.label}"
        older = rules.allowed_if_built_before.get(kind)
        explanation = " ".join(filter(None, [
            older.rule if older else None, older.unconfirmed if older else None,
            rules.home_type_restriction_note])) or None
        findings.reasons.append(Reason(
            "home_type",
            f"This kind of home ({name}) is not allowed in the "
            f"{rules.label}.",
        ))
    elif (kind == "multi" and rules.max_multi_units
          and facts.units > rules.max_multi_units):
        status = FAILS
        summary = (f"{facts.units} homes in one building; the {rules.label} "
                   f"allows {rules.max_multi_units}")
        findings.reasons.append(Reason(
            "home_type",
            f"Has {facts.units} homes in one building; the {rules.label} allows at most {rules.max_multi_units}.",
        ))
    elif facts.near_eisenhower_avenue and kind in rules.special_permit_near_eisenhower:
        status = FAILS
        summary = f"{name} near Eisenhower Avenue needs a special permit in the {rules.label}"
        explanation = eisenhower_special_permit_explanation(rules.label)
        permit_tags = ("homes_near_eisenhower",)
        findings.reasons.append(Reason(
            "home_type",
            f"This kind of home ({name}) is on a lot within 1,000 ft of the centerline of "
            f"Eisenhower Avenue, where the {rules.label} allows it only with a special "
            "permit. It would need a special permit from City Council.",
        ))
        older = rules.eisenhower_older_homes
        if (older is not None and facts.year_built is not None
                and facts.year_built < older.before_year):
            note = eisenhower_older_home_note(older, facts.year_built)
            explanation = f"{explanation} {note}"
            findings.notes.append(note)
    if rules.home_type_note:
        explanation = " ".join(filter(None, [explanation, rules.home_type_note]))
    row = RuleResult("home_type", "Home type", status, summary=summary, explanation=explanation)
    if permit_tags:
        _permit_could_allow(row, permit_tags)
    findings.results.append(row)
    return allowance


def _permit_could_allow(row: RuleResult, tags: tuple[str, ...], within: bool = True) -> None:
    """Note that a city permit with one of `tags` could settle this failing or close row.

    `within` is False when the building goes past the most such a permit can
    allow, so a permit on file can't settle the row (see `mapper.permits`).
    """
    row.permit_tags = tags
    row.permit_can_allow = within


def _check_twin_wall(facts, findings):
    """Check the facing wall share of a semi-detached two-unit dwelling (section 2-140)."""
    if facts.home_type not in {"semi", "two_unit"}:
        return
    measured = facts.twin_wall_share
    # A whole duplex can have one outline and no shared exterior wall.
    if measured is None and facts.home_type == "two_unit" and len(facts.homes) == 1:
        return
    row = RuleResult(
        "twin_wall", "Shared twin wall", NOT_CHECKED, measured=measured, required=0.5,
        unit="share", about="At least half of one twin home's facing wall must be "
        "opposite the other's. The map estimates this from roof outlines.")
    findings.results.append(row)
    if measured is None:
        row.explanation = "The map could not identify both halves of this twin."
    elif measured < row.required:
        row.status = FAILS
        findings.reasons.append(Reason(
            "home_type", f"About {measured:.0%} of one twin wall faces the other home. "
            "The zoning definition requires at least 50%."))
    else:
        row.status = PASSES


def _check_row_length(facts, findings):
    """Check how many townhouses share one building with this lot's.

    The townhouse rule allows at most eight townhouses in one building; City
    Council can allow more with a special permit in some zones, up to a
    building 212 ft long. A row a few feet over that length passes, since
    outlines are traced from roofs and include the eaves at both ends. Only
    townhouses get this row.
    """
    if facts.home_type != "townhouse":
        return
    rules = facts.rules
    row = facts.row or TownhouseRow(homes=1, length=0.0)
    result = RuleResult("row_length", "Townhouses in one row", PASSES,
                        measured=float(row.homes), required=float(MAX_TOWNHOUSES_IN_ROW),
                        limit="max", about=ROW_LENGTH_ABOUT,
                        summary=row_length_summary(row.homes))
    findings.results.append(result)
    if "townhouse" not in rules.allowed:
        result.status = NO_RULE
        result.explanation = row_no_townhouses_explanation(rules.label)
        return
    if rules.long_townhouse_rows == "plan":
        result.status = NOT_CHECKED
        result.explanation = row_set_by_plan_explanation(rules.label)
        return
    if row.homes <= MAX_TOWNHOUSES_IN_ROW:
        return
    permit = rules.long_townhouse_rows == "permit"
    too_long = row.exceeds_permit_length
    result.status = FAILS
    result.explanation = long_row_explanation(rules.label, row.homes, row.length,
                                              permit, too_long)
    if permit:
        _permit_could_allow(result, ("townhouse_row",), within=not too_long)
    result.buildings = _home_indexes(facts)
    if row.outlines:
        result.shapes["row"] = shapely.MultiPolygon(
            [part for outline in row.outlines
             for part in getattr(outline, "geoms", [outline])])
    if not row.all_outlined:
        result.detail = f"the {len(row.outlines)} buildings nearest this lot outlined"
    findings.reasons.append(Reason(
        "row_length", long_row_reason(rules.label, row.homes, row.length, permit, too_long)))


def _check_lot_area(facts, findings, position):
    rules, kind = facts.rules, facts.home_type
    required = rules.lot_area_for(kind, position)
    per_home = kind in rules.lot_area_per_home_for and facts.units > 1
    row = RuleResult("lot_area", "Land per home" if per_home else "Lot size",
                     NO_RULE, unit="sq ft",
                     about=TWO_UNIT_LOT if kind == "two_unit" else None)
    findings.results.append(row)
    if not required:
        row.explanation = no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "minimum lot size")
        return
    area = facts.area / facts.units if per_home else facts.area
    row.measured, row.required = area, required
    row.status = judge(area, required, AREA_MARGIN, "min", True)
    what = "Land per home" if per_home else "Lot"
    corner = " on a corner" if (position == "corner"
                                and required != rules.lot_area.get(kind)) else ""
    if row.status in (FAILS, CLOSE) and rules.name in TRACT_ZONES:
        _permit_could_allow(row, ("tract",))
    if row.status == FAILS:
        findings.reasons.append(Reason(
            "lot_size",
            f"{what} is too small: {_square_feet(area)}, but the "
            f"{rules.label} requires {_square_feet(required)}{corner}"
            f"{_for_whole_house(kind)}.",
        ))
    elif row.status == CLOSE:
        _add_close_call(findings, "lot_size",
                        f"{what} is about {_square_feet(area)}; the {rules.label} requires "
                        f"{_square_feet(required)}{corner}{_for_whole_house(kind)}.")


def _add_close_call(findings, kind: str, sentence: str) -> None:
    """List a result that is too close to call.

    It is taken to be within the map's measuring error unless the sentence
    already says why it is too close.
    """
    said_why = sentence.endswith(TOO_CLOSE)
    findings.close_calls.append(Reason(kind, sentence if said_why else f"{sentence} {WITHIN_ERROR}"))


def _check_townhouse_development(development, findings, required):
    """Section 5-404(A)(1) applies to development land, including common land."""
    row = RuleResult(
        "development_area", "Development land per home", NOT_CHECKED, required=required,
        unit="sq ft", about="The CRMU-X zone measures land per home across "
        "the whole townhouse development, including its common land.")
    findings.results.append(row)
    if development is None:
        row.explanation = ("The map lacks a verified townhouse development boundary "
                           "and home count for this lot.")
        return
    row.measured = development.area / development.homes
    row.explanation = (f"The city's approval for {development.name} records "
                       f"{_square_feet(development.area)} of land for "
                       f"{development.homes} homes across the development.")
    row.status = judge(row.measured, required, AREA_MARGIN, "min", True)
    if row.status == FAILS:
        findings.reasons.append(Reason(
            "lot_size", f"{development.name} has {_square_feet(row.measured)} of "
            f"land per home. The CRMU-X zone requires {_square_feet(required)} "
            "per home across the townhouse development."))
    elif row.status == CLOSE:
        _add_close_call(findings, "lot_size",
                        f"{development.name} has about {_square_feet(row.measured)} of "
                        f"land per home. The CRMU-X zone requires {_square_feet(required)} "
                        "per home across the townhouse development.")
        row.explanation += f" {close_explanation(row)}"


def _corner_width_line(lines: LotLines) -> LineString:
    """The width of a corner lot at the front, from the side lot line to the secondary front.

    Section 2-170.2 measures this across the lot, so the width includes any
    rounded or cut bend where the two streets meet. The line runs along the
    primary front's direction, from the end of the primary front at the side
    lot line out to the furthest reach of the secondary front.
    """
    # Take the direction from the front without its bend, which would tilt it.
    straight = shapely.get_coordinates(front_for_yard(lines, lines.primary_street))
    along = np.linalg.svd(straight - straight.mean(axis=0), full_matrices=False)[2][0]
    primary = shapely.get_coordinates(lines.front_line)
    secondary = min((front for name, front in lines.fronts.items()
                     if name != lines.primary_street), key=lines.front_line.distance)
    primary_offsets = primary @ along
    secondary_offsets = shapely.get_coordinates(secondary) @ along
    if secondary_offsets.mean() < primary_offsets.mean():
        start, far = primary[primary_offsets.argmax()], secondary_offsets.min()
    else:
        start, far = primary[primary_offsets.argmin()], secondary_offsets.max()
    return LineString([start, start + along * (far - start @ along)])


def _check_width_and_frontage(facts, findings, position):
    """Check lot width and street frontage. Returns the measured width."""
    rules, kind, lines = facts.rules, facts.home_type, facts.lines
    measured_at = rules.width_depth_for(kind)
    frontage_row = RuleResult("frontage", "Street frontage", NOT_CHECKED,
                              unit="ft", measured=lines.frontage)
    width_row = RuleResult(
        "width", "Lot width", NOT_CHECKED, unit="ft",
        detail=(f"measured {_feet(measured_at)} back" if measured_at > 0
                else "measured at the street"))
    findings.results += [frontage_row, width_row]
    need_width = rules.lot_width_for(kind, position)
    where = {"corner": " for a corner lot", "end": " for an end-of-row lot"}.get(
        position, "")

    if kind == "townhouse" and rules.townhouse_frontage_matches_width:
        need_frontage = need_width
    else:
        need_frontage = rules.frontage.get(kind)
    if kind in rules.curved_frontage and lines.front_is_curved_with_radial_sides:
        need_frontage = rules.curved_frontage[kind]

    if not need_frontage:
        frontage_row.status = NO_RULE
        frontage_row.explanation = no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "minimum street frontage")
    if lines.frontage is None:
        width_row.explanation = NO_STREET
        if need_frontage:
            frontage_row.explanation = NO_STREET
            # Section 7-1007: land with no frontage on a public street meets
            # the frontage rule if a special use permit is granted.
            _permit_could_allow(frontage_row, ("no_frontage",))
        findings.notes.append(
            "Could not find a street next to this lot, so its width "
            "and street frontage were not checked."
        )
        return None
    width = lot_width(facts.shape, lines, measured_at)
    findings.measurements["frontage"] = lines.frontage
    findings.measurements["width"] = width
    frontage_row.shapes["line"] = lines.front_line
    width_line = (lot_width_line(facts.shape, lines, measured_at) if measured_at > 0
                  else lines.front_line)
    if position == "corner" and rules.side_yards_by_lot_width and measured_at == 0:
        width_line = _corner_width_line(lines)
        width = width_line.length
        findings.measurements["width"] = width
    if width_line is not None:
        width_row.shapes["line"] = width_line
    # Several homes on one shared lot have no lot lines of their own.
    if kind == "townhouse" and facts.units > 1:
        width_row.explanation = SHARED_LOT
        if need_frontage:
            frontage_row.explanation = SHARED_LOT
        return width

    street = lines.primary_street
    frontage_row.about = frontage_about(street, rules.label, need_frontage, measured_at)
    if need_width:
        width_row.required = need_width
        if width is None:
            width_row.explanation = TOO_SHALLOW
        else:
            width_row.status, width_row.measured = PASSES, width
    else:
        width_row.status = NO_RULE
        width_row.explanation = no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "minimum lot width")
    if need_frontage:
        frontage_row.status, frontage_row.required = PASSES, need_frontage

    if need_width and width is not None:
        width_row.status = judge(width, need_width, WIDTH_MARGIN, "min", True)
        if width_row.status == FAILS:
            findings.reasons.append(Reason(
                "lot_width",
                f"Lot is too narrow: about {_feet(width)} wide, but the "
                f"{rules.label} requires {_feet(need_width)}{where}.",
            ))
        elif width_row.status == CLOSE:
            _add_close_call(findings, "lot_width",
                            f"Lot is about {_feet(width)} wide; the {rules.label} "
                            f"requires {_feet(need_width)}{where}.")

    if need_frontage:
        frontage_row.status = judge(lines.frontage, need_frontage, WIDTH_MARGIN, "min", True)
        needs = where if kind == "townhouse" else _for_whole_house(kind)
        if frontage_row.status == FAILS:
            findings.reasons.append(Reason(
                "lot_width",
                f"Too little street frontage: about {_feet(lines.frontage)}, "
                f"but the {rules.label} requires {_feet(need_frontage)}{needs}.",
            ))
        elif frontage_row.status == CLOSE:
            _add_close_call(findings, "lot_width",
                            f"Street frontage is about {_feet(lines.frontage)}; the "
                            f"{rules.label} requires {_feet(need_frontage)}{needs}.")
    return width


def _excuse_older_lot(facts, findings) -> bool:
    """Excuse a house, twin or townhouse on an older lot that falls short of the lot rules.

    In the zones the rule for older lots covers (see `OLDER_LOTS`), a lot
    recorded before December 16, 2023 that is too small, too narrow, has too
    little street frontage, or holds more homes than its land allows, may
    still hold a detached house, a two-unit house or a townhouse. Every lot
    on the map is taken to be that old. The rows it falls short on get a
    status of their own that counts as passing, keeping the shortfall on
    show, and their reasons are dropped.

    Returns True when the lot is excused this way, so floor space and
    height are judged by that rule's limits instead of the zone's.
    """
    rules, kind = facts.rules, facts.home_type
    short = [row for row in findings.results
             if row.rule in LOT_RULES and row.status in (FAILS, CLOSE)]
    if not short or kind not in rules.allowed:
        return False
    # Section 12-402 covers any home the zone allows, small apartment buildings included.
    if rules.name in SUBSTANDARD_LOTS.zones:
        if kind != "multi" or facts.units <= rules.max_multi_units:
            _judge_substandard_lot(facts, findings, short)
        return False
    if kind not in HOUSE_LIKE:
        return False
    clear = any(row.status == FAILS for row in short)
    if rules.name not in OLDER_LOTS.zones:
        # The note says the lot falls short, which a close call doesn't settle.
        if rules.undersized_lot_note and clear:
            findings.notes.append(rules.undersized_lot_note)
        return False
    for row in short:
        row.status = OLDER_LOT
        row.explanation = older_lot_explanation(row, rules.label)
    _drop_lot_findings(findings)
    if not clear:
        findings.notes.append(
            f"This lot may fall short of what the {rules.label} asks of new lots; it is "
            "within the map's measuring error, so it's too close to call. If it does, lots "
            f"recorded before {OLDER_LOTS.recorded_before} may still hold a house, a "
            "two-unit house or a townhouse, and floor space and height would be judged "
            "by the older-lot limits instead of the zone's.")
        return True
    findings.notes.append(
        f"This lot falls short of what the {rules.label} asks of new lots, but lots "
        f"recorded before {OLDER_LOTS.recorded_before} may still hold a house, a "
        "two-unit house or a townhouse. The home is held to the zone's yard and open "
        f"space rules, floor space up to {OLDER_LOTS.floor_area_ratio:.0%} of the lot, "
        f"and a height of {_feet(OLDER_LOTS.height)}.")
    return True


def _drop_lot_findings(findings) -> None:
    """Forget the lot size and width reasons and close calls, once a rule excuses the shortfall."""
    findings.reasons = [reason for reason in findings.reasons
                        if reason.kind not in ("lot_size", "lot_width")]
    findings.close_calls = [reason for reason in findings.close_calls
                            if reason.kind not in ("lot_size", "lot_width")]


def _lot_rule_margin(row: RuleResult) -> float:
    """The slack for a lot size, width or frontage row, for the tests in `_at_least`."""
    return AREA_MARGIN if row.rule == "lot_area" else WIDTH_MARGIN


# Answers to one test of the rule for undersized lots: met, missed, or too
# close to call (a measurement within the margin for error, or missing).
YES, NO, UNSURE = "yes", "no", "unsure"


def _at_least(own: float | None, other: float | None, margin: float) -> str:
    """Whether `own` is at least `other`, leaving the margin for error undecided."""
    if own is None or other is None:
        return UNSURE
    if own >= other:
        return YES
    return NO if own < other * (1 - margin) else UNSURE


def _all_of(answers) -> str:
    """Combine answers that must all be YES."""
    answers = list(answers)
    if NO in answers:
        return NO
    return YES if all(answer == YES for answer in answers) else UNSURE


def _lot_dimensions(findings) -> list[RuleResult]:
    """The lot size, width and frontage rows the zone sets a minimum for."""
    return [row for row in findings.results
            if row.rule in LOT_RULES and row.status not in (NO_RULE, NOT_REQUIRED)]


def _own_measure(facts, row: RuleResult) -> float | None:
    """This lot's measurement on a row, or None when the map couldn't take it.

    Lot size compares whole lots, even where the row shows land per home.
    """
    if row.status not in (PASSES, CLOSE, FAILS) or row.measured is None:
        return None
    return facts.area if row.rule == "lot_area" else row.measured


def _meets_share_of_minimum(rows: list[RuleResult]) -> str:
    """Section 12-402(A): at least 90% of every minimum the zone sets."""
    share = SUBSTANDARD_LOTS.share_of_minimum
    return _all_of(
        _at_least(row.measured if row.status in (PASSES, CLOSE, FAILS) else None,
                  share * row.required if row.required else None, _lot_rule_margin(row))
        for row in rows)


def _block_face_count(facts, rows: list[RuleResult]) -> tuple[int, int, int]:
    """Section 12-402(B): count the same-zone block face lots this lot matches.

    A neighbor counts only when this lot is at least as large, as wide and
    as long on the street as it, all three at once. Returns (neighbors
    matched, neighbors too close to call, all developed same-zone
    neighbors).
    """
    matched = unsure = 0
    for lot in facts.block_face_lots:
        answer = _all_of(
            _at_least(_own_measure(facts, row),
                      lot.area if row.rule == "lot_area" else getattr(lot, row.rule),
                      _lot_rule_margin(row))
            for row in rows)
        matched += answer == YES
        unsure += answer == UNSURE
    return matched, unsure, len(facts.block_face_lots)


def _meets_block_face(count: tuple[int, int, int]) -> str:
    matched, unsure, total = count
    needed = SUBSTANDARD_LOTS.share_of_block_face * total
    if total and matched >= needed:
        return YES
    if total and matched + unsure < needed:
        return NO
    return UNSURE


def _judge_substandard_lot(facts, findings, short: list[RuleResult]) -> None:
    """Apply the rule for undersized lots in R-20 to R-2-5 (section 12-402).

    `short` are the lot size, width and frontage rows the lot fails or is
    too close to call on. A lot with at least 90% of every minimum, or at
    least the size, width and frontage of half the developed same-zone lots
    on its block face, may hold a home that meets the zone's other rules.
    Its short rows get the older-lot status, which counts as passing. A lot
    that meets neither needs a special use permit, so its rows keep failing,
    or stay too close to call, and say what the rule asks.

    A test is met only when every measurement it needs was taken and clears
    the bar outright; a measurement within the margin for error, or one the
    map couldn't take, leaves it undecided. When neither test is met and
    either is undecided, the rows keep failing too, since the shortfall is
    real, but say the map can't tell whether the rule excuses it.
    """
    rules = facts.rules
    rows = _lot_dimensions(findings)
    minimum = _meets_share_of_minimum(rows)
    count = _block_face_count(facts, rows)
    block_face = _meets_block_face(count)
    if minimum == YES:
        outcome = "minimum"
    elif block_face == YES:
        outcome = "block_face"
    elif minimum == NO and block_face == NO:
        outcome = "permit"
    else:
        outcome = "unknown"
    only_close = all(row.status == CLOSE for row in short)
    for row in short:
        if outcome in ("minimum", "block_face"):
            row.status = OLDER_LOT
        else:
            _permit_could_allow(row, ("undersized_lot",))
        row.explanation = " ".join(filter(None, [
            close_explanation(row),
            substandard_lot_explanation(row, rules.label, outcome, count if count[2] else None)]))
    if outcome in ("minimum", "block_face"):
        _drop_lot_findings(findings)
    findings.notes.append(substandard_lot_note(rules.label, outcome, close=only_close))


def _add_older_lot_note(row: RuleResult, note: str) -> None:
    """Put the older-lot note ahead of whatever the row's tooltip already says.

    A row that passes only thanks to the margin also keeps that explanation,
    which `explain_close_calls` would otherwise add later.
    """
    row.explanation = " ".join(filter(None, [note, row.explanation or close_explanation(row)]))


@dataclass
class YardGap:
    """How far a home sits from one side of its lot, and where."""

    gap: float
    # From the closest point on the home to the closest point on the lot line.
    nearest: LineString
    # Every lot line on this side, and whether each borders an alley or other open land.
    lines: list[LineString]
    lines_open: list[bool] = field(default_factory=list)
    # The roof of the part of the home this gap is measured from, whose
    # height as the ordinance measures it sets the setback ratio's depth.
    roof: RoofHeight | None = None
    facing_only: bool = False
    alley_credit: float = 0.0
    # True when `alley_credit` is the typical-alley estimate, not a mapped width.
    alley_estimated: bool = False

    @property
    def height(self) -> float:
        """The part's height as the ordinance measures it, or 0 when unknown."""
        return self.roof.height if self.roof is not None else 0.0


def _nearest_line(home, line) -> LineString:
    """The shortest line between a home and a lot line."""
    on_home, on_line = nearest_points(home.shape, line)
    return LineString([on_home, on_line])


def _facing_gap(shape, line):
    """Measure only the wall facing the interior of this stretch of boundary."""
    if line.length <= 0.02:
        return None
    interior = substring(line, 0.01, line.length - 0.01)
    reach = max(shape.length, shape.distance(line) + shape.length)
    facing = shape.intersection(interior.buffer(reach, cap_style="flat"))
    if facing.area <= 0:
        return None
    return LineString(nearest_points(facing, line))


def _lot_line_alley_credit(line, nearest, alleys) -> float:
    """Half the mapped alley width on a perpendicular through this yard measurement."""
    if alleys is None:
        return 0.0
    # Lot outline pieces run counterclockwise, so their outside is to the right.
    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
    outward = np.array([y1 - y0, x0 - x1]) / line.length
    # Stay on this piece at corners, where the nearest point can be its endpoint.
    along = line.project(shapely.Point(nearest.coords[-1]))
    inset = min(0.02, line.length / 2)
    point = line.interpolate(max(inset, min(along, line.length - inset)))
    anchor = np.array(point.coords[0])
    inward_end = anchor - outward * lot_lines.MAX_STREET_DISTANCE
    outward_end = anchor + outward * lot_lines.MAX_STREET_DISTANCE
    cross_section = LineString([inward_end, outward_end])
    runs = [run for run in shapely.get_parts(cross_section.intersection(alleys))
            if run.geom_type == "LineString" and run.distance(point) <= DISTANCE_MARGIN
            and max((np.asarray(coord) - anchor) @ outward for coord in run.coords) > 0
            and run.length < lot_lines.MAX_STREET_DISTANCE]
    closest = min(runs, key=point.distance, default=None)
    return closest.length / 2 if closest is not None else 0.0


def _part_gaps(gap: YardGap, parts: list[RoofHeight], alleys=None,
               credit_alleys=False) -> list[YardGap]:
    """The same side's gap, measured again from each part of the home.

    The setback ratio pairs each part of a building with its own height
    (the ordinance's definition of setback ratio), so a low rear wing is
    judged by its own height and a taller block behind it by its own
    distance. With `credit_alleys`, half the alley behind a lot line counts
    toward this ratio (section 7-1003): half its mapped paving width, or
    half a typical alley where the line borders open land with no mapped paving.
    """
    measured = []
    lines_open = gap.lines_open or [False] * len(gap.lines)
    for roof in parts:
        choices = []
        for line, is_open in zip(gap.lines, lines_open):
            nearest = (_facing_gap(roof.outline, line) if gap.facing_only
                       else LineString(nearest_points(roof.outline, line)))
            if nearest is None:
                continue
            credit, estimated = 0.0, False
            if credit_alleys:
                credit = _lot_line_alley_credit(line, nearest, alleys)
                if not credit and is_open:
                    credit, estimated = ESTIMATED_ALLEY_CREDIT, True
            choices.append(YardGap(nearest.length, nearest, gap.lines, gap.lines_open, roof,
                                   alley_credit=credit, alley_estimated=estimated))
        if choices:
            measured.append(min(choices, key=lambda part: part.gap + part.alley_credit))
    return measured


def _corner_remainder_is_rear(facts) -> bool:
    """Whether the lot lines away from both streets make up the lot's rear yard.

    True for a townhouse on a corner lot in a zone with the RM zone's corner
    lot rule: both street sides are front yards, and "the remaining yard on
    an exterior townhouse lot" must meet the rear yard rule. A townhouse on
    a corner is at the end of its row, so it is such an exterior lot.
    """
    return (facts.lines.is_corner and facts.rules.corner_townhouse_rear_yard
            and facts.home_type == "townhouse")


def _yard_gaps(facts, home) -> tuple[dict, dict]:
    """Measure a home's gap to each side, the rear, and the street.

    Returns a dict with keys -1 and +1 (the two sides), "rear" and "front",
    each a YardGap, or missing when the lot has no such edge. Also returns
    the keys that share a wall with a neighbor, each with the lot lines
    along that wall. Sides with a shared wall are left out of the first
    dict; a rear only loses the lines on the wall.

    Corner and through lots have no rear: every lot line off the street is
    a side. The exception is a corner townhouse lot under the RM zone's
    corner lot rule, where every such line not on a shared wall is the rear,
    as long as it lies straight across from some part of the home and no
    attached neighbor fills the ground in between. That leaves out the
    stretch of a shared-wall lot line that runs on past the back of the
    home, which the home's corner sits right beside but which bounds no
    yard of its own, and a shared wall the map draws a few feet off its
    lot line.
    """
    lines = facts.lines
    along, inward = lines.front_direction, lines.inward
    center = np.array(home.shape.centroid.coords[0])
    front_anchor = np.array(lines.front_line.centroid.coords[0])
    home_depth = (center - front_anchor) @ inward
    outline = np.asarray(largest_polygon(home.shape).exterior.coords)[:, :2]
    deepest = ((outline - front_anchor) @ inward).max()
    # A lot line only counts as the rear if it lies toward the back of the
    # home. This keeps a small jog in a side line from passing as a rear.
    rear_starts = home_depth + 0.6 * (deepest - home_depth)
    has_rear = not (lines.is_corner or lines.is_through)
    remainder_is_rear = _corner_remainder_is_rear(facts)
    corner_back_side = None
    if lines.is_corner and facts.rules.side_yards_by_lot_width and not remainder_is_rear:
        secondary = min((front for name, front in lines.fronts.items()
                         if name != lines.primary_street), key=lines.front_line.distance)
        # The non-street edge parallel to the primary front counts as a
        # single side yard, even if it extends past both sides of the home.
        corner_back_side = _side_of(facts, secondary.centroid.coords[0], home)

    gaps = {}
    shared_wall = {} if remainder_is_rear else _townhouse_side_walls(facts, home)
    for piece in lines.pieces:
        gap = piece.line.distance(home.shape)
        if piece.kind == "street":
            key = "front"
        else:
            runs_along_front = abs(piece.direction @ along) > ALONG_FRONT_DIRECTION
            behind_home = (piece.midpoint - front_anchor) @ inward > rear_starts
            wall = _shared_line(piece.line, home.shape, facts.attached_neighbors,
                                min_run=0.01 if remainder_is_rear else 4)
            on_shared_wall = not wall.is_empty
            if remainder_is_rear:
                if on_shared_wall:
                    key = _side_of(facts, piece.midpoint, home)
                    shared_wall.setdefault(key, []).append(wall)
                for line in shapely.get_parts(piece.line.difference(wall)):
                    nearest = _facing_gap(home.shape, line)
                    if nearest is None or _behind_neighbor(facts, nearest):
                        continue
                    if "rear" not in gaps:
                        gaps["rear"] = YardGap(nearest.length, nearest, [], facing_only=True)
                    entry = gaps["rear"]
                    entry.lines.append(line)
                    entry.lines_open.append(piece.kind == "open")
                    if nearest.length < entry.gap:
                        entry.gap, entry.nearest = nearest.length, nearest
                continue
            elif has_rear and runs_along_front and behind_home:
                if on_shared_wall:
                    shared_wall.setdefault("rear", []).append(piece.line)
                    continue
                key = "rear"
            else:
                key = (corner_back_side if corner_back_side is not None and runs_along_front
                       else _side_of(facts, piece.midpoint, home))
                if on_shared_wall:
                    shared_wall.setdefault(key, []).append(piece.line)
        if key not in gaps:
            gaps[key] = YardGap(gap, _nearest_line(home, piece.line), [piece.line],
                                [piece.kind == "open"])
            continue
        entry = gaps[key]
        entry.lines.append(piece.line)
        entry.lines_open.append(piece.kind == "open")
        if gap < entry.gap:
            entry.gap = gap
            entry.nearest = _nearest_line(home, piece.line)
    for key in shared_wall.keys() - {"rear"}:
        gaps.pop(key, None)
    return gaps, shared_wall


def _behind_neighbor(facts, gap) -> bool:
    """Whether a home attached to this one fills the gap between it and a lot line piece.

    A yard is open ground between a building and its lot line. When the
    attached neighbor's outline covers that ground, the city's lot lines and
    building outlines are a few feet apart there, and the line is really the
    shared wall between the two.
    """
    if facts.attached_neighbors is None:
        return False
    return gap.intersection(facts.attached_neighbors).length > 0.5 * gap.length


def _side_name(facts, key) -> str:
    """Name side -1 or +1 "left" or "right", seen from the street facing the lot."""
    inward = facts.lines.inward
    toward_right = np.array([inward[1], -inward[0]])
    return "right" if key * (facts.lines.front_direction @ toward_right) > 0 else "left"


def _yard_row(facts, role, status, gap=None, required=None, **fields) -> RuleResult:
    """One yard's row, with the gap and the required strip to draw when known.

    The strip is the required depth measured in from that side's lot lines.
    A row whose limit is a maximum gets no strip, since the lot drawing shades
    the strip as land the home reaches into.
    """
    row = RuleResult(f"yard:{role}", YARD_NAMES[role], status, unit="ft",
                     required=required, **fields)
    if gap is not None:
        row.measured = gap.gap
        row.shapes["gap"] = gap.nearest
        if required and row.limit == "min":
            row.shapes["strip"] = _strip(facts, gap.lines, required)
    return row


def _strip(facts, lines, depth):
    """The part of the lot within `depth` of the given lot lines."""
    return unary_union(
        [line.buffer(depth, cap_style="flat") for line in lines]).intersection(facts.shape)


def _keep_worst(rows: dict, row: RuleResult):
    """Keep whichever row for this yard shows the worst result.

    Status counts first, then how far the home falls short of the rule.
    """
    def badness(r):
        slack = (r.measured - r.required
                 if r.measured is not None and r.required is not None else math.inf)
        return _STATUS_RANK[r.status], -slack
    if row.rule not in rows or badness(row) > badness(rows[row.rule]):
        rows[row.rule] = row


def _check_yards(facts, findings, width, position):
    rules, lines = facts.rules, facts.lines
    lot = largest_polygon(facts.shape)
    homes, crossing = [], False
    for home in facts.homes:
        # Eaves and measuring error can put an outline a little past its lot line.
        outside = home.shape.difference(lot.buffer(DISTANCE_MARGIN)).area
        if outside > MAX_SHARE_OUTSIDE_LOT * home.shape.area:
            crossing = True
            findings.notes.append(
                "A building outline on this lot crosses the lot line in the "
                "city's map, so its yards were not checked."
            )
        else:
            homes.append(home)

    if lines.front_line is None:
        _check_yards_without_front(facts, findings, homes)
        return

    worst = {}  # yard name -> (shortfall, text)
    close_worst = {}  # the same, for yards short only by the map's measuring error

    def keep(found, name, shortfall, text):
        if name not in found or shortfall > found[name][0]:
            found[name] = (shortfall, text)

    def record(name, shortfall, text):
        keep(worst, name, shortfall, text)

    def record_close(name, shortfall, text):
        keep(close_worst, name, shortfall, text)

    rows = {}
    if crossing:
        for role in YARD_ROLES:
            _keep_worst(rows, _yard_row(facts, role, NOT_CHECKED,
                                        explanation=CROSSES_LOT_LINE))

    lot_neighbors = facts.attached_neighbors
    for home in homes:
        if _corner_remainder_is_rear(facts) and lot_neighbors is not None:
            touching_homes = [n for n in shapely.get_parts(lot_neighbors)
                              if home.shape.distance(n) <= 1.5]
            facts = replace(facts, attached_neighbors=unary_union(touching_homes)
                            if touching_homes else None)
        gaps, shared = _yard_gaps(facts, home)
        estimate = _home_height(facts, home)
        parts = estimate.parts if estimate is not None else []
        # Where side yards are simply counted (RM, historic RB), a wall on
        # the line is normal, so only the rear is screened there.
        screened = ("rear",) if rules.side_yards_by_lot_width else (-1, 1, "rear")
        # A building can genuinely sit on its lot line in the historic
        # districts. If the outline is local enough to measure, judge it.
        touching = [key for key in screened
                    if not facts.in_historic_district and key in gaps
                    and gaps[key].gap < TOUCHING_GAP]
        for key in touching:
            del gaps[key]
        if touching:
            findings.notes.append(
                "The city's map shows this home touching a lot line with "
                "no neighbor attached. That is more likely a mapping "
                "error than a real wall on the line, so that yard was "
                "not checked."
            )

        _keep_worst(rows, _front_row(facts, record, record_close, gaps["front"], home))
        for row in _side_rows(facts, record, record_close, gaps, shared, touching, parts,
                              width, position):
            _keep_worst(rows, row)
        _keep_worst(rows, _rear_row(facts, record, record_close, gaps.get("rear"), shared,
                                    touching, parts))

    findings.results += rows.values()
    for _, text in worst.values():
        findings.reasons.append(Reason("yards", text))
    # A yard that clearly breaks its rule for one home needs no close call for another.
    for name, (_, text) in close_worst.items():
        if name not in worst:
            _add_close_call(findings, "yards", text)


def _front_row(facts, record, record_close, gap, home):
    """Judge the front yard by whichever rule the zone sets for it.

    `gap` is the home's distance to the closest street the lot faces.
    `record` takes a yard that breaks its rule, `record_close` one short of
    it only by the map's measuring error.
    """
    rules = facts.rules
    if facts.home_type in rules.no_front_yard_for:
        return _yard_row(facts, "front", NOT_REQUIRED, gap,
                         explanation=no_front_yard_explanation(rules))
    if rules.contextual_front_yard is not None:
        return _contextual_front_row(facts, record, record_close, gap, home)
    if rules.front_yard_by_block_average:
        return _block_average_front_row(facts, home)
    if rules.front_at_lot_line_unless_approved:
        return _historic_front_row(facts, gap)
    if not rules.front_yard:
        return _yard_row(facts, "front", NOT_CHECKED, gap,
                         explanation=front_yard_explanation(rules))
    porch = None
    if home.sections and gap.gap < rules.front_yard:
        fronts = [_front_with_porch(facts, home, front, rules.front_yard)
                  for front in _street_fronts(facts, home, {})]
        if any(front.porch_depth for front in fronts):
            governed = min(fronts, key=lambda front: front.gap.gap)
            gap = governed.gap
            porch = _front_porch_explanation(governed)
    status = judge(gap.gap, rules.front_yard, DISTANCE_MARGIN, "min")
    if status == FAILS:
        record("front", rules.front_yard - gap.gap,
               f"Too close to the street: front yard is about "
               f"{_feet(gap.gap)}, but {_feet(rules.front_yard)} is required.")
    elif status == CLOSE:
        record_close("front", rules.front_yard - gap.gap,
                     f"Front yard is about {_feet(gap.gap)}; "
                     f"{_feet(rules.front_yard)} is required.")
    row = _yard_row(facts, "front", status, gap, rules.front_yard, detail="needs")
    if porch:
        row.explanation = " ".join(filter(None, [porch, close_explanation(row)]))
    return row


@dataclass
class StreetFront:
    """A home's front yard along one street the lot faces, and the neighbors it is compared with."""

    label: str
    gap: YardGap
    neighbors: list
    street: str
    porch_depth: float = 0.0


def _street_fronts(facts, home, neighbors_by_street) -> list[StreetFront]:
    """The home's gap to each street the lot faces, paired with the neighbors along that street.

    `neighbors_by_street` holds lists of `FrontSetback`s keyed by street name.
    """
    lines = facts.lines
    found = []
    for street in lines.fronts:
        front = front_for_yard(lines, street)
        center = lines.centerlines.get(street)
        gap = YardGap(front.distance(home.shape), _nearest_line(home, front),
                      list(front.geoms))
        found.append(StreetFront(center.label if center else street.title(), gap,
                                 neighbors_by_street.get(street) or [], street))
    return found


def _front_with_porch(facts, home, front, minimum):
    """Use the wall behind a likely porch if the porch meets section 7-202(E).

    The porch is looked for whenever the front yard is short at all, even by
    less than the map's measuring error, so a porch that qualifies is set
    aside before the yard is judged. The 10 ft the porch must leave in front
    of it gets the usual slack for distances.
    """
    if (not home.sections or front.gap.gap >= minimum
            or front.gap.gap + DISTANCE_MARGIN < MIN_YARD_IN_FRONT_OF_PORCH):
        return front
    tall_roof = unary_union([shape for shape, height in home.sections
                             if height > MAX_FRONT_PORCH_HEIGHT]).intersection(home.shape)
    if tall_roof.area == 0:
        return front
    lot_line = MultiLineString(front.gap.lines)
    pieces = lot_lines.street_pieces(facts.lines, front.street)
    inward = -sum(piece.length * piece.outward for piece in pieces)
    inward /= np.linalg.norm(inward) or 1.0
    origin = np.asarray(lot_line.centroid.coords[0])
    tall_setback = lot_line.distance(tall_roof)
    likely_porches = []
    for outline, height in home.sections:
        if not 0 < height <= MAX_FRONT_PORCH_HEIGHT:
            continue
        visible = outline.intersection(home.shape).difference(tall_roof)
        if (visible.area == 0 or visible.distance(tall_roof) > TOUCHING_GAP
                or visible.distance(lot_line) >= tall_setback):
            continue
        depth = np.ptp((shapely.get_coordinates(visible) - origin) @ inward)
        if depth <= MAX_FRONT_PORCH_DEPTH + 1e-7:
            likely_porches.append(visible)
    if not likely_porches:
        return front
    wall = home.shape.difference(unary_union(likely_porches))
    nearest = LineString(nearest_points(wall, lot_line))
    porch_depth = nearest.length - front.gap.gap
    if 0 < porch_depth <= MAX_FRONT_PORCH_DEPTH + 1e-7:
        gap = replace(front.gap, gap=nearest.length, nearest=nearest)
        return replace(front, gap=gap, porch_depth=porch_depth)
    return front


def _front_porch_explanation(front):
    if not front.porch_depth:
        return None
    clearance = front.gap.gap - front.porch_depth
    return (f"The map estimates a one-story porch from the low roof at the front. "
            f"It projects about {_feet(front.porch_depth)} from the wall and leaves "
            f"about {_feet(clearance)} to the front lot line. Section 7-202(E) allows "
            "a porch up to 10 ft deep with at least 10 ft of front yard, "
            "with the map's measuring margin applied to the yard.")


def _contextual_front_row(facts, record, record_close, closest, home):
    """Judge the front yard against the neighbors along the same street.

    Most zones ask that the front yard "be between the range established by
    the front yards within the contextual block face": the neighboring lots
    with buildings beside the lot and across the street (see
    `block_faces.py`). Once the shallowest of those is deeper than the zone's
    cap, the cap is enough. Otherwise the closest and furthest setbacks
    mark the two ends of the allowed range.

    The lot's own home isn't counted in the range. The ordinance defines the
    block face as the "abutting property", and its cap clause, the one place
    that counts the lot's own front yard, comes out the same either way for
    a home too close to the street.

    Each street a corner or through lot faces is judged against its own
    neighbors; the street where the home comes closest to failing sets the
    row. Streets with no neighbors to compare with are left out.
    """
    rules = facts.rules
    cap = rules.contextual_front_yard
    neighbors = facts.contextual_block_face
    if rules.screen_touching_front_neighbors:
        neighbors = {street: [n for n in setbacks if n.distance >= TOUCHING_GAP]
                     for street, setbacks in neighbors.items()}
    fronts = _street_fronts(facts, home, neighbors)
    judged = [front for front in fronts if front.neighbors]
    alone = [front.label for front in fronts if not front.neighbors]
    if not judged:
        return _yard_row(facts, "front", NOT_CHECKED, closest,
                         explanation=no_block_face_explanation(rules.label, alone))

    def needs(front):
        return min(min(n.distance for n in front.neighbors), cap)

    # A street contributes its closest boundary or the one it falls beyond.
    # When all neighbors sit past the cap, the ordinance sets only a minimum.
    def limiting_bound(front):
        measured = front.gap.gap
        lower = needs(front)
        setbacks = [neighbor.distance for neighbor in front.neighbors]
        upper = max(setbacks)
        if min(setbacks) > cap or measured - lower <= upper - measured:
            return measured - lower, lower, "min"
        return upper - measured, upper, "max"

    # The porch rule lets a porch reach into the front yard. It never counts
    # against a home, so the porch is set aside only where that helps.
    def with_porch(front):
        porched = _front_with_porch(facts, home, front, needs(front))
        return porched if limiting_bound(porched)[0] >= limiting_bound(front)[0] else front

    judged = [with_porch(front) for front in judged]

    worst = min(judged, key=lambda front: limiting_bound(front)[0])
    clearance, required, limit = limiting_bound(worst)
    distances = [n.distance for n in worst.neighbors]
    homes_only = all(n.is_home for n in worst.neighbors)
    status = judge(worst.gap.gap, required, DISTANCE_MARGIN, limit)
    if status != PASSES:
        if limit == "min":
            text = contextual_front_yard_reason(worst.label, worst.gap.gap, distances,
                                                homes_only, rules.label, cap,
                                                close=status == CLOSE)
        elif status == FAILS:
            text = (f"Too far back from {worst.label}: set back about "
                    f"{_feet(worst.gap.gap)}, but the deepest neighboring setback is "
                    f"{_feet(required)}.")
        else:
            text = (f"Set back about {_feet(worst.gap.gap)} from {worst.label}; "
                    f"the deepest neighboring setback is {_feet(required)}.")
        (record if status == FAILS else record_close)("front", -clearance, text)
    row = _yard_row(facts, "front", status, worst.gap, required,
                    limit=limit, detail="needs" if limit == "min" else "at most")
    row.explanation = " ".join(filter(None, [
        contextual_front_yard_explanation(worst.label, worst.gap.gap, distances, homes_only,
                                          rules.label, cap, len(judged) > 1, alone),
        _front_porch_explanation(worst), close_explanation(row)]))
    return row


def _block_average_front_row(facts, home):
    """Measure the front yard in the RM and CD zones, which line homes up with their block.

    The front wall sits at the front lot line, "unless a majority of the
    existing buildings with frontage on the same side of the block ... have
    a greater setback, in which case the front building line shall be the
    average distance of the existing buildings from the front lot line."
    With no other buildings on that side of the block, it sits at the lot
    line. A building measured within the yard margin of its lot line counts
    as at the line, since outlines include roof overhangs.

    The rule sets one exact line, so a home a few feet off the block's
    average breaks it. On real data about a third of RM street fronts miss
    it by more than the yard margin, which says more about how exact the
    map's measurements are than about the homes. So the row shows the
    home's setback and the line the block sets, but isn't judged. On a
    corner lot (both streets count, the RM zone says) the street where the
    home is furthest off its line is shown.
    """
    lot_vertices = shapely.points(shapely.get_coordinates(largest_polygon(facts.shape).exterior))
    found = []
    fronts = _street_fronts(facts, home, facts.block_side)
    for front in fronts:
        lot_depth = max(shapely.distance(unary_union(front.gap.lines), lot_vertices))
        # A large parcel can meet this block while its buildings sit far
        # away. Those distances cannot set a building line on this lot.
        others = [n.distance for n in front.neighbors if n.distance <= lot_depth]
        if not others and front.neighbors:
            continue
        set_back = sum(distance > DISTANCE_MARGIN for distance in others)
        target = sum(others) / len(others) if set_back * 2 > len(others) else 0.0
        found.append((front, target, set_back, len(others)))
    if not found:
        return _yard_row(facts, "front", NOT_CHECKED, min(fronts, key=lambda f: f.gap.gap).gap,
                         explanation=("The nearby buildings are set back farther than this lot "
                                      "extends, so the map could not estimate a front building line."))
    front, target, set_back, count = max(found, key=lambda each: abs(each[0].gap.gap - each[1]))
    row = _yard_row(facts, "front", NOT_CHECKED, front.gap, detail="should be about",
                    limit="max" if front.gap.gap > target else "min")
    row.required = target
    row.explanation = block_average_front_yard_explanation(
        front.label, front.gap.gap, target, count, set_back, facts.rules.label)
    if count < len(front.neighbors):
        row.explanation += " The estimate leaves out buildings set back beyond this lot's depth."
    return row


def _historic_front_row(facts, gap):
    """Judge the front yard of an RB home in the historic districts.

    There the front wall sits at the front lot line, or on another line the
    board of architectural review approves as fitting the district. A home
    at the line, give or take the map's measuring error, passes. One set
    back further may have that approval, which the map has no record of, so
    it isn't judged.
    """
    at_line = gap.gap <= DISTANCE_MARGIN
    return _yard_row(facts, "front", PASSES if at_line else NOT_CHECKED, gap,
                     explanation=historic_front_yard_explanation(
                         facts.rules.label, gap.gap, at_line))


def _side_rows(facts, record, record_close, gaps, shared, touching, parts, width,
               position):
    """Judge both side yards. Returns the left and right rows.

    `parts` is the home split by roof height, each part's roof estimated
    the ordinance's way, or empty when the home's height is unknown.
    `record` takes a yard that breaks its rule, `record_close` one short of
    it only by the map's measuring error.

    Where the zone counts side yards by lot width, a side within the
    measuring error of 5 ft may or may not count. If the home has enough
    side yards only by counting those, the count is too close to call.
    """
    rules, lines = facts.rules, facts.lines
    if not rules.side_yards_by_lot_width:
        return [_side_row(facts, record, record_close, key, gaps.get(key), shared, touching,
                          parts, width, position) for key in (-1, 1)]

    measure = width if width is not None else lines.frontage
    # Give an uncertain measurement just above either threshold the lower count.
    needed = sum(measure > threshold * (1 + WIDTH_MARGIN) for threshold in (25, 35))
    # A shared wall is a side with no yard at all.
    yards = {key: judge(gaps[key].gap, 5, DISTANCE_MARGIN, "min") for key in (-1, 1) if key in gaps}
    sure = sum(status == PASSES for status in yards.values())
    maybe = [key for key, status in yards.items() if status == CLOSE]
    if _corner_remainder_is_rear(facts) or sure >= needed:
        count = PASSES
    elif sure + len(maybe) >= needed:
        count = CLOSE
    else:
        count = FAILS
    wanted = (f"A lot this wide ({_feet(measure)}) needs "
              f"{'two side yards' if needed == 2 else 'a side yard'} of at least 5 ft")
    if count == FAILS:
        have = sure + len(maybe)
        record("side", needed - have, f"{wanted}; this home has {have}.")
    elif count == CLOSE:
        if len(maybe) == 1:
            found = (f"this home's {_side_name(facts, maybe[0])} side yard is about "
                     f"{_feet(gaps[maybe[0]].gap)}")
        else:
            found = ("this home's side yards are about "
                     + " and ".join(_feet(gaps[key].gap) for key in maybe))
        record_close("side", 5 - min(gaps[key].gap for key in maybe), f"{wanted}; {found}.")
    return [_counted_side_row(facts, key, gaps.get(key), shared, measure, needed, count,
                              yards.get(key))
            for key in (-1, 1)]


def _counted_side_row(facts, key, gap, shared, measure, needed, count, status):
    """A side yard row where the zone counts side yards by lot width.

    `count` says whether the home has enough side yards (PASSES, CLOSE or
    FAILS) and `status` how this side compares with 5 ft, or None when it
    has no gap. When the home has too few yards, every side without one
    fails, so the rows always agree with the reason written for the lot.
    A side the count leans on that is within the measuring error of 5 ft
    is too close to call.
    """
    role = _side_name(facts, key)
    if _corner_remainder_is_rear(facts):
        if key in shared:
            return _yard_row(facts, role, NOT_REQUIRED, explanation=SHARED_WALL)
        return _yard_row(facts, role, NOT_CHECKED, explanation=(
            corner_side_as_rear_explanation(facts.rules.label)))
    text = side_count_explanation(facts.rules.label, measure, needed)
    if needed == 0:
        return _yard_row(facts, role, NOT_REQUIRED, gap, explanation=text)
    if count == FAILS and status not in (PASSES, CLOSE):
        return _yard_row(facts, role, FAILS, gap, 5, detail="needs", explanation=text)
    if key in shared:
        return _yard_row(facts, role, NOT_REQUIRED, explanation=SHARED_WALL)
    if gap is None:
        return _yard_row(facts, role, NOT_CHECKED, explanation=NO_SIDE_LINE)
    if status == CLOSE and count != PASSES:
        row = _yard_row(facts, role, CLOSE, gap, 5, detail="needs")
        row.explanation = f"{text} {close_explanation(row)}"
        return row
    return _yard_row(facts, role, PASSES, gap, 5, detail="needs", explanation=text)


def _side_row(facts, record, record_close, key, gap, shared, touching, parts, width,
              position):
    """A side yard row where the zone sets a side yard depth."""
    rules, kind = facts.rules, facts.home_type
    role = _side_name(facts, key)
    if rules.townhouse_side_yard_on_interior_ends_only and kind == "townhouse":
        exempt_through = rules.townhouse_side_yard_exempt_through_width
        qualifier = (f" wider than {_feet(exempt_through)}"
                     if exempt_through is not None else "")
        explanation = f"Only interior end lots{qualifier} require a townhouse side yard."
        if position in {"interior", "corner"}:
            return _yard_row(facts, role, NOT_REQUIRED, gap, explanation=explanation)
        if width is None:
            return _yard_row(facts, role, NOT_CHECKED, gap, explanation=explanation)
        if exempt_through is not None and width <= exempt_through:
            return _yard_row(facts, role, NOT_REQUIRED, gap, explanation=explanation)
    if key in touching:
        return _yard_row(facts, role, NOT_CHECKED, explanation=MAPPING_ERROR)
    if key in shared and kind == "semi" and not rules.split_twin_lots_allowed:
        return _split_twin_row(facts, record, role, shared[key])
    if key in shared:
        return _yard_row(facts, role, NOT_REQUIRED, explanation=SHARED_WALL)
    if width is not None and width < rules.no_side_yard_below_width:
        return _yard_row(facts, role, NOT_REQUIRED, gap, explanation=(
            f"Lots narrower than {_feet(rules.no_side_yard_below_width)} need "
            f"no side yards in the {rules.label}."))
    if kind not in rules.side_yard:
        return _yard_row(facts, role, NO_RULE, gap, explanation=no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "side yard rule"))
    if kind == "townhouse" and position == "unknown":
        return _yard_row(facts, role, NOT_CHECKED, gap, explanation=(
            "The map could not tell whether this lot is at the end of the townhouse row, "
            "so it could not determine which side needs a yard."))
    if gap is None:
        return _yard_row(facts, role, NOT_CHECKED, explanation=NO_SIDE_LINE)
    part_gaps = _part_gaps(gap, parts)
    status, required, detail, shown = _judge_yard(
        record, record_close, "side", "Side", gap, part_gaps, rules.side_yard[kind])
    if status == PASSES:
        question = _yard_if_read_otherwise(facts, record_close, role, ("side", "Side"),
                                           part_gaps, rules.side_yard[kind])
        if question is not None:
            return question
    row = _yard_row(facts, role, status, shown, required, detail=detail)
    _explain_yard_height(row, rules.side_yard[kind], shown, len(part_gaps) > 1)
    return row


def _split_twin_row(facts, record, role, wall_lines):
    """Fail the shared-wall side of a twin half on a lot of its own, where the zone forbids that.

    The lot line runs along the wall the two halves share, so this side has
    no yard at all. The row shows the zone's least side yard as a strip
    along that line.
    """
    rules = facts.rules
    minimum = rules.side_yard["semi"].minimum
    record("split twin", minimum, split_twin_reason(rules.label))
    row = _yard_row(facts, role, FAILS, required=minimum, measured=0.0, detail="needs",
                    explanation=split_twin_explanation(rules.label, minimum))
    row.shapes["strip"] = _strip(facts, wall_lines, minimum)
    return row


def _rear_row(facts, record, record_close, gap, shared, touching, parts):
    """The rear yard row, crediting half of an alley behind the lot.

    On a corner lot this is checked only under the RM zone's corner lot
    rule, where the yard left over on a townhouse lot, away from both
    streets, must meet the rear yard rule. It isn't judged when the home is
    attached to a neighbor but no lot line runs along the shared wall: the
    lot lines and outlines are a few feet apart there, and the map can't
    tell which line is the wall and which bounds the yard.
    """
    rules, kind = facts.rules, facts.home_type
    corner_rear = _corner_remainder_is_rear(facts)
    if "rear" in touching:
        return _yard_row(facts, "rear", NOT_CHECKED, explanation=MAPPING_ERROR)
    if facts.lines.is_corner and not corner_rear:
        return _yard_row(facts, "rear", NOT_CHECKED, explanation=CORNER_NO_REAR)
    if gap is None and corner_rear:
        return _yard_row(facts, "rear", NOT_CHECKED,
                         explanation=corner_no_rear_yard_explanation(rules.label))
    if corner_rear and not shared and facts.attached_neighbors is not None:
        return _yard_row(facts, "rear", NOT_CHECKED, gap,
                         explanation=corner_wall_not_found_explanation(rules.label))
    if gap is None:
        if "rear" in shared:
            return _yard_row(facts, "rear", NOT_REQUIRED, explanation=SHARED_WALL)
        return _yard_row(facts, "rear", NOT_CHECKED, explanation=NO_REAR_FOUND)
    rear_yard = rules.rear_yard_for(kind)
    if not rear_yard:
        return _yard_row(facts, "rear", NO_RULE, gap, explanation=no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "rear yard rule"))
    part_gaps = _part_gaps(gap, parts, facts.alleys, credit_alleys=True)
    status, required, detail, shown = _judge_yard(record, record_close, "rear", "Rear", gap,
                                                  part_gaps, rear_yard)
    if status == PASSES:
        question = _yard_if_read_otherwise(facts, record_close, "rear", ("rear", "Rear"),
                                           part_gaps, rear_yard)
        if question is not None:
            return question
    explanation = None
    if shown.alley_credit:
        credited = shown.gap + shown.alley_credit
        detail += ", counting half the alley"
        if shown.alley_estimated:
            source = ("The city's map traces no alley paving here, so the map counts half "
                      f"a typical alley, {_feet(shown.alley_credit)}, toward the setback ratio")
        else:
            source = (f"Counting half the mapped alley paving adds {_feet(shown.alley_credit)} "
                      "toward the setback ratio. Paving is often narrower than the alley "
                      "itself, so this credit may run low")
        explanation = (
            f"About {_feet(shown.gap)} to the back lot line. {source}, "
            f"for about {_feet(credited)} against the {_feet(required)} needed.")
        if status == CLOSE:
            explanation += f" {WITHIN_ERROR} {YARD_EAVES_NOTE}"
    row = _yard_row(facts, "rear", status, shown, required,
                    detail=detail, explanation=explanation)
    _explain_yard_height(row, rear_yard, shown, len(part_gaps) > 1)
    if corner_rear:
        row.explanation = " ".join(filter(None, [
            corner_rear_yard_explanation(rules.label),
            row.explanation or close_explanation(row)]))
    return row


def _explain_yard_height(row: RuleResult, yard, shown: YardGap, several: bool) -> None:
    """Say which height sized this yard, when the home's height set its depth.

    Adds to the row's explanation, keeping whatever it already says (or the
    note about the margin, which `explain_close_calls` would otherwise add later).
    Rows judged against the fixed minimum are left alone.
    """
    if shown.roof is None or row.required is None or row.required <= yard.minimum:
        return
    row.explanation = " ".join(filter(None, [
        row.explanation or close_explanation(row),
        yard_height_explanation(yard.per_foot_of_height, shown.roof, several)]))


def _judge_yard(record, record_close, name, label, gap, part_gaps, yard):
    """Judge one yard, recording it when it is too small.

    The fixed minimum is measured from the closest part of the home (`gap`).
    The setback ratio is checked for each part in `part_gaps` at that part's
    own distance and height, and the part that comes off worst decides.
    With no parts (the home's height is unknown) only the minimum is checked.
    The fixed minimum is a firm finding. The taller-building rule leans on
    an estimated height, so its wording says so. A yard that breaks either
    rule goes to `record`; one short only by the map's measuring error goes
    to `record_close`.

    Returns the yard's status (PASSES, CLOSE or FAILS), the depth it was
    judged against, a short label for that depth ("needs", or "a home this
    tall needs" when height sets it), and the gap to show: the closest one,
    or the deciding part's when the setback ratio sets the depth.
    """
    status = judge(gap.gap, yard.minimum, DISTANCE_MARGIN, "min")
    if status == FAILS:
        record(name, yard.minimum - gap.gap + 1000,
               f"{label} yard is too small: about {_feet(gap.gap)}, but at least "
               f"{_feet(yard.minimum)} is required.")
        return FAILS, yard.minimum, "needs", gap
    result = (status, yard.minimum, "needs", gap)
    shortfall = yard.minimum - gap.gap
    close_text = (f"{label} yard is about {_feet(gap.gap)}; at least "
                  f"{_feet(yard.minimum)} is required.")
    worst = max(part_gaps, default=None,
                key=lambda part: yard.required(part.height) - part.gap - part.alley_credit)
    if worst is not None and yard.required(worst.height) > yard.minimum:
        credited = worst.gap + worst.alley_credit
        required = yard.required(worst.height)
        several = len(part_gaps) > 1
        detail = (f"its {_feet(worst.height)} tall part needs" if several
                  else "a home this tall needs")
        by_height = judge(credited, required, DISTANCE_MARGIN, "min")
        too_small = f"{label} yard is too small for the building's height:"
        if several:
            where = (f"the part of the home roughly {_feet(worst.height)} tall is about "
                     f"{_feet(worst.gap)} from the lot line")
            if by_height == FAILS:
                text = f"{too_small} {where}, but needs about {_feet(required)}."
            else:
                text = f"{label} yard: {where} and needs about {_feet(required)}."
        else:
            tall = f"a building this tall (roughly {_feet(worst.height)}) needs about"
            if by_height == FAILS:
                text = f"{too_small} about {_feet(worst.gap)}, but {tall} {_feet(required)}."
            else:
                text = f"{label} yard is about {_feet(worst.gap)}; {tall} {_feet(required)}."
        if worst.alley_credit:
            text += f" With half the alley behind, the yard counts for about {_feet(credited)}."
        if by_height == FAILS:
            record(name, required - credited, text)
            return FAILS, required, detail, worst
        # A close call on either rule outweighs a pass on the other.
        if by_height == CLOSE or status == PASSES:
            result = (by_height, required, detail, worst)
            shortfall, close_text = required - credited, text
    if result[0] == CLOSE:
        record_close(name, shortfall, close_text)
    return result


def _yard_if_read_otherwise(facts, record_close, role, names, part_gaps, yard) -> RuleResult | None:
    """A too-close-to-call row for a yard that passes only under one reading of the rules, or None.

    A roof the ordinance can be read as measuring higher would need a deeper
    yard. `names` are the yard's key and label for `record_close`.
    """
    short = []
    for part in part_gaps:
        credited = part.gap + part.alley_credit
        for reading in part.roof.other_readings:
            needed = yard.required(reading.height)
            if needed > yard.minimum and judge(credited, needed, DISTANCE_MARGIN, "min") != PASSES:
                short.append((needed - credited, needed, part, reading))
    if not short:
        return None
    shortfall, needed, part, reading = max(short, key=lambda found: found[0])
    name, label = names
    explanation = yard_other_reading_explanation(
        label, part.gap, part.alley_credit, needed, reading)
    record_close(name, shortfall, explanation)
    return _yard_row(facts, role, CLOSE, part, needed, detail="may need", explanation=explanation)


def _check_yards_without_front(facts, findings, homes):
    """Fallback when no street front is known: test only the fixed minimum.

    Without a front we cannot tell side from rear, so we use the smaller of
    the two fixed minimums and skip homes that share a wall. The four usual
    yard rows are left unchecked; the nearest lot line gets a row of its own.
    """
    rules, kind = facts.rules, facts.home_type
    exempt = kind in rules.no_front_yard_for
    for role in YARD_ROLES:
        if role == "front" and exempt:
            findings.results.append(_yard_row(facts, role, NOT_REQUIRED,
                                              explanation=no_front_yard_explanation(rules)))
        else:
            findings.results.append(_yard_row(facts, role, NOT_CHECKED, explanation=NO_STREET))
    if exempt:
        return  # The closest edge could be the exempt front.
    if not homes or facts.attached_neighbors is not None or rules.side_yards_by_lot_width:
        return
    minimums = [yard.minimum for yard in
                (rules.side_yard.get(kind), rules.rear_yard_for(kind)) if yard]
    if not minimums:
        return
    needed = min(minimums)
    gap, home, piece = min(((piece.line.distance(home.shape), home, piece)
                            for home in homes for piece in facts.lines.pieces),
                           key=lambda found: found[0])
    nearest = YardGap(gap, _nearest_line(home, piece.line), [piece.line])
    if gap < TOUCHING_GAP:
        # Drawn on the line with no neighbor attached: a mapping error.
        findings.results.append(_yard_row(facts, "nearest", NOT_CHECKED, nearest,
                                          explanation=MAPPING_ERROR))
        return
    status = judge(gap, needed, DISTANCE_MARGIN, "min")
    if status == FAILS:
        findings.reasons.append(Reason(
            "yards",
            f"Too close to a lot line: about {_feet(gap)}, but at least "
            f"{_feet(needed)} is required.",
        ))
    elif status == CLOSE:
        _add_close_call(findings, "yards",
                        f"The home is about {_feet(gap)} from a lot line; at least "
                        f"{_feet(needed)} is required.")
    row = _yard_row(facts, "nearest", status, nearest, detail="needs")
    row.required = needed
    findings.results.append(row)


def _accessory_yard_exception(facts, building, shed_area, garage_use, height, behind,
                              behind_front, nearest, say_within_error=True
                              ) -> tuple[str, str, ExceptionCondition | None]:
    """Check the possible shed and garage exceptions for an accessory in a yard.

    The shed path and the garage path each take the worst of their
    conditions, and the exception's result is the better of the two paths.
    `behind` is how far, in feet, the outbuilding reaches forward of the
    home's back wall, and `behind_front` how far forward of its front wall
    (zero or less when it is wholly behind). `shed_area` is the floor space
    of all the lot's outbuildings within the shed limit. `garage_use` is
    "only" when the garage exception is this outbuilding's to use and
    "taken" when another outbuilding on the lot uses it, or "unknown" when
    another large outbuilding stands outside the required yards and may or
    may not be a garage. Returns `(status, explanation, condition)` with a
    status of `PASSES`, `CLOSE`, `NOT_CHECKED` or `FAILS`, and the measured
    condition that made a `CLOSE` result, or None. With
    `say_within_error` False, the explanation of a close call leaves out the
    sentence about the map's measuring error.
    """
    historic = facts.in_historic_district
    kind = facts.home_type
    shed_limit, shed_height = (65, 8) if historic else (100, 10)
    shed_allowed = kind in {"single", "semi", "two_unit"} or (historic and kind == "townhouse")
    unknown_height = "The city's height data is missing, so the exception couldn't be checked."
    conditions = []

    def add(path, status, words, measured=None, required=None, unit="", limit="max",
            told_when_failing=False):
        conditions.append(ExceptionCondition(path, status, words if status != PASSES else "",
                                             measured, required, unit, limit, told_when_failing))

    def over(measured, limit, unit):
        shown, limit_shown = show_pair(measured, limit, unit)
        return f"about {shown}", f"over the {limit_shown}"

    if shed_allowed:
        area = building.floor_area
        own = judge(area, shed_limit, FLOOR_AREA_MARGIN, "max", True)
        add("shed", own, "{}, {} a small shed may have".format(*over(area, shed_limit, "sq ft")),
            area, shed_limit, "sq ft")
        # `shed_area` counts only outbuildings within the shed limit, so one a
        # little over it adds its own floor space to the total.
        total = shed_area if area <= shed_limit else shed_area + area
        if own != FAILS and total > area:
            add("shed", judge(total, shed_limit, FLOOR_AREA_MARGIN, "max", True),
                "one of several sheds that total {}, {} allowed in all".format(
                    *over(total, shed_limit, "sq ft")), total, shed_limit, "sq ft")
        if height is None:
            add("shed", NOT_CHECKED, unknown_height)
        else:
            add("shed", judge(height, shed_height, HEIGHT_MARGIN, "max"),
                "{} tall, {} a small shed may be".format(*over(height, shed_height, "ft")),
                height, shed_height, "ft")
    garage_limit = 500 if facts.area >= 8000 else 250
    garage_height = 13.5 if facts.area >= 8000 else 11.5
    garage_barred = None
    if historic:
        garage_barred = "lots in the Old and Historic Alexandria or Parker-Gray districts"
    elif kind not in facts.rules.house_floor_area_allowance_for:
        garage_barred = f"this kind of home in the {facts.rules.label}"
    elif facts.area < 2500:
        garage_barred = "lots under 2,500 sq ft"
    elif garage_use == "taken":
        garage_barred = ("a garage that isn't the only garage on the lot, and the map gives the "
                         "exception to another large outbuilding here")
    else:
        area = building.floor_area
        add("garage", judge(area, garage_limit, FLOOR_AREA_MARGIN, "max", True),
            "{}, {} a garage in a side or rear yard may have on a lot this size".format(
                *over(area, garage_limit, "sq ft")), area, garage_limit, "sq ft")
        if judge(-behind, 0, DISTANCE_MARGIN, "min") == PASSES:
            pass
        elif judge(-behind_front, 0, DISTANCE_MARGIN, "min") != PASSES:
            # A garage clearly in front of the front wall has already failed as
            # forward of the main building, so this one is within the slack of it.
            add("garage", CLOSE,
                f"about {show_value(behind_front, 'ft')} in front of the house's front wall, where "
                "even the zoning director can't approve a garage")
        else:
            # Section 7-2501(B)(2)(c) lets the zoning director approve a spot
            # behind the front wall instead, and that approval isn't public.
            add("garage", NOT_CHECKED,
                "The garage stands beside the house rather than completely behind it. The "
                "zoning director can approve that spot when the lot leaves no room behind the "
                "house, but the map can't see whether that happened.", told_when_failing=True)
        if height is None:
            add("garage", NOT_CHECKED, unknown_height)
        else:
            add("garage", judge(height, garage_height, HEIGHT_MARGIN, "max"),
                "{} tall, {} a garage in a side or rear yard may be on a lot this size".format(
                    *over(height, garage_height, "ft")), height, garage_height, "ft")
        if garage_use == "unknown":
            add("garage", NOT_CHECKED,
                "The garage exception covers a garage only when it is the only garage on the "
                "lot. The map can't tell whether the lot's other large outbuilding is also a "
                "garage.")
        distance = judge(nearest, 1, DISTANCE_MARGIN, "min")
        where = (f"about {show_value(nearest, 'ft')} from the lot line" if nearest >= 0.05
                 else "touching or over the lot line")
        add("garage", distance, f"{where}, where a garage must be at least 1 ft away",
            max(nearest, 0), 1, "ft", "min")
        if distance == PASSES and nearest < 3:
            add("garage", NOT_CHECKED,
                "A garage within 3 ft of the lot line needs an alley there "
                "or a facing wall without doors or windows. The map can't see that.")
    path, status = deciding_exception_path(conditions, shed_allowed, garage_barred)
    explanation = exception_explanation(path, status, conditions, shed_allowed, garage_barred,
                                        say_within_error)
    deciding = None
    if status == CLOSE:
        deciding = next((c for c in conditions if c.path == path and c.status == CLOSE
                         and c.measured is not None), None)
    return status, explanation, deciding


def _share_of_slack_past_limit(row: RuleResult) -> float:
    """How far an outbuilding row is past its limit, counted in the map's measuring slack.

    0 is right at the limit and 1 is as far past it as a close call can be.
    Rows here measure floor space against an upper limit, height against an
    upper limit, or distance against a minimum, so this works for both kinds of
    limit and compares square feet with feet fairly. Counting in slack rather
    than as a share of the limit itself matches how "too close to call" is
    decided, and keeps a small limit (a garage 1 ft from the lot line) from
    making a tiny shortfall look huge. A row without numbers ranks lowest.
    """
    if row.measured is None or row.required is None:
        return -math.inf
    if row.unit == "sq ft":
        slack = row.required * FLOOR_AREA_MARGIN
    elif row.limit == "max":
        slack = HEIGHT_MARGIN
    else:
        slack = DISTANCE_MARGIN
    past = row.measured - row.required if row.limit == "max" else row.required - row.measured
    return past / slack


def _check_accessory_yards(facts, findings, width, position):
    """Check the yards around detached garages and sheds under sections 7-103 and 7-202."""
    buildings = [building for building in facts.outbuildings
                 if building.label == "garage or shed"]
    if not buildings:
        return
    name = "Garage and shed setbacks"
    about = ("Accessory buildings must be behind the main building's front wall and outside "
             "required yards. Sections 7-202 and 7-2501 allow some small sheds and rear garages "
             "in side and rear yards. The city records garages and sheds together.")
    if facts.lines.front_line is None:
        findings.results.append(RuleResult("yard:accessory", name, NOT_CHECKED,
                                           about=about, explanation=NO_STREET))
        return
    if facts.rules.long_townhouse_rows == "plan":
        findings.results.append(RuleResult("yard:accessory", name, NOT_CHECKED, about=about))
        return
    inward = facts.lines.inward
    homes = unary_union([home.shape for home in facts.homes])
    home_depths = shapely.get_coordinates(homes)[:, :2] @ inward
    facts_without_attached = replace(facts, attached_neighbors=None)
    front_minimums = [row.required for row in findings.results
                      if row.rule == "yard:front" and row.limit == "min" and row.required is not None]
    front_minimum = max(front_minimums, default=0)
    limit = 65 if facts.in_historic_district else 100
    small = [building for building in buildings if building.floor_area <= limit]
    shed_area = sum(building.floor_area for building in small)
    # Where the home needs no side yard (a shared wall, an interior townhouse
    # lot, a narrow lot), there is no required side yard for an outbuilding to sit in.
    no_side_yard = {row.rule for row in findings.results
                    if row.rule in {"yard:left", "yard:right"} and row.status == NOT_REQUIRED}

    def ignore_reason(*_):
        pass

    def judge_building(building, garage_use):
        """The row for one outbuilding, and whether it stands in a required side or rear yard."""
        in_yard = False
        outline = facts.all_buildings[building.index]
        accessory = Home(outline, height=building.height)
        estimate = building_height(accessory)
        parts = estimate.parts if estimate is not None else []
        height = estimate.height if estimate is not None else None
        gap, _ = _yard_gaps(facts_without_attached, accessory)
        depths = shapely.get_coordinates(outline)[:, :2] @ inward
        row = RuleResult("yard:accessory", name, PASSES, about=about, buildings=[building.index])
        forward = {judge(depths.min(), home_depths.min(), DISTANCE_MARGIN, "min"),
                   judge(gap["front"].gap, front_minimum, DISTANCE_MARGIN, "min")}
        if outline.distance(homes) < TOUCHING_GAP:
            row.status = NOT_CHECKED
            row.explanation = "The outline touches the home, so the map can't tell if it is detached."
        elif FAILS in forward:
            row.status = FAILS
            row.explanation = "The outbuilding is forward of the main building or in a required front yard."
            row.shapes["gap"] = gap["front"].nearest
        else:
            sides = [side for side in _side_rows(facts_without_attached, ignore_reason,
                                                 ignore_reason, gap, {}, [], parts, width,
                                                 position)
                     if side.rule not in no_side_yard]
            rear = _rear_row(facts_without_attached, ignore_reason, ignore_reason,
                             gap.get("rear"), {}, [], parts)
            yards = [*sides, rear]
            short = [yard for yard in yards if yard.status == FAILS]
            maybe = [yard for yard in yards if yard.status == CLOSE]
            if short or maybe:
                nearest = min((edge.gap for key, edge in gap.items() if key != "front"),
                              default=float("inf"))
                in_yard = True
                row.status, row.explanation, deciding = _accessory_yard_exception(
                    facts, building, shed_area, garage_use, height,
                    home_depths.max() - depths.min(), home_depths.min() - depths.min(), nearest,
                    say_within_error=bool(short))
                worst = max(short or maybe, key=lambda yard: yard.required - (yard.measured or 0))
                row.shapes = worst.shapes
                if not short and row.status != PASSES:
                    # It may not be in the yard at all, so a failed exception is only
                    # a close call, and one the map can't check stays unchecked.
                    if row.status == FAILS:
                        row.status = CLOSE
                    within = f" {WITHIN_ERROR}" if row.status == CLOSE else ""
                    row.explanation = (
                        "The outbuilding may be inside a required yard: it is about "
                        f"{_feet(worst.measured)} from the lot line where the "
                        f"{worst.name.lower()} needs {_feet(worst.required)}.{within} "
                        f"If it is inside the yard: {row.explanation}")
                elif row.status == FAILS and worst.measured is not None:
                    row.measured, row.required, row.unit = worst.measured, worst.required, "ft"
                    row.explanation += (f" So it needs the yard a house needs: it is about "
                                        f"{_feet(row.measured)} from the lot line where the "
                                        f"{worst.name.lower()} needs {_feet(row.required)}.")
                elif row.status == CLOSE and deciding is not None:
                    row.measured, row.required = deciding.measured, deciding.required
                    row.unit, row.limit = deciding.unit, deciding.limit
            else:
                row.explanation = "The map found no garage or shed inside the measured yard setbacks."
                side_yard = facts.rules.side_yard.get(facts.home_type)
                rear_yard = facts.rules.rear_yard_for(facts.home_type)
                if height is None and any(yard and yard.per_foot_of_height
                                          for yard in (side_yard, rear_yard)):
                    row.status = NOT_CHECKED
                    row.explanation = "The city has no height for this outbuilding. Its yard can depend on height."
            if CLOSE in forward and row.status in (PASSES, CLOSE):
                forward_note = ("The outbuilding may be forward of the main building or in a "
                                "required front yard.")
                row.explanation = (f"{forward_note} {WITHIN_ERROR}" if row.status == PASSES
                                   else f"{forward_note} {row.explanation}")
                row.status = CLOSE
        return row, in_yard

    def badness(row):
        """Rank a row by its result, then by how far past its limit it is.

        Unlike the home's own yard rows, an outbuilding the map couldn't judge
        outranks one that passes: a passing shed mustn't hide an unchecked garage.
        """
        return EXCEPTION_ORDER[row.status], _share_of_slack_past_limit(row)

    first = {building.index: judge_building(building, "only") for building in buildings}
    judged = {index: row for index, (row, _) in first.items()}
    large = [building for building in buildings if building not in small]
    in_yards = ([building for building in large if first[building.index][1]]
                if len(large) > 1 else [])
    if in_yards:
        # The garage exception covers a garage only when it is the only garage
        # on the lot, so read strictly, two garages in yards would both lose it.
        # The map reads it leniently: it gives the exception to the outbuilding
        # that leaves the lot's worst result best, and judges the others as sheds.
        use = "unknown" if len(in_yards) < len(large) else "only"
        taken = {building.index: judge_building(building, "taken")[0] for building in in_yards}
        using = {building.index: judge_building(building, use)[0] for building in in_yards}

        def outcome(user):
            rows = {**judged, **taken, user.index: using[user.index]}
            return rows, badness(max(rows.values(), key=badness))

        user = min(in_yards, key=lambda building: (outcome(building)[1], -building.floor_area))
        judged = outcome(user)[0]
    row = max((judged[building.index] for building in buildings), key=badness)
    findings.results.append(row)
    if row.status == FAILS:
        findings.reasons.append(Reason("yards", row.explanation))
    elif row.status == CLOSE:
        findings.close_calls.append(Reason("yards", row.explanation))
    _note_scan_height(facts, row)


def _home_indexes(facts) -> list[int]:
    """Where each home's outline sits in `facts.all_buildings`."""
    found = []
    for home in facts.homes:
        for index, outline in enumerate(facts.all_buildings):
            if outline.equals(home.shape):
                found.append(index)
                break
    return found


HOUSE_SHED_ALLOWANCE = 100
HISTORIC_SHED_ALLOWANCE = 65


def _shed_allowance(facts: LotFacts) -> float:
    """The most shed floor space section 2-145(B) leaves out on this lot.

    Section 2-145(B)(13) leaves out sheds that meet section 7-202(C)(2): up
    to 100 sq ft for houses and two-unit houses outside the historic
    districts, and up to 65 sq ft for those and townhouses inside them.
    Other homes get no shed exclusion.
    """
    is_house = facts.home_type in {"single", "semi", "two_unit"}
    if facts.in_historic_district and (is_house or facts.home_type == "townhouse"):
        return HISTORIC_SHED_ALLOWANCE
    return HOUSE_SHED_ALLOWANCE if is_house else 0.0


def _shed_exclusion(facts: LotFacts, allowance: float) -> float:
    """Estimate the floor space section 2-145(B) leaves out for small sheds."""
    # The city's building type groups garages and sheds, so only a structure
    # small enough to be a shed can qualify.
    total = sum(building.floor_area for building in facts.outbuildings
                if building.label == "garage or shed"
                and building.floor_area <= allowance)
    return total if total <= allowance else 0.0


def _eligible_outbuilding_floor_area(facts: LotFacts, outbuildings: list[Outbuilding]) -> float:
    """Estimate the exclusions in sections 2-145(A)(6) and (11) from size.

    City records put garages and sheds in the same category. Treat the
    smallest ones as sheds, and larger ones as garage candidates. Garage
    location, openings and the use of individual buildings aren't surveyed.
    """
    shed_limit = 100  # Section 7-202(C)(2)(a), total floor area across all sheds.
    garage_limit = 500 if facts.area >= 8000 else 250 if facts.area >= 2500 else 0
    shed_area = 0.0
    garages = []
    for building in outbuildings:
        if building.label != "garage or shed":
            continue
        if building.floor_area <= shed_limit:
            shed_area += building.floor_area
        else:
            garages.append(building.floor_area)
    if shed_area > shed_limit or facts.home_type not in {"single", "semi", "two_unit"}:
        shed_area = 0.0
    garage_area = garages[0] if len(garages) == 1 and garages[0] <= garage_limit else 0.0
    return shed_area + garage_area


def _check_floor_area(facts, findings, older_lot=False):
    """Check floor space against the zone's limit, or the older-lot limit when `older_lot`.

    Count the floor space in both homes and outbuildings, applying the
    outbuilding exclusions under the relevant part of section 2-145. Under
    section 2-145(A), oversized outbuildings count in full, and qualifying
    garages and sheds can be excluded up to the lot's combined allowance.
    """
    kind = facts.home_type
    usual = facts.rules.floor_area_ratio_for(kind, facts.in_historic_district)
    limit = OLDER_LOTS.floor_area_ratio if older_lot else usual
    about = " ".join(filter(None, [
        facts.rules.floor_area_note, FLOOR_AREA_MEASURED if kind in HOUSE_LIKE else None]))
    row = RuleResult("floor_area", "Floor space", NO_RULE, unit="sq ft", limit="max",
                     about=about or None)
    findings.results.append(row)
    if not limit:
        row.explanation = no_rule_explanation(
            facts.rules.label, HOME_TYPE_NAMES[kind], "floor space limit")
        return
    note = older_lot_limit_explanation(
        facts.rules.label, f"floor space up to {limit:.0%} of the lot",
        f"limit of {usual:.0%}" if usual else None) if older_lot else None
    if any(home.floor_area is None for home in facts.homes):
        row.status, row.explanation = NOT_CHECKED, NO_FLOOR_AREA
        if note:
            _add_older_lot_note(row, note)
        return
    outbuildings = facts.outbuildings
    house_allowance = (not facts.in_historic_district
                       and kind in facts.rules.house_floor_area_allowance_for)
    total = sum(building.floor_area for building in outbuildings)
    if house_allowance:
        allowance = outbuilding_allowance(facts.area)
        accessory = _eligible_outbuilding_floor_area(facts, outbuildings)
        exclusion = min(accessory, allowance)
    else:
        allowance = _shed_allowance(facts)
        exclusion = _shed_exclusion(facts, allowance)
    added = total - exclusion
    floor_area = sum(home.floor_area for home in facts.homes) + added
    ratio = floor_area / facts.area
    findings.measurements["floor_area_ratio"] = ratio
    row.status, row.measured, row.required = PASSES, floor_area, limit * facts.area
    row.buildings = _home_indexes(facts) + [building.index for building in outbuildings]
    row.status = judge(ratio, limit, FLOOR_AREA_MARGIN, "max", True)
    if row.status != PASSES:
        if facts.rules.name in TRACT_ZONES:
            _permit_could_allow(row, ("tract",))
        allows = (f"On an older lot that falls short of the {facts.rules.label}'s "
                  "minimums for new lots, floor space may be" if older_lot
                  else f"The {facts.rules.label} allows floor space")
        counting = (f", counting about {_square_feet(added)} in garages, sheds and other "
                    "outbuildings beyond what the zoning rules leave out" if added else "")
        numbers = (f"{_square_feet(floor_area)} of floor space on a {_square_feet(facts.area)} "
                   f"lot{counting}. {allows} up to {limit:.0%} of the lot "
                   f"({_square_feet(limit * facts.area)}).")
        if row.status == FAILS:
            findings.reasons.append(Reason("floor_area",
                                           f"Too much building for the lot: about {numbers}"))
        else:
            _add_close_call(findings, "floor_area", f"About {numbers}")
    found = outbuildings_explanation(
        facts.rules.label, [(building.label, building.floor_area) for building in outbuildings],
        allowance, added, house_allowance=house_allowance) if outbuildings else None
    if note or found:
        row.explanation = " ".join(filter(None, [note, found, close_explanation(row)]))


def _home_height(facts: LotFacts, home: Home) -> BuildingHeight | None:
    """A home's height as the ordinance measures it, part by part, or None when unknown.

    The height check and the yard check both use this, so a home gets the
    same height in each.
    """
    return building_height(
        home, apartment=facts.home_type == "multi",
        count_dormers=dormers_must_be_wide(
            facts.rules.name, facts.home_type, facts.in_historic_district))


def _height_slack(roof: RoofHeight | BuildingHeight) -> float:
    """The slack a home's height gets: less when the laser scan shows its roof."""
    return SCAN_HEIGHT_MARGIN if roof.measured else HEIGHT_MARGIN


def home_heights(facts: LotFacts) -> list[tuple[Home, BuildingHeight]]:
    """Each home with a known height, paired with its height as the ordinance measures it."""
    found = [(home, _home_height(facts, home)) for home in facts.homes]
    return [(home, estimate) for home, estimate in found if estimate is not None]


def _missing_home_height(facts: LotFacts, known: list[tuple[Home, BuildingHeight]]) -> bool:
    """Whether a home or a measurable part of its footprint lacks a height."""
    return len(known) < len(facts.homes) or any(
        not home.height and not home.stories and
        home.shape.difference(unary_union([part.outline for part in estimate.parts])).area >= MIN_PART_AREA
        for home, estimate in known)


@dataclass
class HeightLimit:
    """One height limit that applies to a home, and how to speak of it.

    allows: what the limit allows, for a reason ("the RC zone allows 150 ft").
    source: the limit's name, for saying which limit set the height
            ("the limit in the RC zone").
    permit_feet: the most a special permit from City Council can raise this
                 limit to, or None where no permit can.
    """

    feet: float
    allows: str
    source: str
    permit_feet: float | None = None


# A house recorded as lower than this, in feet, has a mistaken height.
MIN_HOUSE_HEIGHT = 8.0


def _note_scan_height(facts, row: RuleResult) -> None:
    """Say so when the row's result rests on a height from the laser scan.

    The row names only the garage or shed that decided it, but a lot passes
    only when all of them do, so a passing row speaks of the others too.
    """
    scanned = [building for building in facts.outbuildings
               if building.label == "garage or shed" and building.height_from_scan]
    named = [building for building in scanned if building.index in row.buildings]
    if named:
        note = ("The city has no height for this garage or shed. It measures about "
                f"{_feet(named[0].height)} to the top of its roof in a federal laser scan "
                "from December 2022.")
    elif scanned and row.status == PASSES:
        note = ("The city has no height for at least one other garage or shed on this lot, so "
                "the map measured it from a federal laser scan from December 2022.")
    else:
        return
    row.explanation = " ".join(filter(None, [row.explanation or close_explanation(row), note]))


def _check_accessory_sizes(facts, findings):
    """Compare mapped garages and sheds to their principal building (section 2-123.1)."""
    accessories = [part for part in facts.outbuildings if part.label == "garage or shed"]
    if not accessories:
        return
    home = facts.homes[0] if len(facts.homes) == 1 else None
    principal = _home_height(facts, home) if home and (home.height or home.sections or home.roof) else None
    house_too_low = principal is not None and principal.peak < MIN_HOUSE_HEIGHT
    if house_too_low:
        principal = None
    principal_area = (home.gross_floor_area if home and facts.home_type != "semi" else None)

    heights = []
    for part in accessories:
        if part.height is not None:
            outline = facts.all_buildings[part.index]
            roof = building_height(Home(outline, height=part.height))
            if roof is not None:
                heights.append((part, roof.height))

    limits = (
        ("accessory_height", "Accessory building height", "ft",
         principal.height if principal else None, heights, (HEIGHT_MARGIN, False), "height",
         "A detached garage or shed may be no taller than the principal building."),
        ("accessory_area", "Accessory building floor space", "sq ft",
         principal_area / 3 if principal_area else None,
         [(part, part.floor_area) for part in accessories],
         (FLOOR_AREA_MARGIN, True), "floor_area",
         "Each detached garage or shed may have at most one-third of the principal "
         "building's gross floor space. Gross floor space is estimated from roof "
         "outlines and story counts."),
    )
    for rule, name, unit, limit, measures, (slack, relative), kind, about in limits:
        row = RuleResult(rule, name, NOT_CHECKED, required=limit, unit=unit, limit="max", about=about)
        findings.results.append(row)
        if limit is None or not measures:
            row.explanation = ("The map could not identify a single principal building "
                               "and measure both buildings for this comparison.")
            if rule == "accessory_height" and house_too_low:
                row.explanation = ("The city's height for the house is too low to be right, so "
                                   "the map can't compare the two.")
            continue
        part, measured = max(measures, key=lambda measure: measure[1])
        row.measured, row.buildings = measured, [part.index]
        status = judge(measured, limit, slack, "max", relative)
        higher = max((reading.height for reading in principal.other_readings), default=0.0) \
            if rule == "accessory_height" else 0.0
        if status == FAILS and higher > limit and judge(measured, higher, slack, "max") != FAILS:
            # The house itself may count as taller, so this is no clear break.
            status = CLOSE
        show = _feet if unit == "ft" else _square_feet
        if status == FAILS:
            row.status = FAILS
            findings.reasons.append(Reason(
                kind, f"{name} is about {show(measured)}, above the {show(limit)} "
                "limit set by the principal building."))
        elif status == CLOSE:
            row.status = CLOSE
            _add_close_call(findings, kind, f"{name} is about {show(measured)}, a little above "
                            f"the {show(limit)} limit set by the principal building.")
        elif len(measures) == len(accessories):
            row.status = PASSES
        else:
            row.explanation = "At least one other garage or shed has no measured height."
        if rule == "accessory_height":
            _note_scan_height(facts, row)


def _map_height_limit(facts: LotFacts, home: Home) -> HeightLimit | None:
    """The height district map's limit for one home, or None where the map sets none."""
    area = facts.height_map
    if area is None or area.height is None:
        return None
    name = f"the {area.district}"
    source = f"{name}'s limit"
    if area.along_street and area.along_street in facts.lines.fronts:
        return HeightLimit(area.along_height,
                           f"{name} allows {_feet(area.along_height)} along {area.along_name}",
                           f"{source} along {area.along_name}")
    if area.retail_height and home.ground_floor_retail:
        return HeightLimit(area.retail_height,
                           f"{name} allows {_feet(area.retail_height)} for a building with "
                           "shops on its ground floor, as city records show this one has",
                           f"{source} for a building with ground floor shops")
    allows = f"{name} allows {_feet(area.height)}"
    if area.retail_height:
        allows += (f" ({_feet(area.retail_height)} only for a building with shops on its "
                   "ground floor, which city records don't show here)")
    elif area.permit_height:
        allows += (f" without a special permit; up to {_feet(area.permit_height)} would "
                   "need a special permit from City Council")
    elif area.along_street:
        allows += f" away from {area.along_name}"
    return HeightLimit(area.height, allows, source,
                       permit_feet=None if area.retail_height else area.permit_height)


def _height_limits(facts: LotFacts, home: Home, older_lot: bool,
                   roof: RoofHeight) -> list[HeightLimit]:
    """Every height limit that applies to one home: the zone's, or the older-lot limit, and the map's.

    The rule for older lots replaces the zone's own height limit. The height
    district map's limit applies on top of either, since "the lowest
    applicable height limitation shall prevail" (section 6-402).

    Where the zone allows more for a roof whose ridge runs along the street
    (RM, and houses and townhouses in CD), `roof` decides which limit
    applies: the roof of the home's tallest part, as the ordinance measures
    it, since the limit is on the height of the whole building. A flat roof,
    which has no ridge, and one whose ridge runs across the street get the
    lower limit. Any other gets the higher one, even where its ridge isn't
    clear. Its slope is weighed in `_over_limit_if_slope_stands_out`.
    """
    rules = facts.rules
    limits = []
    if older_lot:
        limits.append(HeightLimit(
            OLDER_LOTS.height,
            f"on an older lot that falls short of the {rules.label}'s minimums for new "
            f"lots, homes may be only {_feet(OLDER_LOTS.height)} tall",
            "the limit for older lots"))
    elif rules.max_height.get(facts.home_type):
        usual = rules.max_height[facts.home_type]
        higher = rules.pitched_roof_height.get(facts.home_type)
        allows = f"the {rules.label} allows {_feet(usual)}"
        across = bool(higher) and _ridge_and_streets(facts, home, roof) == ACROSS
        if higher and roof.shape != FLAT and not across:
            usual, allows = higher, (f"the {rules.label} allows {_feet(higher)} for a roof "
                                     "whose ridge runs along the street")
        elif higher:
            this_one = "this one's runs across it" if across else "this one looks flat"
            allows += (f" ({_feet(higher)} only for a roof whose ridge runs along the "
                       f"street, and {this_one})")
        limits.append(HeightLimit(usual, allows, f"the limit in the {rules.label}"))
    on_map = _map_height_limit(facts, home)
    if on_map is not None:
        limits.append(on_map)
    return limits


def _faces_known_street(facts: LotFacts, home: Home) -> bool:
    """Whether the map can tell that a home faces the street its lot is on.

    It can't when the lot doesn't touch the street in its address, when
    several homes share the lot, or when the home is the end of a row that
    runs back from the street. Such homes may face a lane or court that the
    map doesn't know as a street.
    """
    lines = facts.lines
    if not lines.fronts or not lines.faces_address_street or len(facts.homes) > 1:
        return False
    if facts.attached_neighbors is None:
        return True
    walls = [np.subtract(*np.asarray(wall.coords)[[-1, 0]]) / wall.length
             for wall in parallel_shared_walls(home.shape, facts.attached_neighbors)]
    return not any(abs(wall @ lines.front_direction) > ALONG_FRONT_DIRECTION for wall in walls)


def _ridge_and_streets(facts: LotFacts, home: Home, roof: RoofHeight) -> str | None:
    """Whether a roof's ridge runs along a street the lot faces, across them all, or None when unclear.

    It is unclear when the home may face something other than the street. A
    ridge is said to run across only when everything agrees: it is square to
    the front lot line too, since the centerline points straight at a home
    at the head of a dead end, the roof slopes down on both sides of it, and
    no other ridge about as high runs another way.
    """
    if not _faces_known_street(facts, home):
        return None
    lines = facts.lines
    centers = [angle for center in lines.centerlines.values() for angle in line_angles(center.near)]
    found = ridge_and_streets(roof.ridge, centers)
    if found != ACROSS:
        return found
    fronts = [angle for front in lines.fronts.values() for angle in line_angles(front)]
    sure = (ridge_and_streets(roof.ridge, fronts) == ACROSS
            and has_both_sides(roof.ridge_faces, facts.attached_roofs, roof.ridge)
            and not has_other_ridge(home.roof, roof.ridge_faces, roof.ridge, roof.peak))
    return ACROSS if sure else None


def _check_height(facts, findings, older_lot=False):
    """Check each home against the lowest height limit that applies to it.

    That is the zone's limit (or the older-lot limit when `older_lot`) and
    the height district map's limit, whichever is lower. The row shows the
    home that comes closest to, or goes furthest over, its limit. When a
    home's height is unknown, or a plan the map doesn't have may set a
    lower limit, a pass becomes "not checked"; a close call or a break
    stands, since what was measured already shows it.
    """
    rules, kind = facts.rules, facts.home_type
    usual = rules.max_height.get(kind)
    row = RuleResult("height", "Height", NO_RULE, unit="ft", limit="max",
                     about=HEIGHT_MEASURED)
    findings.results.append(row)
    note = older_lot_limit_explanation(
        rules.label, f"a height of up to {_feet(OLDER_LOTS.height)}",
        f"limit of {_feet(usual)}" if usual else None) if older_lot else None
    mapped = any(home.height_areas for home in facts.homes) or (
        facts.height_map is not None and facts.height_map.height is not None)
    missing_plan = bool(rules.height_set_by and "height district" not in rules.height_set_by
                        and not older_lot and not usual)
    if not (older_lot or usual or mapped):
        row.status = NOT_CHECKED if missing_plan else NO_RULE
        row.explanation = no_height_limit_explanation(rules, HOME_TYPE_NAMES[kind])
        return
    candidates = []
    known = home_heights(facts)
    for home, estimate in known:
        # Check the whole building against its zone, then each mapped portion
        # against both limits. A roof section only counts where it overlaps.
        regions = home.height_areas or [(None, facts.height_map)]
        if home.height_areas and all(shape is not None for shape, _ in regions):
            regions = [*regions, (None, None)]
        for shape, area in regions:
            relevant = (estimate.parts if shape is None else
                        [p for p in estimate.parts if p.outline.intersection(shape).area > 0])
            limits = _height_limits(replace(facts, height_map=area), home, older_lot, estimate.tallest)
            if relevant and limits:
                candidates.append((home, replace(estimate, parts=relevant), limits, area))
    if not candidates:
        row.status, row.explanation = NOT_CHECKED, NO_HEIGHT
        if note:
            _add_older_lot_note(row, note)
        return
    def result(found):
        return judge(found[1].height, min(each.feet for each in found[2]),
                     _height_slack(found[1]), "max")

    # Homes get different slack, so the one furthest over isn't always the worst.
    chosen = max(candidates, key=lambda found: (
        _STATUS_RANK[result(found)], found[1].height - min(each.feet for each in found[2]),
        found[1].height, found[3] is not None))
    other_reading = None
    if result(chosen) == PASSES:
        questions = [question for found in candidates
                     for ask in (_over_limit_if_read_otherwise, _over_limit_if_slope_stands_out)
                     if (question := ask(facts, found, older_lot))]
        if questions:
            _, other_reading, chosen = max(questions, key=lambda question: question[0])
    tallest, estimate, limits, area = chosen
    on_map = area is not None and area.height is not None
    # On a tie the earlier limit (the zone's) is named as the one that sets it.
    deciding = min(limits, key=lambda limit: limit.feet)
    height, limit = estimate.height, deciding.feet
    findings.measurements["height"] = height
    row.status, row.measured, row.required = PASSES, height, limit
    missing_height = _missing_home_height(facts, known)
    row.buildings = [i for i, outline in enumerate(facts.all_buildings)
                     if outline.equals(tallest.shape)][:1]
    shrunk = height < estimate.peak
    if shrunk:
        row.detail = f"roof peak {_feet(estimate.peak)}"
    slack = _height_slack(estimate)
    row.status = judge(height, limit, slack, "max")
    measured = (f" measured the ordinance's way (roof peak about {_feet(estimate.peak)})"
                if shrunk else "")
    if row.status == FAILS:
        findings.reasons.append(Reason(
            "height", f"Too tall: about {_feet(height)}{measured}, but {deciding.allows}."))
    if other_reading:
        row.status = CLOSE
    elif row.status == PASSES and (missing_plan or missing_height):
        row.status = NOT_CHECKED
    others = [(other.source, other.feet) for other in limits if other is not deciding]
    higher = rules.pitched_roof_height.get(kind)
    roof_rule = None
    if higher and usual and not older_lot:
        under_usual = judge(height, usual, slack, "max") if limit > usual else None
        whole_roof = next(found.tallest for home, found in known if home is tallest)
        if whole_roof.shape == "unknown":
            roof_rule = (f"The roof shape is unknown. The height limit is {_feet(usual)}, "
                         f"or {_feet(higher)} for a qualifying pitched roof.")
            if under_usual:
                # A flat roof would be held to the usual limit, so both limits are weighed.
                row.status = _verdict_under_either_limit(row.status, under_usual)
        else:
            roof_rule = pitched_roof_height_explanation(
                rules.label, usual, higher, whole_roof.shape == FLAT,
                _ridge_and_streets(facts, tallest, whole_roof), whole_roof.measured,
                height if under_usual == FAILS else None)
    if row.status in (FAILS, CLOSE) and not other_reading:
        _note_height_permit(row, candidates)
    if other_reading:
        findings.close_calls.append(Reason("height", other_reading))
    elif row.status == CLOSE:
        _add_close_call(findings, "height",
                        f"About {_feet(height)} tall{measured}; {deciding.allows}.")
    row.explanation = " ".join(filter(None, [
        note,
        "Some building heights are unknown." if missing_height else None,
        zone_height_source_explanation(rules) if on_map and not usual else None,
        height_winner_explanation(deciding.source, limit, others),
        roof_rule,
        height_map_explanation(area, facts.lines.fronts) if on_map else None,
        height_explanation(estimate),
        other_reading or close_explanation(row)]))


def _over_limit_if_read_otherwise(facts, found: tuple, older_lot: bool) -> tuple | None:
    """How far over its limit a home would be under the ordinance's other readings, or None.

    `found` is the (home, height, limits, map area) the height check weighed.
    A reading that makes the roof a flat one brings the limit for flat roofs.
    Returns how far over it is, a sentence saying so, and `found`.
    """
    home, estimate, limits, area = found
    over = []
    for reading in estimate.other_readings:
        if reading.flat:
            limits = _height_limits(replace(facts, height_map=area), home, older_lot,
                                    replace(estimate.tallest, shape=FLAT))
        limit = min(each.feet for each in limits)
        if reading.height > limit:
            over.append((reading.height - limit, other_reading_explanation(reading, limit), found))
    return max(over, key=lambda each: each[0], default=None)


def _over_limit_if_slope_stands_out(facts, found: tuple, older_lot: bool) -> tuple | None:
    """How far over the lower limit a home is when its roof's slope is unlike any neighbor's, or None.

    The higher limit is for a slope "compatible with neighboring buildings",
    which the ordinance leaves undefined, so this is never a clear break.
    Takes and returns the same as `_over_limit_if_read_otherwise`.
    """
    home, estimate, limits, area = found
    if older_lot or not facts.rules.pitched_roof_height.get(facts.home_type):
        return None
    whole = _home_height(facts, home).tallest
    around = neighbors_slope_range(whole.slope, facts.neighbor_slopes)
    limit = min(each.feet for each in _height_limits(
        replace(facts, height_map=area), home, older_lot, replace(whole, shape=FLAT)))
    if around is None or estimate.height <= limit:
        return None
    return (estimate.height - limit,
            slope_stands_out_explanation(whole.slope, around, estimate.height, limit), found)


def _note_height_permit(row: RuleResult, candidates: list) -> None:
    """Note on a failing or too-close-to-call height row whether a special permit could allow it.

    Only when every limit the homes go over is one a permit can raise. A
    failing row counts the limits a home clearly breaks; a row too close to
    call counts every limit a home is over at all. The row is within the
    permit's reach when no home goes over the most the permit can allow.
    `candidates` are the (home, height, limits, map area) the height check
    weighed.
    """
    over = [(estimate, limit) for _, estimate, limits, _ in candidates for limit in limits
            if estimate.height > limit.feet + (
                _height_slack(estimate) if row.status == FAILS else 0.0)]
    if over and all(limit.permit_feet for _, limit in over):
        _permit_could_allow(row, ("extra_height",), within=all(
            estimate.height <= limit.permit_feet + _height_slack(estimate)
            for estimate, limit in over))


@dataclass
class StreetGap:
    """How far one part of a home is from the center of one street the lot faces."""

    home: Home
    roof: RoofHeight
    street: StreetCenterline
    distance: float
    # From the part's closest wall to the center of the street.
    line: LineString

    @property
    def allowed(self) -> float:
        """The tallest this part may be at this distance."""
        return STREET_HEIGHT_RATIO * self.distance

    @property
    def over(self) -> float:
        """How far the part's height goes past what it may be, or below zero when under."""
        return self.roof.height - self.allowed


def _street_gaps(facts: LotFacts, known: list) -> tuple[list[StreetGap], list[str]]:
    """Measure every part of every home against the center of every street the lot faces.

    `known` holds each home with its height, from `home_heights`. Returns
    the measurements and the names of divided roads whose center couldn't
    be placed for at least one part.
    """
    gaps, unplaced = [], []
    for home, estimate in known:
        for roof in estimate.parts:
            for street in facts.lines.centerlines.values():
                found = street.measure(roof.outline)
                if found is None:
                    if street.label not in unplaced:
                        unplaced.append(street.label)
                    continue
                gaps.append(StreetGap(home, roof, street, *found))
    return gaps, unplaced


@dataclass
class NamedStreetGap:
    """How far one building is from a named street, against that street's section 7-1006 setback."""

    rule: object          # the NamedStreetSetback
    label: str
    building: int         # where its outline sits in LotFacts.all_buildings, or -1 if not found
    what: str             # what to call it: "the home", or "a garage or shed" and the like
    distance: float
    line: LineString

    @property
    def short(self) -> float:
        """How far short of the setback the home falls, before any margin; below zero when clear."""
        return self.rule.distance - self.distance


def _named_streets_faced(facts: LotFacts) -> dict:
    """The section 7-1006 setbacks along streets this lot faces, keyed by the street's label."""
    faced = {}
    for street, rule in facts.street_setbacks.items():
        if street not in facts.lines.fronts:
            continue
        center = facts.lines.centerlines.get(street)
        label = center.label if center else street.title()
        if rule.label_starts and not label.startswith(rule.label_starts):
            continue
        faced[label] = (street, rule)
    return faced


def _named_street_gaps(facts: LotFacts) -> tuple[list[NamedStreetGap], dict]:
    """Measure every building against every named-street setback along a street the lot faces.

    The ordinance sets a building line, so garages, sheds and other
    outbuildings count as well as homes. Returns the measurements and, keyed
    by label, the setbacks along streets that couldn't be measured (a divided
    road whose middle couldn't be placed).
    """
    lines = facts.lines
    homes = [(home.shape, "the home", next((i for i, outline in enumerate(facts.all_buildings)
                                            if outline.equals(home.shape)), -1))
             for home in facts.homes]
    outbuildings = [(facts.all_buildings[outbuilding.index],
                     ("an " if outbuilding.label[0] in "aeiou" else "a ") + outbuilding.label,
                     outbuilding.index)
                    for outbuilding in facts.outbuildings]
    gaps, unmeasured = [], {}
    for label, (street, rule) in _named_streets_faced(facts).items():
        center = lines.centerlines.get(street)
        for shape, what, index in homes + outbuildings:
            if not rule.from_centerline:
                front = front_for_yard(lines, street)
                gaps.append(NamedStreetGap(rule, label, index, what, front.distance(shape),
                                           shapely.shortest_line(shape, front)))
                continue
            found = center.measure(shape) if center else None
            if found is None:
                unmeasured[label] = rule
                continue
            gaps.append(NamedStreetGap(rule, label, index, what, *found))
    return gaps, unmeasured


def _check_named_street_setbacks(facts, findings):
    """Check the extra setbacks along a few named streets (section 7-1006).

    Along stretches of Mount Vernon Avenue, Duke Street, King Street, Seminary
    Road, Beauregard Street and South Pickett Street, buildings must stand a
    set distance back: from the street's centerline, or on Mount Vernon Avenue
    from the front lot line. This holds in every zone, even where the zone
    asks no front yard, unless an approved district plan explicitly waives it.
    Only lots on one of those stretches get a row. The building closest to
    failing sets it, outbuildings included. When one of the streets couldn't
    be measured, a pass becomes "not checked", since that street might fail.
    """
    if not facts.rules.named_street_setbacks or not facts.street_setbacks:
        return
    gaps, unmeasured = _named_street_gaps(facts)
    if not gaps and not unmeasured:
        return
    if not gaps:
        label, rule = next(iter(unmeasured.items()))
        findings.results.append(RuleResult(
            "yard:street", f"Setback from {label}", NOT_CHECKED, unit="ft",
            about=named_street_setback_about(label, rule.stretch, rule.section),
            explanation=unplaced_divided_explanation(list(unmeasured))))
        return
    worst = max(gaps, key=lambda gap: gap.short)
    rule = worst.rule
    if rule.from_centerline:
        status = judge(worst.distance, rule.distance, CENTERLINE_MARGIN, "min")
    else:
        status = judge(worst.distance, rule.distance, DISTANCE_MARGIN, "min")
    row = RuleResult(
        "yard:street", f"Setback from {worst.label}", status,
        measured=worst.distance, required=rule.distance, unit="ft", detail="needs",
        about=named_street_setback_about(worst.label, rule.stretch, rule.section),
        shapes={"gap": worst.line})
    row.buildings = [worst.building] if worst.building >= 0 else []
    if status == FAILS:
        findings.reasons.append(Reason("yards", named_street_setback_reason(
            worst.label, worst.distance, rule.distance, rule.from_centerline,
            rule.stretch, rule.section, worst.what)))
    elif status == CLOSE:
        _add_close_call(findings, "yards", named_street_setback_reason(
            worst.label, worst.distance, rule.distance, rule.from_centerline,
            rule.stretch, rule.section, worst.what, close=True))
    elif unmeasured:
        row.status = NOT_CHECKED
    row.explanation = " ".join(filter(None, [
        named_street_setback_explanation(worst.label, worst.distance, rule.distance,
                                         rule.from_centerline, worst.what),
        unplaced_divided_explanation(list(unmeasured)) if unmeasured else None,
        close_explanation(row)]))
    findings.results.append(row)


def _check_height_near_street(facts, findings):
    """Check that no part of a home is more than twice as tall as its distance to the street's center.

    Every height district holds a building to this (section 6-403(A),
    "relationship of height to setback"). Each part of each home is judged
    at its own height, measured the ordinance's way, so an upper floor that
    steps back passes on its own. It is measured against every street the
    lot faces, not just its main one. The row shows the part that comes
    closest to, or goes furthest over, what it may be. When a home's height
    is unknown or a street's center couldn't be placed, a pass becomes "not
    checked"; a close call or a break stands.
    """
    row = RuleResult("height_near_street", "Height near the street", NOT_CHECKED, unit="ft",
                     limit="max", about=HEIGHT_NEAR_STREET_ABOUT)
    findings.results.append(row)
    if facts.rules.height_near_street_waived:
        row.status = NOT_REQUIRED
        row.explanation = height_near_street_waived_explanation(facts.rules.label)
        return
    if not facts.lines.centerlines:
        row.explanation = NO_STREET
        return
    known = home_heights(facts)
    if not known:
        row.explanation = NO_HEIGHT
        return
    gaps, unplaced = _street_gaps(facts, known)
    unplaced_note = unplaced_divided_explanation(unplaced) if unplaced else None
    if not gaps:
        row.explanation = unplaced_note
        return
    worst = max(gaps, key=lambda gap: (gap.over, gap.roof.height))
    several = len({id(gap.roof) for gap in gaps}) > 1
    slack = STREET_HEIGHT_RATIO * CENTERLINE_MARGIN
    question = None
    if judge(worst.roof.height, worst.allowed, slack, "max") == PASSES:
        over = [(reading.height - gap.allowed, reading, gap) for gap in gaps
                for reading in gap.roof.other_readings if reading.height > gap.allowed]
        if over:
            _, question, worst = max(over, key=lambda found: found[0])
    label = worst.street.label
    row.status, row.measured, row.required = PASSES, worst.roof.height, worst.allowed
    row.detail = f"{_feet(worst.distance)} from the center of {label}"
    row.shapes = {"gap": worst.line, "part": worst.roof.outline}
    row.buildings = [i for i, outline in enumerate(facts.all_buildings)
                     if outline.equals(worst.home.shape)][:1]
    row.status = judge(worst.roof.height, worst.allowed, slack, "max")
    which = (f"the part of the home about {_feet(worst.roof.height)} tall is" if several
             else f"the home, about {_feet(worst.roof.height)} tall, is")
    where = (f"{which} about {_feet(worst.distance)} from the center of {label}; at most "
             f"{_feet(worst.allowed)} is allowed there.")
    if row.status == FAILS:
        findings.reasons.append(Reason("height", f"Too tall this close to the street: {where}"))
    missing_height = _missing_home_height(facts, known)
    why_close = None
    if question:
        row.status, row.measured = CLOSE, question.height
        why_close = other_reading_explanation(question, worst.allowed)
        findings.close_calls.append(Reason("height", f"Height near {label}: {why_close}"))
    elif row.status == PASSES and (unplaced or missing_height):
        row.status = NOT_CHECKED
    elif row.status == CLOSE:
        _add_close_call(findings, "height", where[0].upper() + where[1:])
    row.explanation = " ".join(filter(None, [
        "Some building heights are unknown." if missing_height else None,
        height_near_street_explanation(worst.roof, worst.distance, worst.allowed, label,
                                       worst.street.far is not None, several),
        unplaced_note,
        why_close or close_explanation(row)]))


def _check_height_at_rear(facts: LotFacts, findings: Findings) -> None:
    """Check the KR sloping plane above a rear boundary shared with a home lot."""
    row = RuleResult(
        "height_at_rear", "Height next to rear neighbors", NOT_CHECKED, unit="ft", limit="max",
        about=("When a new development needs a site plan, section 6-705(E)(1) starts "
               "the height limit at 5 ft along the rear lot line shared with residential "
               "use. The limit rises 1 ft for every 1.5 ft away from that line."))
    findings.results.append(row)
    if facts.units < 3:
        row.explanation = ("The map checks this site-plan rule when city records show "
                           "at least three homes on the lot.")
        return
    if facts.lines.front_line is None:
        row.explanation = NO_STREET
        return
    if facts.residential_abutters is None:
        row.status = NOT_REQUIRED
        row.explanation = "The city's parcel map shows no abutting residential lots."
        return
    shape = unary_union([home.shape for home in facts.homes])
    gaps, shared = _yard_gaps(facts, Home(shape))
    rear = gaps.get("rear")
    lines = [*(rear.lines if rear else []), *shared.get("rear", [])]
    line = unary_union(lines).intersection(facts.residential_abutters)
    if not line.length:
        row.status = NOT_REQUIRED
        row.explanation = "The city's parcel map shows no rear lot line shared with a residential lot."
        return
    # The sloping plane applies to the building envelope, including the peak of
    # a pitched roof. Use the peak of each part as its height: the laser scan's
    # where its reading is clear, and otherwise the 3D layer's.
    candidates = []
    incomplete = False
    for home in facts.homes:
        parts = [(outline.intersection(home.shape), peak) for outline, peak in home.sections]
        slack = HEIGHT_MARGIN
        if home.roof:
            estimate = _home_height(facts, home)
            parts = [(part.outline, part.peak) for part in estimate.parts]
            slack = _height_slack(estimate)
        parts = [(outline, peak) for outline, peak in parts
                 if outline.area >= MIN_PART_AREA and peak > 0]
        if home.shape.difference(unary_union([outline for outline, _ in parts])).area >= MIN_PART_AREA:
            incomplete = True
        for outline, peak in parts:
            distance = outline.distance(line)
            limit = 5 + distance / 1.5
            candidates.append((peak - limit, peak, limit, distance, outline, home, slack))
    if not candidates:
        row.explanation = NO_HEIGHT
        return
    _, peak, limit, distance, outline, home, slack = max(candidates, key=lambda part: part[0])
    row.measured, row.required = peak, limit
    row.detail = f"{_feet(distance)} from the shared rear lot line"
    row.shapes = {"gap": LineString(nearest_points(outline, line)), "part": outline}
    row.buildings = [i for i, building in enumerate(facts.all_buildings)
                     if building.equals(home.shape)][:1]
    row.explanation = (
        f"The roof part closest to or furthest over its height limit was about {_feet(peak)} "
        f"tall and {_feet(distance)} from the shared rear lot line. "
        f"The sloping limit there is {_feet(limit)}.")
    if incomplete:
        row.explanation += " The city has no roof height for some parts of the home."
    status = judge(peak, limit, slack, "max")
    if status == FAILS:
        row.status = FAILS
        findings.reasons.append(Reason("height", (
            f"Too tall near a residential rear lot line: a roof part about {_feet(distance)} "
            f"from the line is {_feet(peak)} tall, where the height limit is {_feet(limit)}.")))
    elif status == CLOSE or not incomplete:
        row.status = status
        if status == CLOSE:
            _add_close_call(findings, "height", (
                f"A roof part about {_feet(distance)} from the residential rear lot line is "
                f"{_feet(peak)} tall, where the height limit is {_feet(limit)}."))
            row.explanation += f" {close_explanation(row)}"


def _polygons(shape):
    """Keep only the areas in a shape, dropping stray lines and points."""
    parts = [part for part in shapely.get_parts(shape)
             if part.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else shapely.Polygon()


def open_and_usable_area(facts: LotFacts, covered) -> tuple[float, float]:
    """Measure the lot's open and usable space, in sq ft.

    The ordinance counts only land at ground level that is at least 8 ft
    wide and long and isn't used for buildings, roads, alleys, driveways or
    parking. We take the land left over once buildings and paving are
    removed, then shrink it by half that width and grow it back. Any piece
    narrower than 8 ft vanishes in the shrinking and doesn't come back.

    Returns the open land's area and, for zones that let some parking
    count (RD), the area of parking counted on top of it, up to the zone's cap.
    """
    rules = facts.rules
    # Snapping to a hundredth of a foot keeps the city's slightly
    # mismatched outlines from tripping up the shape arithmetic.
    open_land = shapely.difference(_polygons(facts.shape), _polygons(covered),
                                   grid_size=OVERLAY_GRID)
    if facts.paved is not None:
        open_land = shapely.difference(open_land, _polygons(facts.paved),
                                       grid_size=OVERLAY_GRID)
    stalls = []
    if facts.parking_spaces:
        stalls = [s.intersection(facts.shape).difference(covered) for s in facts.parking_spaces]
        stalls = [s for s in stalls if s.area > 0]
        open_land = open_land.difference(unary_union(stalls))
    open_land = _polygons(open_land)
    # Leave a sliver for a strip exactly eight feet wide. At this grid
    # precision the next narrower representable strip still disappears.
    radius = (MIN_OPEN_WIDTH - OVERLAY_GRID / 2) / 2
    opened = (open_land.buffer(-radius, join_style="mitre")
              .buffer(radius, join_style="mitre"))
    usable = shapely.intersection(opened, open_land, grid_size=OVERLAY_GRID)
    credit = 0.0
    if facts.home_type in rules.parking_space_credit_for:
        if len(stalls) >= 2:
            credit = max(s.area for s in stalls)
    if rules.parking_counted_as_open and facts.parking is not None:
        need = (rules.min_open_space or 0.0) * facts.shape.area
        credit = min(rules.parking_counted_as_open * facts.parking.area,
                     rules.parking_open_space_cap * need)
    return usable.area, credit


def _check_open_space(facts, findings):
    rules, kind = facts.rules, facts.home_type
    open_row = RuleResult("open_space", "Open space", NO_RULE, unit="share",
                          about=open_space_about(rules.open_space_note, kind))
    cover_row = RuleResult("coverage", "Land covered by buildings", NO_RULE,
                           unit="share", limit="max")
    row = cover_row if rules.max_coverage else open_row
    if note := rules.open_space_unchecked.get(kind):
        open_row.status, open_row.required = NOT_CHECKED, rules.min_open_space
        open_row.explanation = note
        findings.results.append(open_row)
        return
    if (rules.open_space_applies_to and kind not in rules.open_space_applies_to) or (
            not rules.min_open_space and not rules.max_coverage):
        row = cover_row
        row.explanation = no_rule_explanation(
            rules.label, HOME_TYPE_NAMES[kind], "open space or coverage limit")
        findings.results.append(row)
        return
    if not facts.all_buildings:
        findings.results.append(row)
        row.status, row.explanation = NOT_CHECKED, NO_OUTLINES
        return
    covered = unary_union(facts.all_buildings).intersection(facts.shape)
    share = covered.area / facts.shape.area
    findings.measurements["coverage"] = share
    coverage_status = (judge(share, rules.max_coverage, COVERAGE_MARGIN, "max")
                       if rules.max_coverage else PASSES)
    # A floor in sq ft is turned into a share of this lot, so one number and
    # one margin cover both parts of the rule.
    need_open = max(rules.min_open_space or 0.0,
                    rules.min_open_space_area / facts.shape.area)
    open_area = open_share = None
    credit = 0.0
    if rules.min_open_space:
        open_area, credit = open_and_usable_area(facts, covered)
        open_share = (open_area + credit) / facts.shape.area
        findings.measurements["open_space"] = open_share
    open_status = (judge(open_share, need_open, COVERAGE_MARGIN, "min")
                   if need_open > 0 else PASSES)
    too_much = coverage_status == FAILS
    too_little = not too_much and open_status == FAILS
    if too_little:
        row = open_row
    elif too_much or coverage_status == CLOSE:
        row = cover_row
    elif open_status == CLOSE:
        row = open_row
    if row is cover_row:
        row.measured, row.required = share, rules.max_coverage
    else:
        row.measured, row.required, row.limit = open_share, need_open, "min"
    row.status = (FAILS if (too_much or too_little)
                  else coverage_status if row is cover_row else open_status)
    row.buildings = list(range(len(facts.all_buildings)))
    findings.results.append(row)
    stall_credit = kind in rules.parking_space_credit_for
    if credit and stall_credit:
        row.explanation = f"One parking space counts, adding {_square_feet(credit)} of open space."
    if too_little and stall_credit and facts.parking_spaces is None and facts.parking is not None:
        possible_credit = facts.parking.difference(covered).area
        if (open_area + possible_credit) / facts.shape.area + COVERAGE_MARGIN >= need_open:
            row.status = NOT_CHECKED
            row.explanation = ("The paving map does not distinguish individual stalls. "
                               "One space can count if the lot provides at least two.")

    def finding(coverage: bool, failing: bool) -> str:
        """The reason, or the close call, for coverage or for open space."""
        if coverage:
            return (f"Buildings cover too much of the lot: about {share:.0%}, but "
                    f"the {rules.label} allows {rules.max_coverage:.0%}." if failing else
                    f"Buildings cover about {share:.0%} of the lot; the {rules.label} allows "
                    f"{rules.max_coverage:.0%}.")
        counted = ""
        if need_open > (rules.min_open_space or 0.0):
            left = f"{open_area:,.0f} sq ft of the lot is left open {OPEN_SPACE_LEFT_OUT}"
            needed = f"the {rules.label} requires at least {rules.min_open_space_area:,.0f} sq ft."
        else:
            left = f"{open_share:.0%} of the lot is left open {OPEN_SPACE_LEFT_OUT}"
            needed = f"{need_open:.0%} must be left open."
            if credit:
                counted = (f" That counts {credit:,.0f} sq ft of parking, as the "
                           f"{rules.label} allows.")
        return (f"Not enough open space: only about {left}, but {needed}" if failing
                else f"About {left}; {needed}") + counted

    if row.status == FAILS:
        findings.reasons.append(Reason("open_space", finding(row is cover_row, True)))
    elif row.status == CLOSE:
        _add_close_call(findings, "open_space", finding(row is cover_row, False))
        row.explanation = " ".join(filter(None, [row.explanation, close_explanation(row)]))
    # Only one of the two measures gets a row, so the other's close call is added here.
    if (open_status if row is cover_row else coverage_status) == CLOSE:
        _add_close_call(findings, "open_space", finding(row is not cover_row, False))
