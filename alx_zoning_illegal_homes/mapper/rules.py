"""Alexandria, VA's zoning rules for homes, written as data.

Numbers come from the Zoning Ordinance as amended through Ordinance 5655
(November 14, 2026): Article III for the residential zones, and Articles IV
and V for homes in commercial, office and waterfront zones. Distances are in feet
and areas in square feet.

Home types used throughout:
    single     a detached house with one home in it
    semi       one half of a twin house, sitting on its own lot
    two_unit   a whole two-unit house (both halves of a twin) on one lot
    townhouse  one of a row of three or more attached homes
    multi      a building with three or more homes (apartments, condos)

The ordinance's "two-unit dwelling" covers both a twin (two homes side by
side, sharing a wall) and a duplex (one home above the other). Where the
two get different street frontage, a whole two-unit house on one lot uses
the rule for a whole twin: the map finds these houses as two attached
outlines side by side, which a stacked duplex would not show.

Every zone below was compared with its section of the ordinance. Rules the
map could measure are here; these kinds are left out on purpose, in every
zone that has them:

- Threshold height (how high the front door sits above the ground). The
  map has no data on it.
- Gross density, homes per acre across a whole development. It is
  measured over a site plan's land, streets and common areas included,
  which the parcel map can't rebuild. Each zone's lot size per home asks
  about the same of a single lot.
- Site-specific relief from the planning commission, City Council, the board
  of architectural review or the board of zoning appeals. For example, the
  latter can grant a special exception under section 11-1302(D) for a taller
  house in some residential zones. The map generally applies the limit that
  applies without an approval. An RB front yard in a historic district is
  left unchecked when its setback could have been approved by the board of
  architectural review. Site plans can change certain minimums under section
  11-416. Cluster approvals can also change yard and lot requirements and
  count common open space under sections 11-603 and 11-604.
- Rules for shops, offices and other non-home uses, and site plan rules
  for a whole new development (parking, landscaping, building form).

Rules left out of only one zone are noted beside that zone.
"""
from dataclasses import dataclass, field, replace


ALL_TYPES = frozenset({"single", "semi", "two_unit", "townhouse", "multi"})
HOUSE_LIKE = ("single", "semi", "two_unit", "townhouse")
# The townhouse rule (section 7-1600): at most this many townhouses in one
# building, and no special permit may allow a building longer than this.
MAX_TOWNHOUSES_IN_ROW = 8
MAX_TOWNHOUSE_ROW_LENGTH = 212.0
# How much floor space in garages, sheds and backyard cottages the house
# zones' way of counting floor space leaves out, by lot size: (smallest lot
# area, allowance), largest lots first.
OUTBUILDING_ALLOWANCES = ((8000, 600), (2500, 350), (0, 100))


def outbuilding_allowance(lot_area: float) -> float:
    """The floor space in garages, sheds and backyard cottages left out on a lot this size."""
    return next(allowance for smallest, allowance in OUTBUILDING_ALLOWANCES
                if lot_area >= smallest)


@dataclass(frozen=True)
class Yard:
    """A required yard: a fixed minimum plus a share of the building height.

    The ordinance writes the height share as a "setback ratio". A ratio of
    1:2 means one foot of yard for every two feet of height, so
    per_foot_of_height is 0.5.
    """

    minimum: float
    per_foot_of_height: float = 0.0

    def required(self, height: float) -> float:
        """The yard depth needed for a building of the given height."""
        return max(self.minimum, self.per_foot_of_height * height)


@dataclass(frozen=True)
class OlderHomeAllowance:
    """A zone's own exception that allows a kind of home it otherwise bars, if old enough.

    A few zones say that a kind of home they don't normally allow is fine
    when it was there before some date. City records give only the year a
    home was built, so a home counts when that year is before `before_year`.
    A home built in that year itself can't be told apart, so it doesn't count.

    rule:        the exception in plain words, shown on the home type row.
    before:      the cutoff date as the ordinance writes it.
    unconfirmed: what else the exception asks that the map can't confirm.
    older_rules: True when the zone also lets these homes be rebuilt under
                 the limits in force when they were built, which the map
                 doesn't have.
    """

    before_year: int
    before: str
    rule: str
    unconfirmed: str = ""
    older_rules: bool = False


# The RB zone's exception for older apartment land (section 3-707(A)).
_RB_OLDER_APARTMENTS = OlderHomeAllowance(
    before_year=1978,
    before="March 28, 1978",
    rule=("The RB zone lets land that was zoned RB by February 27, 1973 be used "
          "for apartment buildings if it had apartment buildings on it before "
          "March 28, 1978."),
    unconfirmed=("Section 3-707(A) also covers qualifying land in an urban "
                 "renewal project established before February 22, 1973, or "
                 "with a site plan submitted before March 28, 1978 and an "
                 "approved special use permit. The map cannot verify that a lot was "
                 "zoned RB by 1973, urban renewal boundaries or these approvals."),
)


def _older_houses(zone: str) -> dict:
    """The RC and RCX zones' exception for older houses and twin houses.

    Both zones (sections 3-807(A) and 3-907(A)) say detached and two-unit
    houses "developed prior to June 24, 1992 shall be deemed to be in
    compliance with this ordinance", and may be rebuilt under the limits
    they were built under.
    """
    allowance = OlderHomeAllowance(
        before_year=1992,
        before="June 24, 1992",
        rule=(f"The {zone} zone says detached houses and two-unit houses built before "
              "June 24, 1992 are \"deemed to be in compliance\" with the zoning "
              "rules, and lets them be rebuilt under the limits they were built under."),
        older_rules=True,
    )
    return {"single": allowance, "semi": allowance, "two_unit": allowance}


@dataclass(frozen=True)
class SubstandardLotRule:
    """The rule for undersized lots in the low-density house zones (section 12-400).

    Ordinance 5655 (November 14, 2026) rewrote it. Section 12-401 calls a lot
    in R-20, R-12, R-8, R-5 or R-2-5 "substandard" when it has less lot size,
    width or frontage than its zone requires and was recorded before the
    requirement changed. Section 12-402 lets such a lot hold a home that
    meets the zone's other rules, without a special permit, if either:

    (A) it has at least `share_of_minimum` (90%) of the required lot size,
        width and frontage, or
    (B) it has at least the lot size, width and frontage of
        `share_of_block_face` (50%) of the developed lots on its contextual
        block face, counting only lots in the same zone.

    Any other substandard lot needs a special use permit from City Council
    to hold a new home. Part (C) also lets an existing house be enlarged or
    replaced by one up to a third bigger and no taller, but that is about
    keeping an existing home, not building one new, so the map leaves it out.

    The map can't tell when a lot was recorded, so it takes every lot as
    recorded before its zone's current minimums. Nor can it tell the few lots
    created through exceptions that section 12-401(B) leaves out.
    """

    zones: frozenset
    share_of_minimum: float
    share_of_block_face: float


def dormers_must_be_wide(zone: str, home_type: str, historic: bool) -> bool:
    """Whether dormers count toward height only when wider than 30% of the roof (section 2-154(D)).

    That holds in R-20 through R-2-5, and for one- and two-unit homes in RA
    and RB outside the historic districts. For other homes the section can
    be read as counting any dormer.
    """
    if zone in SUBSTANDARD_LOTS.zones:
        return True
    return zone in {"RA", "RB"} and home_type in {"single", "semi", "two_unit"} and not historic


SUBSTANDARD_LOTS = SubstandardLotRule(
    zones=frozenset({"R-20", "R-12", "R-8", "R-5", "R-2-5"}),
    share_of_minimum=0.90,
    share_of_block_face=0.50,
)


@dataclass(frozen=True)
class AuxiliaryDwellingRule:
    """Nonresidential bulk limits for a commercial building with auxiliary dwellings."""

    max_units: int
    floor_area_ratio: float
    # An inclusive lot-area ceiling and the FAR below it, where the zone sets one.
    small_lot_far: tuple[float, float] | None = None
    mount_vernon_max_units: int | None = None

    def far_for(self, lot_area: float) -> float:
        """The nonresidential FAR, including a separate small-lot limit."""
        if self.small_lot_far is not None:
            ceiling, limit = self.small_lot_far
            if lot_area <= ceiling:
                return limit
        return self.floor_area_ratio


