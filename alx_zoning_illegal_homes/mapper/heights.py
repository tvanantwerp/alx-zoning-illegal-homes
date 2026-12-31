"""Estimate a building's height the way the zoning ordinance measures it.

The ordinance's definition of building height (section 2-154) measures a
flat roof at its top, but a gable or hip roof only halfway between the eaves
and the ridge. Two sources feed the estimate:

1. A federal laser scan from December 2022 shows each home's roof as a set
   of flat faces (see `scan.roofs`). Where its reading is clear, each part of
   the home is measured from the faces over it (see `measured_roof`).
2. Elsewhere, and for homes built since, the map uses the city's 3D building
   layer. That gives only the top of each roof, the peak, so the map has to
   guess the roof's shape and where its eaves are.

The rest of this describes the guess.

The 3D layer splits a building into blocks (the main house, a wing, a
porch), each drawn as a flat-topped box as tall as its highest point. The
boxes don't show a roof's slope, so they can't tell a flat roof from a
pitched one on their own. They do give each block its own peak, so each
block is estimated on its own: a low wing gets its own eaves, not the main
house's. The guess for each block goes like this:

- Apartment buildings with five or more full stories, or no reported story
  count, are taken to have flat roofs. Smaller apartment buildings with a
  story count use the same estimate as houses.
- Otherwise the eaves are put at about 10 ft per full story, plus 2 ft for
  a ground floor raised above the ground, using the city's count of
  stories. Half and quarter stories are rooms tucked under the roof, so
  they don't raise the eaves. A block too low to hold every story gets as
  many as fit under its peak.
- A roof that rises only a few feet above those eaves is taken as flat.
  Anything taller is taken as a gable or hip roof and measured halfway up.
- Home roofs rarely rise more than about 15 ft. When the stories leave a
  taller roof than that (a one-story house with a 35 ft peak), the story
  count is probably short, so the eaves are put 15 ft below the peak.
- When the city has no story count, the roof is taken as pitched and
  measured at a fixed share of its peak, but never more than half of that
  15 ft below it.

Gambrel and mansard roofs, which the ordinance measures higher, and wide
dormers, which in some zones move the measurement up, can't be seen in the
city's data. Every pitched roof is treated as a gable or hip roof.
"""
import math
from dataclasses import dataclass, field, replace

import numpy as np
import shapely
from shapely.ops import unary_union

from alx_zoning_illegal_homes.scan.faces import FLAT_SLOPE

from .ridges import ridge_direction

# Roof pieces smaller than this, in square feet, are dropped as slivers.
MIN_PART_AREA = 5.0
# A story's height, floor to floor, in feet.
STORY_HEIGHT = 10.0
# How far a ground floor usually sits above the ground, in feet.
FIRST_FLOOR_RISE = 2.0
# Use the house roof estimate for apartment buildings below this many full stories.
TALL_APARTMENT_STORIES = 5
# A roof rising no more than this above the estimated eaves is taken as
# flat. It covers the parapet up to 3 ft that the ordinance leaves out of a
# flat roof's height, and stories that run a little taller than estimated.
FLAT_ROOF_RISE = 4.0
# A home's roof rarely rises more than this above its eaves, in feet. When
# the story count puts the eaves lower, the eaves are raised to this far
# below the peak.
MAX_ROOF_RISE = 15.0
# With nothing better known, a pitched roof's height is taken as this share
# of its peak.
PITCHED_SHARE = 0.85
# Section 6-403(B)(3) permits up to three 15-foot rooftop penthouses by right.
MAX_ROOFTOP_RISE = 15.0
MAX_ROOFTOP_PARTS = 3
# Geometry used to identify likely rooftop equipment in the 3D layer.
MAX_ROOFTOP_SHARE = 0.25
ROOF_EDGE_TOLERANCE = 1.0