@dataclass(frozen=True)
class ZoneRules:
    """Everything we check for one zone. Dicts are keyed by home type."""

    name: str
    allowed: frozenset
    # Home types the zone allows only when built before a date, keyed by
    # home type, each an OlderHomeAllowance.
    allowed_if_built_before: dict = field(default_factory=dict)
    # Home types that need a special permit from City Council on lots within
    # 1,000 ft of the centerline of Eisenhower Avenue.
    special_permit_near_eisenhower: frozenset = frozenset()
    # Homes near Eisenhower Avenue old enough to need no special permit
    # (OCH only), as an OlderHomeAllowance.
    eisenhower_older_homes: OlderHomeAllowance | None = None
    # Why a residential use that fails the home type rule is restricted.
    home_type_restriction_note: str = ""
    # How messages refer to these rules, after the word "the".
    described_as: str = ""
    # Units in a commercial building checked under the nonresidential bulk rules.
    auxiliary_dwellings: AuxiliaryDwellingRule | None = None
    # Use restrictions the home-type row can explain but the map cannot measure.
    home_type_note: str = ""
    # Largest apartment building allowed, counted in homes. None = no cap.
    max_multi_units: int | None = None
    # Minimum lot area. For these home types, the area is per home.
    lot_area: dict = field(default_factory=dict)
    # Minimum land per townhouse for the whole development, where applicable.
    townhouse_development_area_per_home: float | None = None
    lot_area_per_home_for: frozenset = frozenset({"townhouse"})
    # Corner and end lot tables override the base table type by type. A type
    # they leave out uses the base table; None there sets no minimum.
    corner_lot_area: dict[str, float | None] = field(default_factory=dict)
    lot_width: dict = field(default_factory=dict)
    corner_lot_width: dict[str, float | None] = field(default_factory=dict)
    end_lot_width: dict[str, float | None] = field(default_factory=dict)
    frontage: dict = field(default_factory=dict)
    # Most zones give a townhouse lot the same minimum at the front lot line
    # (frontage) as at the building line (width), including the larger end
    # and corner lot numbers. False where the zone sets width only (RT).
    townhouse_frontage_matches_width: bool = True
    # Lower frontage allowed on curving streets (R-20 and R-12 only).
    curved_frontage: dict = field(default_factory=dict)
    # Lot width is measured this far back from the street.
    width_measured_at: float | dict[str, float] = 0.0
    side_yard: dict = field(default_factory=dict)
    # Whether each half of a twin house may sit on a lot of its own, with
    # the lot line running along the shared wall. Where it may not (R-20
    # through R-5), that lot line leaves the half with no side yard there.
    split_twin_lots_allowed: bool = True
    # Some zone sections require townhouse side yards only on interior end lots.
    townhouse_side_yard_on_interior_ends_only: bool = False
    # Exact widths at or below this are also exempt, where the ordinance says wider than.
    townhouse_side_yard_exempt_through_width: float | None = None
    # One rear yard rule for the zone, or a dict keyed by home type.
    rear_yard: Yard | dict | None = None
    # The RM zone's corner lot rule: both street sides are front yards, and
    # on a townhouse lot at the end of a row "the remaining yard" must meet
    # the rear yard rule. Elsewhere a corner lot has no rear yard at all.
    corner_townhouse_rear_yard: bool = False
    # Fixed front yard. None where the rule depends on neighboring homes.
    front_yard: float | None = None
    # Where the front yard is set by the "contextual block face" (the
    # neighboring buildings along the same street, see block_faces.py): the
    # most it can ask. The front yard must fall within the range of the
    # neighbors' front yards, but once the shallowest of them is deeper than
    # this, a home needs only this much.
    contextual_front_yard: float | None = None
    # In house zones, a neighbor's roof drawn on or across its front
    # lot line is too uncertain to set the contextual range.
    screen_touching_front_neighbors: bool = False
    # The RM and CD zones' rule: the front wall sits at the front lot line,
    # unless most other buildings on the same side of the block stand
    # further back, and then at their average distance from it.
    front_yard_by_block_average: bool = False
    # The RB zone's rule in the historic districts: the front wall sits at the
    # front lot line, or on another line the board of architectural review approves.
    front_at_lot_line_unless_approved: bool = False
    # Home types the zone asks no front yard of at all, apart from the extra
    # setbacks along a few named streets (section 7-1006).
    no_front_yard_for: frozenset = frozenset()
    no_front_yard_note: str = ""
    # Zones where side yards depend only on lot width (RM, historic RB).
    side_yards_by_lot_width: bool = False
    # Lots narrower than this need no side yards.
    no_side_yard_below_width: float = 0.0
    # One limit for the zone, or a dict keyed by home type.
    max_floor_area_ratio: float | dict | None = None
    # Looser floor area limit inside the historic districts, by home type.
    historic_floor_area_ratio: dict = field(default_factory=dict)
    # Shown on the floor space row's name, where the zone's limit needs explaining.
    floor_area_note: str = ""
    # Home types eligible for the section 2-145(A) allowance for garages,
    # sheds and backyard cottages, based on lot size. Outside the historic
    # districts, that definition applies in R-20 through R-2-5 and to houses
    # and two-unit houses in RA and RB. Other homes use section 2-145(B).
    house_floor_area_allowance_for: frozenset = frozenset()
    max_height: dict = field(default_factory=dict)
    # A higher height limit, by home type, for a home whose roof's ridge line
    # runs parallel to the street and whose roof slope is compatible with
    # neighboring buildings (RM, and houses and townhouses in CD).
    pitched_roof_height: dict = field(default_factory=dict)
    # Where the zone sends you for its height limit instead of setting one,
    # e.g. "the Old Town North Small Area Plan".
    height_set_by: str = ""
    # True where these rules set aside the height districts' rule tying a
    # building's height to its distance from the middle of the street
    # (section 6-403(A)), as some planned districts' approvals do.
    height_near_street_waived: bool = False
    # Section 6-705(E)(1) shapes new buildings beside a residential rear lot.
    residential_rear_stepback: bool = False
    # Share of the lot that must stay open (0.35 = 35%).
    min_open_space: float | None = None
    # Home types whose lot may count one parking space as open space when it
    # provides at least two (RM and CD).
    parking_space_credit_for: frozenset = frozenset()
    # Least open space in sq ft, however small the lot (RM only).
    min_open_space_area: float = 0.0
    # Shown on the open space row's name, where the zone's rule needs explaining.
    open_space_note: str = ""
    # Share of the land used for parking that may count as open space, and
    # the most of the required open space that parking may make up (RD only).
    parking_counted_as_open: float = 0.0
    parking_open_space_cap: float = 0.0
    # Largest share of the lot that buildings may cover.
    max_coverage: float | None = None
    # Home types the open space rule applies to. Empty means all.
    open_space_applies_to: frozenset = frozenset()
    # A requirement whose inputs are unknown, keyed by the affected home types.
    open_space_unchecked: dict[str, str] = field(default_factory=dict)
    undersized_lot_note: str = ""
    # What the townhouse rule (section 7-1600) allows a row of more than
    # eight townhouses in one building: "permit" where City Council may allow
    # it with a special permit, "never" where it may not (RA, RB, RM, RS, RT,
    # CD and CL), and "plan" under a planned district's approved plan, which
    # sets how homes are grouped there.
    long_townhouse_rows: str = "permit"
    # Whether the extra setbacks along a few named streets (section 7-1006)
    # apply. They do in every zone; a planned district's approved plan, whose
    # site plans fix where buildings go, sets them aside.
    named_street_setbacks: bool = True

    @property
    def label(self) -> str:
        """What to call these rules in a sentence, after "the"."""
        return self.described_as or f"{self.name} zone"

    def lot_area_for(self, home_type: str, position: str) -> float | None:
        """The minimum lot area for a home type at a lot position, or None."""
        table = (self.corner_lot_area if position == "corner" else None) or {}
        return table[home_type] if home_type in table else self.lot_area.get(home_type)

    def lot_width_for(self, home_type: str, position: str) -> float | None:
        """The minimum lot width for a home type at a lot position, or None."""
        table = {"corner": self.corner_lot_width, "end": self.end_lot_width}.get(position) or {}
        return table[home_type] if home_type in table else self.lot_width.get(home_type)

    def width_depth_for(self, home_type: str) -> float:
        if isinstance(self.width_measured_at, dict):
            return self.width_measured_at.get(home_type, 0)
        return self.width_measured_at

    def rear_yard_for(self, home_type: str) -> Yard | None:
        """The rear yard rule for a home type."""
        if isinstance(self.rear_yard, dict):
            return self.rear_yard.get(home_type)
        return self.rear_yard

    def floor_area_ratio_for(self, home_type: str, historic: bool) -> float | None:
        """The floor area limit for a home type, as a share of lot area."""
        if historic and home_type in self.historic_floor_area_ratio:
            return self.historic_floor_area_ratio[home_type]
        if isinstance(self.max_floor_area_ratio, dict):
            return self.max_floor_area_ratio.get(home_type)
        return self.max_floor_area_ratio


def _low_density(name, *, lot_area, corner_lot_area, lot_width, corner_lot_width,
                 frontage, width_measured_at, side_yard_minimum, rear_yard_minimum,
                 side_yard_ratio, floor_area_ratio, contextual_front_yard,
                 curved_frontage=None, twin_lot_rules=None):
    """Build rules for the five house zones (R-20 through R-2-5).

    These zones allow a detached house, a two-home building, or a building
    with up to four homes. Each building needs its own full-size lot, except
    in R-2-5 where each half of a twin house may have its own smaller lot.
    `twin_lot_rules` holds R-2-5's own numbers for twin houses, keyed like the tables;
    the other four zones, which pass none, keep a twin house whole on one lot.
    """
    types = ("single", "semi", "two_unit", "multi")
    twin_lot_rules = twin_lot_rules or {}
    return ZoneRules(
        name=name,
        allowed=frozenset(types),
        max_multi_units=4,
        lot_area=dict.fromkeys(types, lot_area) | twin_lot_rules.get("area", {}),
        corner_lot_area=dict.fromkeys(types, corner_lot_area)
        | twin_lot_rules.get("corner_area", {}),
        lot_width=dict.fromkeys(types, lot_width) | twin_lot_rules.get("width", {}),
        corner_lot_width=dict.fromkeys(types, corner_lot_width)
        | twin_lot_rules.get("width", {}),
        frontage={t: frontage for t in types} | twin_lot_rules.get("frontage", {}),
        curved_frontage=dict.fromkeys(types, curved_frontage) if curved_frontage else {},
        width_measured_at=width_measured_at,
        contextual_front_yard=contextual_front_yard,
        screen_touching_front_neighbors=True,
        side_yard={t: Yard(side_yard_minimum, side_yard_ratio) for t in types},
        split_twin_lots_allowed=bool(twin_lot_rules),
        rear_yard=Yard(rear_yard_minimum, 1.0),
        max_floor_area_ratio=floor_area_ratio,
        house_floor_area_allowance_for=ALL_TYPES,
        max_height={t: 30 for t in types},
    )


# Detached houses and two-unit houses (both halves of a twin, on one lot or two).
_HOUSES = frozenset({"single", "semi", "two_unit"})

_TOWNHOUSE_WIDTHS = {
    "lot_width": {"townhouse": 18},
    "end_lot_width": {"townhouse": 26},
    "corner_lot_width": {"townhouse": 38},
    "frontage": {"townhouse": 18},
}


def _townhouse_widths_with(other_widths: dict, *, corner=38) -> dict:
    """Give every lot position its own complete width table."""
    return {
        "lot_width": other_widths | {"townhouse": 18},
        "end_lot_width": other_widths | {"townhouse": 26},
        "corner_lot_width": other_widths | {"townhouse": corner},
    }


ZONES = {
    "R-20": _low_density(
        "R-20", lot_area=20000, corner_lot_area=20000, lot_width=100, corner_lot_width=120,
        frontage=75, curved_frontage=55, width_measured_at=40, contextual_front_yard=40,
        side_yard_minimum=12, rear_yard_minimum=12, side_yard_ratio=1 / 2, floor_area_ratio=0.25,
    ),
    "R-12": _low_density(
        "R-12", lot_area=12000, corner_lot_area=12000, lot_width=80, corner_lot_width=95,
        frontage=60, curved_frontage=45, width_measured_at=35, contextual_front_yard=35,
        side_yard_minimum=10, rear_yard_minimum=10, side_yard_ratio=1 / 2, floor_area_ratio=0.30,
    ),
    "R-8": _low_density(
        "R-8", lot_area=8000, corner_lot_area=9000, lot_width=65, corner_lot_width=80,
        frontage=40, width_measured_at=30, contextual_front_yard=30,
        side_yard_minimum=8, rear_yard_minimum=8, side_yard_ratio=1 / 2, floor_area_ratio=0.35,
    ),
    "R-5": _low_density(
        "R-5", lot_area=5000, corner_lot_area=6500, lot_width=50, corner_lot_width=65,
        frontage=40, width_measured_at=20, contextual_front_yard=20,
        side_yard_minimum=7, rear_yard_minimum=7, side_yard_ratio=1 / 3, floor_area_ratio=0.45,
    ),
    "R-2-5": _low_density(
        "R-2-5", lot_area=5000, corner_lot_area=6500, lot_width=50, corner_lot_width=65,
        frontage=40, width_measured_at=20, contextual_front_yard=20,
        side_yard_minimum=7, rear_yard_minimum=7, side_yard_ratio=1 / 3, floor_area_ratio=0.45,
        twin_lot_rules={
            "area": {"semi": 2500},
            "corner_area": {"semi": 3250},
            "width": {"semi": 25},
            # Section 3-505(C) gives each separately lotted half 25 ft.
            # A whole twin uses the regular 40 ft lot frontage.
            "frontage": {"semi": 25},
        },
    ),
    "RA": ZoneRules(
        name="RA",
        allowed=ALL_TYPES,
        # 1,980 sq ft for each home, so a two-unit house needs twice that.
        lot_area={"single": 1980, "semi": 1980, "two_unit": 3960, "townhouse": 1980},
        **_townhouse_widths_with({"single": 50, "semi": 25, "two_unit": 50, "multi": 50}),
        frontage={"single": 50, "semi": 25, "two_unit": 50, "multi": 50,
                  "townhouse": 18},
        width_measured_at=20,
        contextual_front_yard=20,
        screen_touching_front_neighbors=True,
        side_yard={
            "single": Yard(7, 1 / 3),
            "semi": Yard(7, 1 / 3),
            "two_unit": Yard(7, 1 / 3),
            "townhouse": Yard(8, 1 / 3),
            "multi": Yard(16, 1 / 2),
        },
        rear_yard=Yard(8, 1.0),
        no_side_yard_below_width=25,
        max_floor_area_ratio=0.75,
        house_floor_area_allowance_for=_HOUSES,
        max_height={"single": 30, "semi": 30, "two_unit": 30, "townhouse": 45,
                    "multi": 45},
        min_open_space=0.35,
    ),
    # Section 3-705(B)(1) asks 1,980 sq ft per home, including apartments.
    # The map has no records for the 1,600 sq ft exception on certain urban
    # renewal land (section 3-707(C)).
    "RB": ZoneRules(
        name="RB",
        allowed=frozenset(HOUSE_LIKE),
        allowed_if_built_before={"multi": _RB_OLDER_APARTMENTS},
        lot_area={"single": 1980, "semi": 1980, "two_unit": 3960, "townhouse": 1980,
                  "multi": 1980},
        lot_area_per_home_for=frozenset({"townhouse", "multi"}),
        **_townhouse_widths_with({"single": 50, "semi": 25, "two_unit": 50, "multi": 50}),
        frontage={"single": 50, "semi": 25, "two_unit": 50, "townhouse": 18, "multi": 50},
        width_measured_at=20,
        contextual_front_yard=20,
        screen_touching_front_neighbors=True,
        side_yard={
            "single": Yard(8, 1 / 3),
            "semi": Yard(8, 1 / 3),
            "two_unit": Yard(8, 1 / 3),
            "townhouse": Yard(8, 1 / 3),
            "multi": Yard(16, 1 / 2),
        },
        rear_yard=Yard(8, 1.0),
        no_side_yard_below_width=25,
        max_floor_area_ratio=0.75,
        house_floor_area_allowance_for=_HOUSES,
        max_height={"single": 30, "semi": 30, "two_unit": 30, "townhouse": 45,
                    "multi": 45},
        min_open_space=0.35,
    ),
    # In RCX and RC, developments whose site plans were approved before July
    # 6, 1966 keep an older open space rule: 300 sq ft per home or 37.5% of
    # the lot, whichever is more (sections 3-807(C) and 3-907(C)). The map
    # has no site plan dates and judges each building as if built new, so
    # it uses today's 35%.
    "RCX": ZoneRules(
        name="RCX",
        allowed=frozenset({"townhouse", "multi"}),
        allowed_if_built_before=_older_houses("RCX"),
        no_front_yard_for=ALL_TYPES,
        lot_area={"townhouse": 1600},
        **_townhouse_widths_with({"multi": 50}),
        frontage={"multi": 50, "townhouse": 18},
        side_yard={"townhouse": Yard(8, 1 / 3), "multi": Yard(16, 1 / 3)},
        rear_yard=Yard(8, 1.0),
        no_side_yard_below_width=25,
        max_floor_area_ratio=1.25,
        max_height={"townhouse": 50, "multi": 50},
        min_open_space=0.35,
    ),
    # RC lots along Washington Street south of the Capital Beltway must stand
    # well back from the street (section 3-908). Only one home lot, 1250 S
    # Washington Street, sits there, so the rule is left to its pop-up note.
    "RC": ZoneRules(
        name="RC",
        no_front_yard_note=("RC lots along the George Washington Memorial Parkway "
                            "also have a deep setback from Washington Street."),
        allowed=frozenset({"townhouse", "multi"}),
        allowed_if_built_before=_older_houses("RC"),
        no_front_yard_for=ALL_TYPES,
        lot_area={"townhouse": 1600},
        **_townhouse_widths_with({"multi": 50}),
        frontage={"multi": 50, "townhouse": 18},
        side_yard={"townhouse": Yard(8, 1 / 3), "multi": Yard(16, 1 / 3)},
        rear_yard=Yard(8, 1.0),
        no_side_yard_below_width=25,
        max_floor_area_ratio=1.25,
        max_height={"townhouse": 150, "multi": 150},
        min_open_space=0.35,
    ),
    # Section 3-1005 also caps density at 100 homes per acre. The map
    # does not check this cap.
    "RD": ZoneRules(
        name="RD",
        allowed=frozenset({"multi"}),
        no_front_yard_for=ALL_TYPES,
        lot_area={"multi": 43560},
        frontage={"multi": 100},
        side_yard={"multi": Yard(16, 1 / 2)},
        rear_yard=Yard(16, 1 / 2),
        max_height={"multi": 150},
        min_open_space=0.40,
        parking_counted_as_open=0.5,
        parking_open_space_cap=0.9,
        open_space_note=(
            "The RD zone requires 40% of each lot to be open, usable space. Half of "
            "the land used for parking may count toward it, as long as parking makes "
            "up no more than 90% of the open space required. The map counts parking "
            "that way."),
    ),
    "RM": ZoneRules(
        name="RM",
        allowed=frozenset(HOUSE_LIKE),
        # 1,452 sq ft and 25 ft of frontage for each home, so a two-unit
        # house needs twice both.
        lot_area={"single": 1452, "semi": 1452, "two_unit": 2904, "townhouse": 1452},
        # Section 3-1105(C)(1) specifies frontage only for twins.
        lot_width={"single": 25, "townhouse": 18},
        frontage={"single": 25, "semi": 25, "two_unit": 50, "townhouse": 18},
        # Section 3-1105(C)(2) applies to interior townhouse lots only.
        end_lot_width={"townhouse": None},
        corner_lot_width={"townhouse": None},
        front_yard_by_block_average=True,
        side_yards_by_lot_width=True,
        rear_yard=Yard(16, 1 / 2),
        corner_townhouse_rear_yard=True,
        max_floor_area_ratio=1.50,
        max_height={kind: 35 for kind in ALL_TYPES},
        pitched_roof_height={kind: 45 for kind in ALL_TYPES},
        # The zone also lets a lot keep the open space it had on June 24,
        # 1992 if that was less. That says nothing about building on an
        # empty lot today, so only the note mentions it.
        min_open_space=0.35,
        min_open_space_area=300,
        parking_space_credit_for=ALL_TYPES,
        open_space_note=(
            "The RM zone requires each home lot to keep open, usable space: 35% "
            "of the lot, and never less than 300 sq ft. A lot may instead keep "
            "the open space it had on June 24, 1992, if that was less, and a lot "
            "that already fell short then may count strips narrower than 8 ft, so "
            "an older home may be fine as it stands. The map judges whether these "
            "buildings could be built new. Where a lot provides at least two "
            "parking spaces, one may count as open space."),
    ),
    # Sections 3-1402 and 3-1405 through 3-1407. Townhouses and the affordable
    # housing FAR increase require a special use permit (sections 3-1403 and 3-1406).
    "RMF": ZoneRules(
        name="RMF",
        allowed=frozenset({"multi"}),
        no_front_yard_for=ALL_TYPES,
        side_yard={"multi": Yard(8)},
        rear_yard=Yard(8),
        max_floor_area_ratio=0.75,
        height_set_by="the governing small area plan",
        min_open_space=0.25,
        open_space_applies_to=frozenset({"multi"}),
        open_space_note=(
            "The RMF zone requires the residential portion of a development to provide "
            "25% open space and may allow substitute amenities. The map estimates "
            "open space on this lot using the land and buildings it can measure."),
    ),
    "RS": ZoneRules(
        name="RS",
        allowed=frozenset({"townhouse"}),
        lot_area={"townhouse": 2904},
        width_measured_at=20,
        side_yard={"townhouse": Yard(8, 1 / 3)},
        rear_yard=Yard(16, 1.0),
        front_yard=20,
        max_floor_area_ratio=0.75,
        max_height={"townhouse": 35},
        min_open_space=0.35,
        **_TOWNHOUSE_WIDTHS,
    ),
    # The RT zone also sets rules for each row of townhouses as a whole
    # (sections 3-1305 and 3-1306): inside lots at least 24 ft wide on
    # average, front walls at least 6 ft back on average, no more than three
    # homes sharing one front line or roof line, and 1,000 sq ft more land
    # per home in yards or shared open space. Those are judged across a row
    # and its common land, so only each lot's own minimums are checked.
    "RT": ZoneRules(
        name="RT",
        allowed=frozenset({"townhouse"}),
        lot_area={"townhouse": 2500},
        lot_width={"townhouse": 22},
        end_lot_width={"townhouse": 45},
        corner_lot_width={"townhouse": 45},
        # Section 3-1305(C) sets lot widths only, with no frontage rule.
        frontage={},
        townhouse_frontage_matches_width=False,
        width_measured_at=6,
        side_yard={"townhouse": Yard(12, 1 / 2)},
        rear_yard=Yard(12, 1.0),
        front_yard=4,
        max_floor_area_ratio=0.50,
        max_height={"townhouse": 35},
        max_coverage=0.30,
    ),
}