# How the scan's roof faces are read. Pieces of a face smaller than this, in
# square feet, say little about a part's roof.
MIN_FACE_AREA = 12.0
# The least share of a part that faces must cover for the scan to speak for it.
MIN_MEASURED_SHARE = 0.5
# The city's outlines of a home's parts are a few feet off, so a strip of the
# main roof can lie over a low wing. A piece is such a strip when it is less
# than this share of its whole face and covers less than half of the part.
MAX_SPILL = 0.25
# The highest faces set a part's peak once they cover this much of it.
# Anything smaller is a chimney or a stair tower.
MIN_PEAK_SHARE = 0.15
SAME_PEAK = 2.0
# A sloped face whose eaves are this far above those of a bigger face on the
# same side is a dormer or an upper level, so its eaves aren't the roof's.
UPPER_EAVES = 4.0
SAME_SIDE = 20.0
# A side this much gentler, in degrees, than one facing the same way or the
# opposite way with eaves that much lower may be one wide dormer.
GENTLER_BY = 8.0
# A lower slope this steep, in degrees, under a gentler one makes a gambrel
# roof. Sides this steep under a flat top make a mansard roof; gentler ones
# are common on hip roofs cut off by a flat deck.
STEEP_SLOPE = 45.0
MANSARD_SLOPE = 55.0
# How far below the steep sides' tops, in feet, the flat top of a mansard may read.
MANSARD_DECK_DROP = 1.0
# When the top of a roof is mostly flat but at least this much of it slopes,
# it could be read either way.
MIXED_SHARE = 0.25
STEEPER_BY = 15.0
# In the zones section 2-154(D) names, dormers count when wider than 30% of the
# roof. The scan's widths are good to a foot or two for each dormer, so the map
# is only sure of the answer outside this range.
SURELY_NARROW_DORMERS, SURELY_WIDE_DORMERS = 0.20, 0.45
# Two sides this steep, in degrees, that face opposite ways and meet at a ridge
# make a gable, however gentle. Any other slope between GENTLE_SLOPE and
# `FLAT_SLOPE` could be called flat or sloped.
GENTLE_GABLE = 5.0
GENTLE_SLOPE = 7.0
MIN_GABLE_SIDE = 0.2
# A flat deck may sit this far below the peak, in feet, behind a sloped rim.
MAX_DECK_DROP = 8.5
# A raised piece smaller than this, in square feet, over the building's peak is
# a chimney or tower, even when it covers much of one lot's slice of a building.
MAX_TOWER_AREA = 150.0
# The city's and the scan's peaks are both shown when further apart than this.
PEAKS_AGREE = 2.0

FLAT, PITCHED, UNKNOWN = "flat", "pitched", "unknown"


@dataclass
class OtherReading:
    """Another height the ordinance can be read as giving a roof, in feet, and why.

    `flat` means that under this reading the roof is a flat one, so a zone's
    lower limit for flat roofs applies.
    """

    height: float
    why: str
    flat: bool = False


@dataclass
class RoofHeight:
    """One roof's peak and its height as the ordinance measures it, in feet.

    `shape` is "flat", "pitched", or "unknown" for a stories-only estimate. `why` is a plain-language sentence
    saying how the shape and eaves were guessed. `eaves` is the estimated
    height of the eaves, or None when it wasn't estimated (a flat roof
    with no story count). `outline` is the part of the building under
    this roof. `measured` is True when the laser scan shows the roof itself,
    rather than a guess. `other_readings` are the other heights the
    ordinance can be read as giving it. `dormer_share` is the width of its
    dormers as a share of the roof's, on the side where that is greatest.
    `ridge_faces` are the measured faces that rise to its ridge, left empty
    where they cover too little of the home to speak for its roof.
    """

    peak: float
    height: float
    shape: str
    why: str
    eaves: float | None = None
    outline: object = None
    measured: bool = False
    other_readings: list[OtherReading] = field(default_factory=list)
    dormer_share: float = 0.0
    ridge_faces: list = field(default_factory=list)

    @property
    def ridge(self) -> float | None:
        """Which way its ridge runs, in degrees counterclockwise from east.

        None when that is unclear, or when the roof could be called flat.
        """
        if any(reading.flat for reading in self.other_readings):
            return None
        return ridge_direction(self.ridge_faces, self.peak)

    @property
    def slope(self) -> float | None:
        """How steep the faces along its ridge are, in degrees, or None when not measured."""
        if not self.ridge_faces:
            return None
        return _weighted([face.slope for face in self.ridge_faces],
                         [face.shape.area for face in self.ridge_faces])

    @property
    def rise(self) -> float | None:
        """How far the roof rises above its eaves, or None when the eaves aren't known."""
        return None if self.eaves is None else self.peak - self.eaves