def _commercial(name, townhouse_area, far, height, historic_far=False,
                **overrides):
    """Build the rules for homes in a commercial or office zone.

    These zones (Article IV of the ordinance) share one pattern for homes:
    house-sized lots, townhouse lots, and yards much like the RB zone.
    """
    settings = {
        "name": name,
        "allowed": ALL_TYPES,
        # A two-unit house needs 2,500 sq ft and 25 ft of frontage for each home.
        "lot_area": {"single": 5000, "semi": 2500, "two_unit": 5000,
                     "townhouse": townhouse_area},
        **_townhouse_widths_with({"single": 50, "semi": 25, "two_unit": 50, "multi": 50}),
        "frontage": {"single": 50, "semi": 25, "two_unit": 50, "multi": 50,
                     "townhouse": 18},
        "width_measured_at": 20,
        "contextual_front_yard": 20,
        "side_yard": {
            "single": Yard(8, 1 / 3),
            "semi": Yard(8, 1 / 3),
            "two_unit": Yard(8, 1 / 3),
            "townhouse": Yard(8, 1 / 3),
            "multi": Yard(16, 1 / 2),
        },
        "rear_yard": Yard(8, 1.0),
        "no_side_yard_below_width": 25,
        # Commercial and office side yard regulations (Article IV).
        "townhouse_side_yard_on_interior_ends_only": True,
        "townhouse_side_yard_exempt_through_width": 25,
        "max_floor_area_ratio": far,
        "historic_floor_area_ratio":
            {kind: 1.50 for kind in HOUSE_LIKE} if historic_far else {},
        "max_height": {kind: height for kind in ALL_TYPES} if height else {},
        "min_open_space": 0.35,
    }
    return ZoneRules(**(settings | overrides))


# Office zones set no lot size for townhouses, only a cap of one home per
# 800 sq ft of land, and no lot width for townhouses or apartments.
_OFFICE = {
    "lot_width": {"single": 50, "semi": 25, "two_unit": 50},
    "end_lot_width": None,
    "corner_lot_width": None,
    "frontage": {"single": 50, "semi": 25, "two_unit": 50},
}

# OCH homes near Eisenhower Avenue that were there by November 9, 1999 need
# no special permit (section 4-1107). Homes built in 1999 count too, since
# most of that year came before the date and the note only says "may".
_OCH_OLDER_HOMES = OlderHomeAllowance(
    before_year=2000,
    before="November 9, 1999",
    rule=("The OCH zone lets homes here that existed on November 9, 1999, or had a "
          "building permit or site plan filed by then, stay without a special permit."),
)

# Standard by-right auxiliary dwelling FARs in the commercial zones.
_AUXILIARY_HALF_FAR = AuxiliaryDwellingRule(max_units=4, floor_area_ratio=0.5)
_AUXILIARY_DOWNTOWN = AuxiliaryDwellingRule(max_units=4, floor_area_ratio=1.5)

ZONES |= {
    # Sections 4-106(B)(1), 4-108 and 6-603(E).
    "CL": _commercial(
        "CL", 1980, 0.75, 35, historic_far=True,
        auxiliary_dwellings=AuxiliaryDwellingRule(
            max_units=4, floor_area_ratio=0.5, small_lot_far=(5500, 0.75),
            mount_vernon_max_units=8),
    ),
    # Sections 4-206(B)(1), 4-208, 4-306(B)(1), 4-308, 4-406(B)(1) and 4-408.
    "CC": _commercial("CC", 1980, 0.75, 35, auxiliary_dwellings=_AUXILIARY_HALF_FAR),
    "CSL": _commercial("CSL", 1980, 0.75, 50, historic_far=True,
                       auxiliary_dwellings=_AUXILIARY_HALF_FAR),
    "CG": _commercial("CG", 1980, 0.75, 50, auxiliary_dwellings=_AUXILIARY_HALF_FAR),
    "OC": _commercial("OC", 1600, 1.25, 50, historic_far=True),
    # Height in CDX comes from a neighborhood plan (section 4-606(C)), which
    # the map doesn't have; only the height district map's limit is checked.
    "CDX": _commercial("CDX", 1245, 1.25, None, historic_far=True,
                       auxiliary_dwellings=_AUXILIARY_DOWNTOWN,  # Sections 4-606(B)(1), 4-608.
                       end_lot_width=None, corner_lot_width=None,
                       height_set_by="the Old Town North Small Area Plan"),
    "OCM(50)": _commercial("OCM(50)", 800, 1.50, 50, **_OFFICE),
    # Both OCM(100) and OCH allow homes near Eisenhower Avenue only with a
    # special permit (sections 4-1003(AA) and 4-1103(W)).
    "OCM(100)": _commercial("OCM(100)", 800, 1.50, 100,
                            special_permit_near_eisenhower=ALL_TYPES, **_OFFICE),
    # Floor space near a Metro station is looser; see office_high_rules().
    "OCH": _commercial("OCH", 800, 1.25, 100, historic_far=True,
                       special_permit_near_eisenhower=ALL_TYPES,
                       eisenhower_older_homes=_OCH_OLDER_HOMES, **_OFFICE),
    "CD": ZoneRules(
        name="CD",
        allowed=ALL_TYPES,
        auxiliary_dwellings=_AUXILIARY_DOWNTOWN,  # Sections 4-506(B)(1), 4-508.
        # Section 4-505(B) asks 1,452 sq ft of each house, two-unit house and
        # townhouse ("dwelling"), not of each home in it as the RM zone does.
        # Apportion the whole twin's minimum evenly across separately lotted halves.
        lot_area={kind: 1452 for kind in HOUSE_LIKE} | {"semi": 726},
        lot_width={"single": 25, "semi": 25, "two_unit": 25, "townhouse": 18,
                   "multi": 50},
        # A twin needs 25 ft of frontage for each of its homes.
        frontage={"single": 25, "semi": 25, "two_unit": 50, "townhouse": 18,
                  "multi": 50},
        front_yard_by_block_average=True,
        side_yard={kind: Yard(5) for kind in HOUSE_LIKE} | {"multi": Yard(25, 1 / 3)},
        # Section 4-506(A)(2)(b) exempts widths less than 25 ft. Exactly 25 qualifies.
        townhouse_side_yard_on_interior_ends_only=True,
        rear_yard={kind: Yard(16, 1 / 2) for kind in HOUSE_LIKE}
        | {"multi": Yard(25, 1.0)},
        no_side_yard_below_width=25,
        max_floor_area_ratio={kind: 1.50 for kind in HOUSE_LIKE} | {"multi": 1.25},
        max_height={kind: 35 for kind in HOUSE_LIKE} | {"multi": 50},
        pitched_roof_height={kind: 45 for kind in HOUSE_LIKE},
        # Houses, twins and townhouses may instead keep the open space they
        # had on June 24, 1992 if that was less (section 4-506(A)(2)(e)).
        # As in the RM zone, that can't help a new building on an empty lot,
        # so only the note mentions it.
        min_open_space=0.35,
        parking_space_credit_for=frozenset(HOUSE_LIKE),
        open_space_note=(
            "The CD zone requires 35% of each home lot to be open, usable space. "
            "A house, twin house or townhouse may instead keep the open space its "
            "lot had on June 24, 1992, if that was less, so an older home may be "
            "fine as it stands. The map judges whether these buildings could be "
            "built new. Where a lot provides at least two parking spaces, one may "
            "count as open space."),
    ),
    # Waterfront mixed-use zone (sections 5-505, 5-506 and 5-512). Its height
    # is the height district map's (section 5-507).
    "W-1": ZoneRules(
        name="W-1",
        allowed=ALL_TYPES,
        home_type_note=(
            "Section 5-509 bars homes on the ground floor unless a site plan "
            "with publicly accessible waterfront amenities was approved, or "
            "a preliminary site plan was approved by June 28, 1988. The map "
            "has no record of these approvals or which floor each home occupies."),
        # Section 5-506(A) asks no front yard of any building, but 5-512
        # gives houses and townhouses one set by the neighboring homes.
        no_front_yard_for=frozenset({"multi"}),
        contextual_front_yard=20,
        lot_area={"single": 5000, "semi": 2500, "two_unit": 5000, "townhouse": 1452},
        # Section 5-512 measures the width of houses at the front building line.
        width_measured_at=dict.fromkeys(_HOUSES, 20),
        # Section 5-505(C)(2) gives end lots, including corners, 26 ft.
        **_townhouse_widths_with({"single": 50, "semi": 25, "two_unit": 50, "multi": 50}, corner=26),
        frontage={"single": 50, "semi": 25, "two_unit": 50, "townhouse": 18,
                  "multi": 50},
        side_yard={"single": Yard(8, 1 / 3), "semi": Yard(8, 1 / 3),
                   "two_unit": Yard(8, 1 / 3), "townhouse": Yard(8),
                   "multi": Yard(16, 1 / 2)},
        # Section 5-506(B)(1).
        townhouse_side_yard_on_interior_ends_only=True,
        townhouse_side_yard_exempt_through_width=25,
        rear_yard={kind: Yard(8, 1.0) for kind in HOUSE_LIKE}
        | {"multi": Yard(16, 1 / 2)},
        no_side_yard_below_width=25,
        max_floor_area_ratio=1.0,
        historic_floor_area_ratio={kind: 1.50 for kind in HOUSE_LIKE},
        min_open_space=0.35,
        height_set_by="the height district map",
    ),
}

# Houses and two-unit houses in the mixed-use zones (sections 5-111, 5-211,
# 5-311 and 5-404(B)): lot size, frontage, and side and rear yards like a
# commercial zone's, with a rear yard that grows with height.
_MIXED_USE_HOUSES = {
    "lot_area": {"single": 5000, "semi": 2500, "two_unit": 5000},
    "lot_width": {"single": 50, "semi": 25, "two_unit": 50},
    "frontage": {"single": 50, "semi": 25, "two_unit": 50},
    "width_measured_at": 20,
    "contextual_front_yard": 20,
    # The front yard rule (sections 5-111, 5-211 and 5-311) is for houses and
    # townhouses only; CRMU-X's (section 5-404) is for houses alone.
    "no_front_yard_for": frozenset({"multi"}),
    "side_yard": {kind: Yard(8, 1 / 3) for kind in ("single", "semi", "two_unit")},
    "rear_yard": {kind: Yard(8, 1.0) for kind in ("single", "semi", "two_unit")},
    "no_side_yard_below_width": 25,
    # Sections 5-111, 5-211, 5-311 and 5-404.
    "townhouse_side_yard_on_interior_ends_only": True,
    "townhouse_side_yard_exempt_through_width": 25,
}

# The mixed-use zones. Bigger projects there need a special permit; these
# are the limits that apply without one. Townhouses get the house yard
# rules but no lot size or frontage rule. Apartments get only floor space
# and open space. Height comes from a small area plan (section 5-106 and its
# matches), which the map doesn't have; only the height district map's
# limit is checked.
#
# CRMU-M, CRMU-H and W-1 also allow an extra 0.25 of floor area for shops,
# which the floor space limits here leave out. The city's floor space
# figure can't be split between homes and shops, and only one apartment
# building with shops (in CRMU-H) falls between the two limits.
for _name in ("CRMU/L", "CRMU/M", "CRMU/H"):
    ZONES[_name] = ZoneRules(
        name=_name.replace("/", "-"),
        allowed=ALL_TYPES,
        max_floor_area_ratio=1.0,
        historic_floor_area_ratio={kind: 1.50 for kind in HOUSE_LIKE},
        min_open_space=0.35,
        height_set_by="the neighborhood's small area plan",
        **(_MIXED_USE_HOUSES | {
            "side_yard": {kind: Yard(8, 1 / 3) for kind in HOUSE_LIKE},
            "rear_yard": {kind: Yard(8, 1.0) for kind in HOUSE_LIKE},
        }),
    )

# The text of section 12-1000 omits CRMU-M.
ZONES["CRMU/M"] = replace(ZONES["CRMU/M"], undersized_lot_note=(
    "This lot falls short of what the CRMU-M zone asks of new lots. The zoning rules "
    "let older lots in many zones that fall short still hold a house, a two-unit house "
    "or a townhouse (section 12-1000). That section's title names the CRMU-M zone, but "
    "its text leaves CRMU-M out, and the text governs, so the map doesn't apply it here."))

ZONES |= {
    # Without a special permit CRMU-X allows only houses and townhouses. Its
    # open space rule covers only apartments, which need that permit.
    "CRMU/X": ZoneRules(
        name="CRMU-X",
        # Section 5-408 sets this on the multi-unit residential portion.
        min_open_space=0.25,
        open_space_applies_to=frozenset({"multi"}),
        open_space_unchecked={
            "multi": "The multi-unit residential portion must provide 25% open space. "
                     "Its land area and any approved substitute amenities are unknown.",
        },
        allowed=frozenset(HOUSE_LIKE),
        max_floor_area_ratio=1.50,
        height_set_by="the Old Town North Small Area Plan",
        **(_MIXED_USE_HOUSES | {
            # Section 5-404 gives townhouses side and rear yards but no front yard.
            "no_front_yard_for": frozenset({"multi", "townhouse"}),
            "townhouse_development_area_per_home": 1452,
            "lot_width": _MIXED_USE_HOUSES["lot_width"] | {"townhouse": 18},
            "frontage": _MIXED_USE_HOUSES["frontage"] | {"townhouse": 18},
            "side_yard": _MIXED_USE_HOUSES["side_yard"]
            | {"townhouse": Yard(8, 1 / 3)},
            "rear_yard": _MIXED_USE_HOUSES["rear_yard"]
            | {"townhouse": Yard(16, 1 / 2)},
        }),
    ),
    # King Street retail zone (section 6-700). Homes are allowed only as
    # apartments above or behind the shops, with no lot or yard rules. These
    # are the limits west of South Peyton and Harvard Streets; see
    # king_street_retail_rules() for the rest of the zone. The zone's open
    # space rule, 150 sq ft per home, may be met on balconies, terraces and
    # roofs, which the map can't see, so it isn't checked.
    "KR": ZoneRules(
        name="KR", allowed=frozenset({"multi"}), no_front_yard_for=ALL_TYPES,
        residential_rear_stepback=True,
        max_floor_area_ratio=2.0,
        floor_area_note=(
            "The KR zone sets one floor space limit for homes and another for "
            "shops and offices. The city's figure covers the whole building, "
            "shops below included, so the map holds the building to the looser "
            "of the two.")),
    # Industrial and utility zones do not allow homes at all.
    "I": ZoneRules(name="I (industrial)", allowed=frozenset()),
    "UT": ZoneRules(name="UT (utility)", allowed=frozenset()),
    # Sections 4-700, 4-1400, 6-100 and 6-200.
    "CR": ZoneRules(
        name="CR", allowed=frozenset(),
        home_type_restriction_note=(
            "The CR zone provides for regional commercial uses, including shopping, "
            "services and offices."),
    ),
    "NR": ZoneRules(
        name="NR", allowed=frozenset(),
        home_type_restriction_note=(
            "The NR zone allows up to four homes above or behind shops and may allow "
            "townhouses with a special use permit. The map checks ordinary home uses here."),
    ),
    "POS": ZoneRules(
        name="POS", allowed=frozenset(),
        home_type_restriction_note=(
            "The POS zone is for public open space and community recreation."),
    ),
    "WPR": ZoneRules(
        name="WPR", allowed=frozenset(),
        home_type_restriction_note=(
            "The WPR zone is for waterfront parks and recreation."),
    ),
}
# No special permit may allow a row of more than eight townhouses here.
ZONES |= {zone: replace(ZONES[zone], long_townhouse_rows="never")
          for zone in ("RA", "RB", "RM", "RS", "RT", "CD", "CL")}