@dataclass
class BuildingHeight:
    """A building's height as the ordinance measures it, with each roof part's own.

    The building's height is that of its tallest part as the ordinance
    measures it; its peak is the highest point of any part. The shape, the
    reason and the eaves are those of the tallest part. `city_peak` is the
    peak in the city's 3D data when the laser scan's was used instead.
    """

    parts: list[RoofHeight] = field(default_factory=list)
    city_peak: float | None = None

    @property
    def tallest(self) -> RoofHeight:
        """The part with the greatest height as the ordinance measures it."""
        return max(self.parts, key=lambda part: (part.height, part.peak))

    @property
    def peak(self) -> float:
        return max(part.peak for part in self.parts)

    @property
    def height(self) -> float:
        return self.tallest.height

    @property
    def shape(self) -> str:
        return self.tallest.shape

    @property
    def why(self) -> str:
        return self.tallest.why

    @property
    def eaves(self) -> float | None:
        return self.tallest.eaves

    @property
    def measured(self) -> bool:
        """Whether the laser scan, not a guess, gives the tallest part's height."""
        return self.tallest.measured

    @property
    def other_readings(self) -> list[OtherReading]:
        """Every other reading of any part."""
        return [reading for part in self.parts for reading in part.other_readings]


def roof_parts(outline, sections: list, height: float) -> list[tuple]:
    """Split a building outline into parts by roof height, as (shape, height) pairs.

    Sections are trimmed to the outline and merged when they share a height.
    Any piece of the outline no section covers gets `height`, the building's
    overall height. With no usable sections the whole outline is one part.
    Pieces smaller than MIN_PART_AREA are slivers where the 3D data and the
    outline don't quite line up, and are dropped.
    """
    by_height: dict[float, list] = {}
    for shape, section_height in sections:
        piece = shape.intersection(outline)
        if piece.area >= MIN_PART_AREA:
            by_height.setdefault(round(float(section_height), 1), []).append(piece)
    if not by_height:
        return [(outline, height)]
    uncovered = outline.difference(unary_union([shape for shape, _ in sections]))
    if uncovered.area >= MIN_PART_AREA:
        by_height.setdefault(height, []).append(uncovered)
    return [(unary_union(pieces), part_height)
            for part_height, pieces in sorted(by_height.items())]


def _stories_word(stories: float) -> str:
    return f"{stories:g} {'story' if stories == 1 else 'stories'}"