def king_street_retail_rules(east_of_peyton_and_harvard: bool, residential_only=False,
                            near_station=True) -> ZoneRules:
    """The KR zone's rules for a lot on one side or the other of its dividing line.

    The zone sets separate floor area limits for homes and for shops and
    offices (section 6-705(C)). The city's floor space figure covers the whole
    building, shops below included, so it can't be split between the two.
    Residential-only records use the residential limit. Mixed or ambiguous
    records use the looser of the two limits:

    - East of South Peyton Street (south side of King Street) and Harvard
      Street (north side): 1.25 for homes and 1.5 for shops, so 1.5. Height
      there is capped at 50 ft (section 6-705(D)(1)).
    - West of them: 1.25 for homes (2.0 near a Metro station) and 2.0 for
      shops, so 2.0. Height follows the King Street Metro Station height
      district (section 6-705(D)(2)), which the height district map gives.
    """
    rules = ZONES["KR"]
    if not east_of_peyton_and_harvard:
        rules = replace(rules, height_set_by="the King Street Metro Station height district")
        if residential_only:
            return replace(rules, max_floor_area_ratio=2.0 if near_station else 1.25,
                           floor_area_note="The residential limit increases within 1,000 ft of Metro.")
        return rules
    if residential_only:
        return replace(rules, max_floor_area_ratio=1.25, max_height={"multi": 50},
                       floor_area_note="City records identify residential use throughout this lot.")
    return replace(rules, max_floor_area_ratio=1.5, max_height={"multi": 50})


def office_high_rules(near_metro: bool) -> ZoneRules:
    """The OCH zone's rules, with the floor space limit for homes set by where the lot is.

    Section 4-1105(C)(2) gives homes a floor area ratio of 1.25, or 2.0 within
    1,000 ft of a Metro station, or 1.50 for houses, twin houses and
    townhouses in the Old and Historic Alexandria and Parker-Gray districts.
    The ordinance doesn't say which wins for a house-like home both near a
    station and in a historic district, so it gets the looser 2.0.
    """
    rules = ZONES["OCH"]
    if near_metro:
        return replace(rules, max_floor_area_ratio=2.0, historic_floor_area_ratio={})
    return rules


@dataclass(frozen=True)
class PlannedDistrict:
    """A planned district ("coordinated development district", or CDD).

    Each was built under a special permit with its own plan. The ordinance
    (section 5-602, Table 1) gives two sets of limits for every district:

    - With the special permit: district-wide caps on homes or floor space,
      a maximum height, and the kinds of use allowed. Lot sizes and yards
      are not set by rule; the approved site plan drawings fix them.
    - Without it: an ordinary zone's rules, sometimes with a changed floor
      area or height limit. These are the "fallback" fields.

    Districts missing from the table below have no homes in the city's
    parcel data: 6 and 12 (whose fallback, the NR zone, isn't in ZONES
    either) hold only shops and offices, and the parcel data gives the rest
    of the ordinance's table no lots at all.
    """

    name: str
    fallback_zone: str | None
    fallback_floor_area_ratio: float | None = None
    fallback_height: float | None = None
    # Home types the fallback allows, where narrower than the zone's own.
    fallback_allowed: frozenset | None = None
    plan_height: float | None = None
    plan_allowed: frozenset = ALL_TYPES
    # Cap on homes across the whole district, if the ordinance sets one.
    home_cap: int | None = None
    homes_per_acre_cap: float | None = None
    # True where the approved plan sets aside the rule tying a building's height
    # to its distance from the middle of the street (section 6-403(A)).
    plan_waives_height_near_street: bool = False
    # Plain-language summary of what the approved plan allows.
    plan_summary: str = ""


# Section 5-602, Table 1 explicitly waives section 7-1000 for these
# approved plans. These districts have no home lots in the current data.
PLANS_WAIVING_NAMED_STREET_SETBACKS = frozenset({"CDD#29", "CDD#30"})


PLANNED_DISTRICTS = {
    # The fallback floor area ratio is 1.25 within 1,000 ft of the King
    # Street Metro kiosk and 1.0 elsewhere; see duke_street_floor_area().
    "CDD#1": PlannedDistrict(
        "Duke Street / Carlyle", "OC", 1.25, 77, plan_height=200,
        plan_summary="The plan allows a mix of uses including homes, "
        "with buildings up to 200 ft."),
    "CDD#2": PlannedDistrict(
        "Eisenhower Avenue Metro", "OC", 1.25, 100,
        plan_allowed=frozenset({"multi"}),
        plan_waives_height_near_street=True,
        plan_summary="The plan allows apartment buildings, with no lot "
        "size or yard rules; heights are set block by block in the "
        "neighborhood plan."),
    "CDD#3": PlannedDistrict(
        "Cameron Center", "OC", 1.50, 77, plan_height=225,
        plan_summary="The plan allows offices, shops and homes, with "
        "mostly residential buildings up to 225 ft."),
    "CDD#4": PlannedDistrict(
        "Winkler Tract", "RA", plan_height=150,
        plan_summary="The plan allows homes among other uses, with "
        "buildings up to 150 ft."),
    "CDD#5": PlannedDistrict(
        "Stone Tract", "RA", plan_height=150, homes_per_acre_cap=54.45,
        plan_summary="The plan allows up to 54.45 homes per acre "
        "across the district, with buildings up to 150 ft."),
    # RB along Reed Avenue, RC along Commonwealth Avenue, OC on the rest;
    # see route_1_properties_fallback().
    "CDD#7": PlannedDistrict(
        "Route 1 Properties", "OC", plan_height=45,
        plan_summary="The plan allows homes among other uses, with "
        "buildings up to 45 ft."),
    "CDD#8": PlannedDistrict(
        "Trade Center", "CG",
        plan_summary="The plan allows a mix of shops and homes with "
        "limited offices; the ordinance sets no district-wide height or home "
        "count."),
    "CDD#9": PlannedDistrict(
        "Cameron Station", "R-8", plan_height=120, home_cap=2510,
        plan_summary="The plan allows up to 2,510 homes on 97 acres. "
        "Heights run from 45 ft at the edges to 120 ft for a few buildings "
        "on the south side; this map only tests the 120 ft ceiling."),
    # Potomac Yard's fallback depends on where in the district the lot is;
    # see potomac_yard_fallback().
    "CDD#10": PlannedDistrict(
        "Potomac Yard / Potomac Greens", None, home_cap=2800,
        plan_summary="The plan allows up to 2,800 homes, mostly "
        "residential with offices, shops and parks. Heights follow a map "
        "in the neighborhood plan, which is not checked here."),
    "CDD#11": PlannedDistrict(
        "South Carlyle", "OCM(100)", 1.0, 100,
        plan_summary="The plan allows offices, homes and shops, with "
        "floor space and height set block by block in the neighborhood "
        "plan."),
    "CDD#13": PlannedDistrict(
        "Triangle Sites", "CL", plan_height=45,
        fallback_allowed=frozenset({"multi"}),
        plan_summary="The plan allows residential or office use as part of a mix "
        "that includes some ground-floor retail, with buildings up to 45 ft."),
    # OCM(50) on most of the site, CRMU-H on one acre at First and Fayette
    # Streets; see braddock_gateway_fallback().
    "CDD#15": PlannedDistrict(
        "Braddock Gateway", "OCM(50)", 1.50, 50,
        plan_summary="Floor space, height and home counts are set building "
        "by building in the district's approved concept plan."),
    "CDD#16": PlannedDistrict(
        "James Bland", "RB",
        plan_summary="Floor space, height and home counts are set in the "
        "district's approved concept plan, which allows townhouses and "
        "apartments."),
    # CG or industrial depending on the block; CG is the looser of the two.
    # The parcel layer files Cameron Park (district 17a, which allows
    # townhouses) under this label too, so every home type is accepted.
    "CDD#17": PlannedDistrict(
        "Landmark Gateway / Cameron Park", "CG",
        plan_summary="Floor space, height and home counts are set in the "
        "district's approved concept plan, which allows apartments, shops "
        "and, in the Cameron Park part, townhouses."),
    "CDD#20": PlannedDistrict(
        "Harris Teeter of Old Town North", "CD",
        plan_summary="Floor space, height and home counts are set in the "
        "district's approved concept plan, which allows townhouses, "
        "apartments and shops."),
}

# Potomac Yard: rough stand-ins for the boundaries named in the ordinance.
ROUTE_1_STRIP_DEPTH = 250.0
ROUTE_1_HALF_WIDTH = 60.0
METRO_TRACKS_LONGITUDE = -77.0472
MONROE_BRIDGE_LATITUDE = 38.8222


def potomac_yard_fallback(longitude, latitude, feet_east_of_route_1) -> tuple:
    """Pick the fallback zone, and changes to it, for a lot in the Potomac Yard district.

    The ordinance gives RB south of the Monroe Avenue bridge and east of the
    Metro tracks, CSL for the first 250 feet east of Route 1, and industrial
    everywhere else, except that the "Piggyback Yard" and Slaters Lane parts
    can use CRMU-L rules. The Piggyback Yard option requires a special use
    permit and is capped at 50 ft and 275 homes.

    The bridge and tracks are approximated here by a line of latitude and a
    line of longitude. The Piggyback Yard and Slaters Lane parts are drawn
    only on a 1995 rezoning plat (REZ #95-0004) that the map doesn't have,
    so their edges are a judgment call:

    The model uses CRMU-L east of the tracks and north of the bridge line to
    show what the CRMU-L option would allow. The ordinary-zoning notes
    explain the uncertainty and conditions. The 1995 master plan amendment
    describes the area as formerly RB, which suggests the original bridge
    boundary sat further north than this line.

    The Piggyback Yard's 50 ft cap isn't applied, because the map can't tell
    where the Piggyback Yard ends and the Slaters Lane part begins. CRMU-L
    takes its height from the small area plan, so the height district map's
    limit is what's checked, as in other CRMU-L areas.
    """
    east_of_tracks = longitude > METRO_TRACKS_LONGITUDE
    if east_of_tracks and latitude < MONROE_BRIDGE_LATITUDE:
        return "RB", {}
    if east_of_tracks:
        return "CRMU/L", {
            "height_set_by": "the Potomac Yard/Potomac Greens Small Area Plan",
            "described_as": "CRMU-L zone rules for the Piggyback Yard and Slaters Lane",
        }
    if (feet_east_of_route_1 is not None
            and 0 <= feet_east_of_route_1 <= ROUTE_1_STRIP_DEPTH + ROUTE_1_HALF_WIDTH):
        return "CSL", {}
    return "I", {}


def duke_street_floor_area(near_king_street_metro: bool) -> dict:
    """District 1's fallback floor area ratio, by distance to the King Street Metro."""
    return {"max_floor_area_ratio": 1.25 if near_king_street_metro else 1.0}


# How deep the RC strip along Commonwealth Avenue runs in district 7, measured
# here from the street's centerline, so half a typical street is added.
COMMONWEALTH_STRIP_DEPTH = 100.0 + 30.0


def route_1_properties_fallback(on_reed_avenue: bool,
                                feet_from_commonwealth: float | None) -> tuple:
    """District 7's fallback zone and changes to it, from where the lot sits.

    RB zone rules apply along Reed Avenue, RC rules capped at 45 ft along
    Commonwealth Avenue to a depth of 100 feet, and OC rules on the rest.
    """
    if on_reed_avenue:
        return "RB", {}
    if (feet_from_commonwealth is not None
            and feet_from_commonwealth <= COMMONWEALTH_STRIP_DEPTH):
        return "RC", {"max_height": {kind: 45 for kind in ALL_TYPES}}
    return "OC", {}


# Approximate the one-acre corner from the street intersection; the boundary plat is unavailable.
FIRST_AND_FAYETTE_RADIUS = 250.0


def braddock_gateway_fallback(feet_from_first_and_fayette: float | None) -> tuple:
    """District 15's fallback zone and changes, from distance to First and Fayette.

    CRMU-H rules apply to the one-acre part of the site at First and Fayette
    Streets, with a floor area ratio of 1.25 and a height of 77 ft. OCM(50)
    applies to the rest.
    """
    if (feet_from_first_and_fayette is not None
            and feet_from_first_and_fayette <= FIRST_AND_FAYETTE_RADIUS):
        return "CRMU/H", {"max_floor_area_ratio": 1.25,
                          "max_height": {kind: 77 for kind in ALL_TYPES}}
    return None, {}


def planned_district_rules(label, in_historic_district=False, zone=None, changes=None):
    """Look up both rule sets for a lot in a planned district.

    Returns (district, plan rules, fallback rules), or None for a district
    not in the table. Plan rules are what the district's approved plan
    allows. Fallback rules are the ordinary zone that applies without it;
    zone overrides the table's fallback where that depends on location, and
    changes (field name to value) override the table's changes to it.
    """
    key = label.strip().upper() if isinstance(label, str) else None
    district = PLANNED_DISTRICTS.get(key)
    if district is None:
        return None
    plan = ZoneRules(
        name=f"{district.name} approved plan",
        described_as=f"approved plan for {district.name}",
        allowed=district.plan_allowed,
        max_height={kind: district.plan_height for kind in ALL_TYPES}
        if district.plan_height else {},
        height_near_street_waived=district.plan_waives_height_near_street,
        long_townhouse_rows="plan",
        named_street_setbacks=key not in PLANS_WAIVING_NAMED_STREET_SETBACKS,
    )
    from_table = {}
    if zone is None or zone == district.fallback_zone:
        if district.fallback_floor_area_ratio:
            from_table["max_floor_area_ratio"] = district.fallback_floor_area_ratio
        if district.fallback_height:
            from_table["max_height"] = {
                kind: district.fallback_height for kind in ALL_TYPES}
            from_table["pitched_roof_height"] = {}
    zone = zone or district.fallback_zone
    if district.fallback_allowed is not None:
        from_table["allowed"] = district.fallback_allowed
        from_table["described_as"] = f"{zone} zone rules for {district.name}"

    fallback = rules_for(zone, in_historic_district)
    changes = from_table | (changes or {})
    return district, plan, replace(fallback, **changes) if changes else fallback


@dataclass(frozen=True)
class NamedStreetSetback:
    """An extra setback along one stretch of a named street (section 7-1006).

    Along these streets every building must stand back at least `distance`
    feet, measured from the street's centerline, or from the front lot line
    where `from_centerline` is False. Where this asks more than the zone's own
    front yard, it wins.

    The stretch is bounded by cross streets, approximated by lines of
    longitude or latitude through where they meet. `label_starts` narrows a
    street name the city's street map shares between two streets (North and
    South Pickett Street).
    """

    street: str           # the name in the city's street map, e.g. "DUKE"
    section: str          # e.g. "7-1006(B)"
    distance: float
    from_centerline: bool = True
    stretch: str = ""     # the stretch in plain words, for messages
    west_of: float | None = None    # longitude
    east_of: float | None = None    # longitude
    north_of: float | None = None   # latitude
    label_starts: str = ""

    def covers(self, longitude: float, latitude: float) -> bool:
        """Whether a lot at this location is on the stretch the rule covers."""
        return ((self.west_of is None or longitude < self.west_of)
                and (self.east_of is None or longitude > self.east_of)
                and (self.north_of is None or latitude > self.north_of))


# Where the cross streets that end each stretch meet the named street,
# from the city's street map.
DUKE_AT_DIAGONAL_LONGITUDE = -77.0633
# Quaker Lane meets Duke Street at an offset crossing: North Quaker Lane at about
# -77.0887 (its ramps reach -77.0891) and South Quaker Lane at about -77.0873. The
# westernmost point is used, so lots in between get the smaller 60 ft setback. No
# checked home facing Duke Street sits in that band.
DUKE_AT_QUAKER_LONGITUDE = -77.0891
KING_AT_BRADDOCK_LONGITUDE = -77.0875
SEMINARY_AT_QUAKER_LONGITUDE = -77.0896
MOUNT_VERNON_AT_BRADDOCK_LATITUDE = 38.8137

NAMED_STREET_SETBACKS = (
    NamedStreetSetback("MOUNT VERNON", "7-1006(A)", 10, from_centerline=False,
                       stretch="from Braddock Road north",
                       north_of=MOUNT_VERNON_AT_BRADDOCK_LATITUDE),
    NamedStreetSetback("DUKE", "7-1006(B)", 60, stretch="from Diagonal Road to Quaker Lane",
                       west_of=DUKE_AT_DIAGONAL_LONGITUDE, east_of=DUKE_AT_QUAKER_LONGITUDE),
    NamedStreetSetback("DUKE", "7-1006(B)", 75, stretch="west of Quaker Lane",
                       west_of=DUKE_AT_QUAKER_LONGITUDE),
    NamedStreetSetback("KING", "7-1006(C)", 75, stretch="from Braddock Road northwest",
                       west_of=KING_AT_BRADDOCK_LONGITUDE),
    NamedStreetSetback("SEMINARY", "7-1006(D)", 60, stretch="west of Quaker Lane",
                       west_of=SEMINARY_AT_QUAKER_LONGITUDE),
    NamedStreetSetback("BEAUREGARD", "7-1006(E)", 80),
    NamedStreetSetback("PICKETT", "7-1006(F)", 50, label_starts="South"),
)