def roof_height(peak: float, stories: float | None = None, apartment: bool = False,
                outline=None, building_peak: float | None = None) -> RoofHeight:
    """Estimate one roof's height as the ordinance measures it, from its peak.

    `stories` is the city's count of stories for the whole building, or None
    when unknown. `apartment` marks an apartment building, whose roof is
    taken as flat when it is tall or its story count is unknown.
    `building_peak` is the peak of the whole building when
    this roof covers only part of it: a lower part holds only as many full
    stories as fit under its own peak. See the module's description for how
    the guess is made.
    """
    peak = float(peak)
    if apartment and not stories:
        return RoofHeight(peak, peak, FLAT, (
            "City records don't say how many stories this apartment building has. "
            "The map assumes a flat roof and measures it at the top."),
            outline=outline)
    if apartment and stories >= TALL_APARTMENT_STORIES:
        return RoofHeight(peak, peak, FLAT, (
            f"City records give this apartment building {_stories_word(stories)}. "
            "The map assumes a flat roof for a building this tall and measures it at the top."),
            outline=outline)
    if stories:
        full_stories = math.floor(stories)
        counted = f"City records give it {_stories_word(stories)}"
        if building_peak is not None and peak < building_peak:
            fit = math.floor((peak - FIRST_FLOOR_RISE) / STORY_HEIGHT)
            if fit < full_stories:
                full_stories = fit
                counted = (f"This lower part of the home has room for "
                           f"{_stories_word(max(fit, 0))} under its roof")
        if full_stories < 1:
            return RoofHeight(peak, peak, FLAT, (
                "This part is too low to hold a full story under a sloped roof, so it "
                "is measured at the top."), outline=outline)
        eaves = FIRST_FLOOR_RISE + STORY_HEIGHT * full_stories
        rise = peak - eaves
        if rise <= FLAT_ROOF_RISE:
            return RoofHeight(peak, peak, FLAT, (
                f"{counted}, which reach nearly to the top, so the roof looks flat and "
                "is measured at the top."), eaves=eaves, outline=outline)
        if rise <= MAX_ROOF_RISE:
            placed = (f"{counted}, so its eaves are probably about {eaves:.0f} ft up, at "
                      f"about {STORY_HEIGHT:.0f} ft per full story.")
        else:
            eaves = peak - MAX_ROOF_RISE
            placed = (f"{counted}, which would leave a roof taller than homes usually "
                      "have, so the count is probably short. The map puts the eaves "
                      f"{MAX_ROOF_RISE:.0f} ft below the peak, about {eaves:.0f} ft up.")
        return RoofHeight(peak, (eaves + peak) / 2, PITCHED, placed + (
            " The roof above them is taken as a gable or hip roof, which the zoning "
            "rules measure halfway between the eaves and the peak."),
            eaves=eaves, outline=outline)
    height = max(PITCHED_SHARE * peak, peak - MAX_ROOF_RISE / 2)
    return RoofHeight(peak, height, PITCHED, (
        "City records don't say how many stories it has. "
        "Like most homes, it is taken to have a gable or hip roof, which the zoning "
        "rules measure halfway between the eaves and the peak; the map counts "
        f"{PITCHED_SHARE:.0%} of the peak, and never more than "
        f"{MAX_ROOF_RISE / 2:.1f} ft below it."), outline=outline)


MAYBE_WIDE_DORMERS = ("The zoning rules measure a roof to its dormers when they are wider than 30% of "
                      "it, and the laser scan can't say for sure whether these are.")
DORMERS_COUNT = ("The roof has dormers, and the zoning rules can be read as measuring it halfway "
                 "between the dormers' eaves and the peak.")
SLOPES_ONE_WAY = ("The roof slopes only one way. The zoning rules measure a gable or hip roof "
                  "halfway up but don't mention this kind, so they can be read as measuring it at its "
                  "highest point.")
NEARLY_FLAT = ("The roof slopes so gently that the zoning rules can be read as measuring it at its "
               "highest point, like a flat roof.")
PARTLY_FLAT = ("The top of the roof is partly flat and partly sloped, so the zoning rules can be "
               "read as measuring it at its highest point, like a flat roof.")
SCAN_SHOWS = "A federal laser scan from December 2022 shows"


def _weighted(values, areas) -> float:
    return sum(value * area for value, area in zip(values, areas)) / sum(areas)


def _turn_between(one, other) -> float:
    """The angle between the directions two faces rise in, in degrees."""
    return abs((one.uphill - other.uphill + 180) % 360 - 180)


def _without_rooftop_faces(pieces: list[tuple], outline) -> list[tuple]:
    """Leave out small raised faces on an apartment building's flat roof.

    Section 6-403(B) allows stair towers, elevator housings and the like
    above the roofline. The limits match `_exclude_rooftop_parts`.
    """
    flat = [(face, piece) for face, piece in pieces if face.slope < FLAT_SLOPE]
    if not flat:
        return pieces
    base = max(flat, key=lambda found: found[1].area)[0]
    raised = [(face, piece) for face, piece in pieces if face.top > base.top + SAME_PEAK]
    if (not raised or sum(piece.area for _, piece in raised) > MAX_ROOFTOP_SHARE * outline.area
            or any(face.top > base.top + MAX_ROOFTOP_RISE for face, _ in raised)):
        return pieces
    islands = shapely.get_parts(unary_union([piece.buffer(ROOF_EDGE_TOLERANCE)
                                             for _, piece in raised]))
    if len(islands) > MAX_ROOFTOP_PARTS or any(
            piece.distance(outline.boundary) <= ROOF_EDGE_TOLERANCE for _, piece in raised):
        return pieces
    return [found for found in pieces if found not in raised]


def _peak_faces(pieces: list[tuple], area: float) -> tuple[float, list[tuple]]:
    """A roof's peak, and the faces that reach up to about there.

    The peak is the highest level that faces covering a fair share of the
    roof reach.
    """
    reached, peak = 0.0, 0.0
    for face, piece in sorted(pieces, key=lambda found: -found[0].top):
        reached, peak = reached + piece.area, face.top
        if reached >= MIN_PEAK_SHARE * area:
            break
    return peak, [found for found in pieces if abs(found[0].top - peak) <= SAME_PEAK]


def _width(shapes: list, uphill: float) -> float:
    """How wide some shapes are together, across the direction a face rises in."""
    coords = np.vstack([shapely.get_coordinates(shape) for shape in shapes])
    turn = math.radians(uphill)
    return float(np.ptp(coords[:, 1] * math.cos(turn) - coords[:, 0] * math.sin(turn)))


def _in_line(one, other) -> bool:
    """Whether two faces rise the same way or opposite ways."""
    turn = _turn_between(one, other)
    return turn <= SAME_SIDE or turn >= 180 - SAME_SIDE


def _gentle_faces(level: list[tuple], area: float) -> list[tuple]:
    """The faces that slope, counting gentle ones that could also be called flat."""
    def is_gable_side(face, piece):
        return (face.slope >= GENTLE_GABLE and piece.area >= MIN_GABLE_SIDE * area
                and any(other.slope >= GENTLE_GABLE and other_piece.area >= MIN_GABLE_SIDE * area
                        and _turn_between(face, other) >= 180 - SAME_SIDE
                        for other, other_piece in level))
    return [(face, piece) for face, piece in level
            if face.slope >= GENTLE_SLOPE or is_gable_side(face, piece)]


def _steep_below(face, pieces: list[tuple]) -> bool:
    """Whether a steeper face on the same side runs up to this one's low edge."""
    return any(other.slope >= max(STEEP_SLOPE, face.slope + STEEPER_BY)
               and abs(other.top - face.eaves) <= SAME_PEAK
               and _turn_between(face, other) <= SAME_SIDE for other, _ in pieces)


def _dormers(main: list[tuple], full_width: list, sloped: list[tuple]) -> list[tuple]:
    """Each side's dormers, as (share of the roof's width, their eaves' height, whether surely dormers).

    The ordinance compares the width of a side's dormers with the whole
    roof's, so the dormers on all of a side's faces are added up. A side
    that may be one wide dormer could also just be a gentler side. Faces are
    measured whole, since the part being measured may be a sliver of them.
    """
    shapes = [face.shape for face, _ in sloped]
    found, left = [], [face for face, _ in main if face.dormer_eaves is not None]
    while left:
        side = [face for face in left if _turn_between(left[0], face) <= SAME_SIDE]
        left = [face for face in left if face not in side]
        widths = [face.dormer_width for face in side]
        found.append((min(sum(widths) / _width(shapes, side[0].uphill), 1.0),
                      _weighted([face.dormer_eaves for face in side], widths), True))
    for face, _ in full_width:
        found.append((min(_width([face.shape], face.uphill) / _width(shapes, face.uphill), 1.0),
                      face.eaves, False))
    return found