def named_street_setbacks(longitude: float, latitude: float) -> dict:
    """The section 7-1006 setbacks for a lot at this location, keyed by street name."""
    return {rule.street: rule for rule in NAMED_STREET_SETBACKS
            if rule.covers(longitude, latitude)}


# Inside the two historic districts the RB zone swaps in looser rules.
RB_HISTORIC = ZoneRules(
    name="RB",
    allowed=ZONES["RB"].allowed,
    allowed_if_built_before=ZONES["RB"].allowed_if_built_before,
    lot_area=ZONES["RB"].lot_area,
    lot_area_per_home_for=ZONES["RB"].lot_area_per_home_for,
    lot_width=ZONES["RB"].lot_width,
    end_lot_width=ZONES["RB"].end_lot_width,
    corner_lot_width=ZONES["RB"].corner_lot_width,
    frontage=ZONES["RB"].frontage,
    width_measured_at=0,
    front_at_lot_line_unless_approved=True,
    side_yards_by_lot_width=True,
    rear_yard=Yard(8, 1.0),
    # The looser limit is for houses, twins and townhouses only; older
    # apartment buildings keep the zone's usual 0.75.
    max_floor_area_ratio={kind: 1.50 for kind in HOUSE_LIKE} | {"multi": 0.75},
    max_height={kind: 45 for kind in ALL_TYPES},
    min_open_space=0.35,
    long_townhouse_rows=ZONES["RB"].long_townhouse_rows,
)

@dataclass(frozen=True)
class OlderLotRule:
    """The rule that lets an older lot too small for today's minimums hold a house.

    Section 12-1000 says any lot recorded before December 16, 2023 in the
    listed zones that "exceeds the maximum density permitted or has less lot
    area, width, or frontage than the minimum required" may still be built on
    with a detached house, a two-unit house or a townhouse. The home must meet
    the zone's other bulk and open space rules (yards, open space), but
    "regardless of the maximum height and floor area ratio otherwise
    established", its height is capped at 35 ft and its floor area ratio at
    1.50. That cap can be looser or stricter than the zone's own.

    The section's title also names CRMU-M, but its text leaves CRMU-M out,
    and the text governs. So CRMU-M is not in `zones`.
    """

    zones: frozenset
    recorded_before: str
    floor_area_ratio: float
    height: float


OLDER_LOTS = OlderLotRule(
    zones=frozenset({"RA", "RB", "RM", "CL", "CSL", "CD", "CDX", "OC", "OCM(50)",
                     "OCM(100)", "OCH", "CRMU-L", "CRMU-H", "CRMU-X"}),
    recorded_before="December 16, 2023",
    floor_area_ratio=1.50,
    height=35.0,
)


@dataclass(frozen=True)
class HeightMapLimit:
    """What one area of the city's height district maps allows.

    Section 6-402 ("Operation of height districts") says every building must
    stay within both its zone's height limit and the limit on the height
    district map, and "the lowest applicable height limitation shall
    prevail."

    district:      the height district's name, after "the".
    height:        the map's limit in feet, or None where it adds none ("By Zone").
    retail_height: a higher limit for a building with shops on its ground floor.
    permit_height: the most a special permit from City Council could allow.
    along_street:  a street, as the street layer names it, where a lower
                   limit applies to lots facing it; `along_name` is what to
                   call it and `along_height` is that lower limit.
    note:          a part of the map's rule that can't be judged lot by lot.
    """

    district: str = ""
    height: float | None = None
    retail_height: float | None = None
    permit_height: float | None = None
    along_street: str | None = None
    along_name: str = ""
    along_height: float | None = None
    note: str = ""


# The six height districts named in section 6-401, by the code the city's
# height district layer gives them.
HEIGHT_DISTRICT_NAMES = {
    "HD1": "Old and Historic Alexandria height district",
    "HD2": "Parker-Gray height district",
    "HD3": "Potomac River Vicinity height district",
    "HD4": "Old Town North height district",
    "HD5": "King Street Metro Station height district",
    "HD6": "height district for the rest of the city",
}

# The limit each area of the height district maps sets, keyed by the text
# the city's height district layer gives it. Written out here once, with
# where each comes from, rather than read from that text as the map runs.
HEIGHT_MAP_LIMITS = {
    "By Zone": HeightMapLimit(),
    "65'": HeightMapLimit(height=65),
    "30'": HeightMapLimit(height=30),
    "45'": HeightMapLimit(height=45),
    "50'": HeightMapLimit(height=50),
    "66'": HeightMapLimit(height=66),
    "77'": HeightMapLimit(height=77),
    "100'": HeightMapLimit(height=100),
    # Section 6-404(A): 30 ft, or up to 50 ft "subject to the issuance of a
    # special use permit" and a certificate of appropriateness.
    "30'/50'": HeightMapLimit(height=30, permit_height=50),
    # Section 6-405: 77 ft, "increased by up to five feet in those buildings
    # in which at least 30 feet of depth facing public streets is designed to
    # accommodate predominantly retail uses." No permit is needed. The city's
    # building records mark buildings with ground floor shops, which the
    # map uses to decide.
    "77', 82' if 60% of first floor used for retail": HeightMapLimit(
        height=77, retail_height=82),
    # The Old Town North Small Area Plan's height map pairs a 77 ft maximum
    # with a 50 ft average. The average covers a whole block or development,
    # so only the maximum is checked.
    "77' Max. 50' Avg.": HeightMapLimit(
        height=77,
        note=("This part of the height district map also caps the average height "
              "at 50 ft. That average is taken over a whole block or development, "
              "so the map can't judge it lot by lot and checks only the 77 ft "
              "maximum.")),
    # The Old Town North Small Area Plan's height map gives 50 ft "along N
    # Royal" and 77 ft behind it. The plan's map couldn't be read to find how
    # deep the 50 ft strip runs, so a lot with any street edge on North Royal
    # Street gets 50 ft and every other lot in the area 77 ft.
    "77' (50' along N. Royal)": HeightMapLimit(
        height=77, along_street="ROYAL", along_name="North Royal Street",
        along_height=50),
}


def height_map_limit(district: str, text: str) -> HeightMapLimit:
    """The rule for one area of the height district maps, from its district code and text.

    Raises ValueError for text not in `HEIGHT_MAP_LIMITS`, so a change to the
    city's layer is noticed rather than skipped.
    """
    if text not in HEIGHT_MAP_LIMITS:
        raise ValueError(f"No rule written for height district map text {text!r}")
    return replace(HEIGHT_MAP_LIMITS[text],
                   district=HEIGHT_DISTRICT_NAMES.get(district, "height district map"))


HOME_TYPE_NAMES = {
    "single": "detached house",
    "semi": "half of a twin house",
    "two_unit": "two-unit house, both homes on one lot",
    "townhouse": "townhouse",
    "multi": "apartment or condo building",
}


@dataclass(frozen=True)
class Rezoning:
    """A rezoning City Council passed that the city's zoning layer may not show yet.

    Section 1-300(A)(2) makes the ordinance govern while the map awaits an
    update. The map applies `to_zone` to the lot with parcel number
    `parcel_id` only while the layer still shows `layer_zone` there, so the
    fix retires itself once the city updates its layer.
    """

    ordinance: str
    parcel_id: str
    address: str
    layer_zone: str
    to_zone: str


REZONINGS = (
    Rezoning("5526", "044.04-05-01", "1201 E Abingdon Dr", "OCM(50)", "CRMU/X"),
    # Both lots move from CDX to CRMU-X, though the layer shows 710 Madison as RB.
    Rezoning("5621", "054.04-08-04", "732 N Washington St", "CDX", "CRMU/X"),
    Rezoning("5621", "054.04-08-03", "710 Madison St", "RB", "CRMU/X"),
    Rezoning("5645", "064.03-05-45", "1019 Cameron St", "CL", "CD"),
)


def zoning_key(label) -> str | None:
    """Standardize labels from the parcel and zoning layers, including planned districts."""
    if not isinstance(label, str) or not label.strip():
        return None
    key = label.strip().upper()
    if key.startswith("CDD #"):
        return key.replace("CDD #", "CDD#", 1)
    if key in {"R20", "R12", "R8", "R5", "R2-5"}:
        return f"R-{key[1:]}"
    return key.replace(" ", "-")


def normalize_zone(label) -> str | None:
    """Return the standardized label for an ordinary zone with rules."""
    zone = zoning_key(label)
    return zone if zone in ZONES else None


def rules_for(zone: str, in_historic_district: bool) -> ZoneRules:
    """Pick the rule set for a zone, honoring the historic district swap."""
    if zone == "RB" and in_historic_district:
        return RB_HISTORIC
    return ZONES[zone]