def _sloped_roof(sloped: list[tuple], pieces: list[tuple], peak: float,
                 count_dormers: bool, note: str) -> RoofHeight:
    """Measure a gable, hip or gambrel roof, or one that slopes one way (see `measured_roof`).

    `sloped` are the sloped faces that reach the peak and `pieces` all the
    faces over the part, each paired with its piece over it.
    """
    main = [(face, piece) for face, piece in sloped if not any(
        other_piece.area > piece.area and other.eaves <= face.eaves - UPPER_EAVES
        and _turn_between(face, other) <= SAME_SIDE for other, other_piece in sloped)]
    full_width = [(face, piece) for face, piece in main if any(
        _in_line(face, other) and other.eaves <= face.eaves - UPPER_EAVES
        and other.slope >= face.slope + GENTLER_BY and 2 * other_piece.area >= piece.area
        for other, other_piece in main)]
    main = [found for found in main if not any(found[0] is face for face, _ in full_width)]
    areas = [piece.area for _, piece in main]
    biggest = max(main, key=lambda found: found[1].area)[0]
    eaves = _weighted([face.eaves for face, _ in main], areas)
    height = (eaves + peak) / 2
    steep = [piece.area for face, piece in main if _steep_below(face, pieces)]
    gambrel = 2 * sum(steep) > sum(areas)
    if gambrel:
        why = (f"{SCAN_SHOWS} a gambrel roof, whose upper slope starts about {eaves:.0f} ft up. "
               "The zoning rules measure it halfway up that slope.")
    else:
        why = (f"{SCAN_SHOWS} a sloped roof with eaves about {eaves:.0f} ft up. The zoning "
               "rules measure a gable or hip roof halfway between the eaves and the peak.")
    found = RoofHeight(peak, height, PITCHED, why + note, eaves=eaves, measured=True,
                       ridge_faces=[face for face, _ in main])
    dormers = [] if gambrel else _dormers(main, full_width, sloped)
    found.dormer_share = max((share for share, _, sure in dormers if sure), default=0.0)
    if count_dormers:
        counted = [(low, share) for share, low, sure in dormers
                   if sure and share > SURELY_WIDE_DORMERS and (low + peak) / 2 > height]
        if counted:
            low, share = max(counted)
            found.height = (low + peak) / 2
            found.why = (
                f"{SCAN_SHOWS} a sloped roof with eaves about {eaves:.0f} ft up, and dormers "
                f"across about {share:.0%} of it. In this zone, dormers wider than 30% of the "
                "roof count, so it is measured halfway between the dormers' eaves, about "
                f"{low:.0f} ft up, and the peak.{note}")
        dormers = [each for each in dormers if each[0] > SURELY_NARROW_DORMERS]
    to_dormers = max(((low + peak) / 2 for _, low, _ in dormers), default=0.0)
    if to_dormers > found.height:
        found.other_readings.append(OtherReading(
            to_dormers, MAYBE_WIDE_DORMERS if count_dormers else DORMERS_COUNT))
    if (biggest.ends_high and not full_width
            and all(_turn_between(biggest, face) <= SAME_SIDE for face, _ in main)):
        found.other_readings.append(OtherReading(peak, SLOPES_ONE_WAY, flat=True))
    return found


def measured_roof(faces: list, outline, apartment: bool = False,
                  count_dormers: bool = False) -> RoofHeight | None:
    """Measure one part of a home from the laser scan's roof faces.

    `faces` are the whole building's (see `scan.faces.Face`) and `outline`
    is the part to measure. Its peak is that of the highest faces covering a
    fair share of it. With nearly all flat faces there, it is measured at the
    top. With sloped ones, it is measured halfway between their eaves and the
    peak; on a gambrel roof those are the upper slope's eaves. A mansard roof,
    whose steep sides end in a flat top, is measured at the top.
    `count_dormers` applies the rule for the zones section 2-154(D) names,
    where dormers wider than 30% of the roof move the measurement up.

    Where the ordinance could also be read as measuring the roof higher, or
    the scan can't settle which rule applies, that height is one of its
    `other_readings`: any dormers in other zones, dormers close to 30%, a
    slope that goes only one way, one so gentle it could be called flat, and
    a top that is more flat than sloped. Returns None where the faces cover
    too little of the part.
    """
    pieces = [(face, piece) for face in faces
              if (piece := face.shape.intersection(outline)).area >= MIN_FACE_AREA]
    area = sum(piece.area for _, piece in pieces)
    if not pieces or area < MIN_MEASURED_SHARE * outline.area:
        return None
    own = [(face, piece) for face, piece in pieces
           if piece.area >= min(MAX_SPILL * face.shape.area, outline.area / 2)]
    own_area = sum(piece.area for _, piece in own)
    # When strips are all there is, the part isn't a wing with a roof of its own.
    if own_area >= MIN_MEASURED_SHARE * area:
        pieces, area = own, own_area
    note = ""
    if apartment:
        kept = _without_rooftop_faces(pieces, outline)
        if len(kept) < len(pieces):
            pieces = kept
            note = (" The map treats small raised parts surrounded by this roof as rooftop "
                    "structures, which section 6-403(B) allows above the roofline.")
    peak, level = _peak_faces(pieces, area)
    level_area = sum(piece.area for _, piece in level)
    sloped = [(face, piece) for face, piece in level if face.slope >= FLAT_SLOPE]
    sloped_area = sum(piece.area for _, piece in sloped)
    could_be_flat = PARTLY_FLAT if 2 * sloped_area <= level_area else None
    if sloped_area < MIXED_SHARE * level_area:
        sloped = _gentle_faces(level, level_area)
        could_be_flat = NEARLY_FLAT
        if 2 * sum(piece.area for _, piece in sloped) <= level_area:
            return RoofHeight(peak, peak, FLAT, (
                f"{SCAN_SHOWS} a flat roof, which is measured at the top.{note}"),
                outline=outline, measured=True)
    deck = max((face.top for face, _ in level if face.slope < FLAT_SLOPE), default=0.0)
    if (deck >= max(face.top for face, _ in sloped) - MANSARD_DECK_DROP
            and _weighted([face.slope for face, _ in sloped],
                          [piece.area for _, piece in sloped]) >= MANSARD_SLOPE):
        return RoofHeight(peak, peak, FLAT, (
            f"{SCAN_SHOWS} steep sides that end in a flat top, a mansard roof, which the "
            f"zoning rules measure at the top.{note}"), outline=outline, measured=True)

    found = _sloped_roof(sloped, pieces, peak, count_dormers, note)
    lower_deck = sum(piece.area for face, piece in pieces if face.slope < FLAT_SLOPE
                     and face.eaves >= found.eaves - 1 and face.top >= peak - MAX_DECK_DROP)
    if 2 * lower_deck > area and could_be_flat is None:
        could_be_flat = PARTLY_FLAT
        found.why = (f"{SCAN_SHOWS} a mostly flat roof with a sloped edge that starts about "
                     f"{found.eaves:.0f} ft up. The map measures the edge like a gable or hip "
                     f"roof, halfway between where it starts and the peak.{note}")
    if could_be_flat:
        found.other_readings.append(OtherReading(peak, could_be_flat, flat=True))
    return replace(found, outline=outline)


def _without_small_towers(faces: list) -> list:
    """Leave out chimneys and small towers that rise above a whole building's peak.

    A building drawn across lots is cut into slices, and a small tower can
    cover much of one slice.
    """
    pieces = [(face, face.shape) for face in faces]
    area = sum(shape.area for _, shape in pieces)
    if not pieces:
        return faces
    peak, _ = _peak_faces(pieces, area)
    return [face for face in faces if face.top <= peak + SAME_PEAK
            or face.shape.area >= min(MIN_PEAK_SHARE * area, MAX_TOWER_AREA)]


def building_height(home, apartment: bool = False,
                    count_dormers: bool = False) -> BuildingHeight | None:
    """Estimate a home's height as the ordinance measures it, part by part.

    `home` is a `checks.Home`: its outline, its peak height, its 3D roof
    sections, its story count and its roof faces from the laser scan. The
    home is split into parts by roof height (see `roof_parts`). Each part is
    measured from the scan with `measured_roof` where the scan is clear, and
    otherwise estimated with `roof_height`.
    A part taller than the home's own height is a chimney, stair tower or
    similar small piece the home's height already leaves out, so it is
    lowered to that height, or to the main roof's where the scan shows both.
    On an apartment building, small raised parts enclosed by the main flat
    roof are taken as rooftop appurtenances (see `_exclude_rooftop_parts`).
    `count_dormers` is as in `measured_roof`.
    Returns None when the home's height is unknown.
    """
    split = roof_parts(home.shape, home.sections, home.height or 0)
    faces = _without_small_towers(home.roof)
    scanned = [measured_roof(faces, shape, apartment, count_dormers) if faces else None
               for shape, _ in split]
    sizeable = [roof for roof in scanned
                if roof is not None and roof.outline.area >= MIN_PEAK_SHARE * home.shape.area]
    main = max(sizeable, key=lambda roof: roof.peak, default=None)
    scan_peak = main.peak if main else None
    top = scan_peak or home.height
    estimated = []
    for (shape, peak), roof in zip(split, scanned):
        if roof is not None and main:
            if roof.peak > main.peak:
                roof = replace(main, height=min(roof.height, main.height), outline=roof.outline,
                               other_readings=[])
            estimated.append(roof)
        elif peak > 0:
            peak = min(peak, top) if top else peak
            estimated.append(roof_height(peak, home.stories, apartment, shape, building_peak=top))
        elif home.stories:
            height = home.stories * STORY_HEIGHT
            estimated.append(RoofHeight(height, height, UNKNOWN,
                                        "Height is estimated from the recorded stories. "
                                        "The roof height and shape are unknown.", outline=shape))
    if not estimated:
        return None
    for roof in estimated:
        # A small tower, or a treetop taken for a roof, says nothing about the main roof's ridge.
        over_home = sum(face.shape.intersection(home.shape).area for face in roof.ridge_faces)
        if over_home < MIN_PEAK_SHARE * home.shape.area:
            roof.ridge_faces = []
    # On a flat-roofed house or townhouse, a raised part this size is as likely
    # a rooftop room as a stair or elevator penthouse, and a room counts toward height.
    return BuildingHeight(_exclude_rooftop_parts(estimated, home.shape) if apartment
                          else estimated, city_peak=home.height if scan_peak else None)


def _exclude_rooftop_parts(parts: list[RoofHeight], footprint) -> list[RoofHeight]:
    """Estimate the rooftop appurtenance exclusion under section 6-403(B).

    The city maps heights and outlines without identifying use or construction.
    A likely appurtenance is a small raised section surrounded by the largest
    flat roof. Higher roof sections that extend to a wall count at full height.
    """
    if len(parts) < 2:
        return parts
    base = max(parts, key=lambda part: part.outline.area)
    if base.shape != FLAT:
        return parts
    candidates = {}
    max_area = MAX_ROOFTOP_SHARE * footprint.area
    boundary = footprint.boundary
    base_with_slack = base.outline.buffer(ROOF_EDGE_TOLERANCE)
    for index, part in enumerate(parts):
        rise = part.peak - base.peak
        if not 0 < rise <= MAX_ROOFTOP_RISE or part.outline.area > max_area:
            continue
        islands = shapely.get_parts(part.outline)
        if all(
            island.distance(boundary) > ROOF_EDGE_TOLERANCE
            and base_with_slack.covers(island.buffer(2 * ROOF_EDGE_TOLERANCE).difference(island))
            for island in islands
        ):
            candidates[index] = part
    count = sum(shapely.get_num_geometries(part.outline) for part in candidates.values())
    area = sum(part.outline.area for part in candidates.values())
    if not candidates or count > MAX_ROOFTOP_PARTS or area > max_area:
        return parts
    combined = replace(
        base, outline=unary_union([base.outline, *(part.outline for part in candidates.values())]),
        why=base.why + " The map treats small raised parts surrounded by this roof as "
        "rooftop structures, which section 6-403(B) allows above the roofline.")
    return [combined if part is base else part for i, part in enumerate(parts) if i not in candidates]
