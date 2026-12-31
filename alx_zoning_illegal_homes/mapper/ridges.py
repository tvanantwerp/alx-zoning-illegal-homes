"""Tell which way a roof's ridge runs, and whether its slope fits the neighbors'.

RM, and houses and townhouses in CD, allow 45 ft instead of 35 ft "if the
ridge line of the roof is parallel to the street and the slope of the roof is
compatible with neighboring buildings" (sections 3-1106(D) and 4-506(C)).
Both come from the roof faces the laser scan shows (see `scan.faces`).

The ordinance doesn't say how steep is compatible, so a slope can only raise
a question about a home, never fail it. All directions here are in degrees
counterclockwise from east. A line's runs from 0 to 180, since it has no
front or back.
"""
import math

import numpy as np
import shapely
from shapely.ops import linemerge

from alx_zoning_illegal_homes.scan.faces import FLAT_SLOPE

# A face's edge is part of the ridge when both its ends are this close to the
# peak, in feet, and it runs within this many degrees of level.
NEAR_PEAK = 2.0
LEVEL_EDGE = 35.0
# The shortest ridge worth trusting, in feet. The narrowest rowhouses are about 11 ft wide.
MIN_RIDGE = 8.0
# Two stretches of ridge this close in direction, in degrees, count together.
SAME_LINE = 20.0
# With this much ridge in another direction, as a share of the longest, a roof
# has no one direction.
MAX_CROSSING_RIDGE = 0.5
# Another ridge leaves it unclear which one counts when it is up to this far below the
# main one, in feet, and its face is at least this large a share of the main ones'.
OTHER_RIDGE_DROP = 5.0
MIN_OTHER_SHARE = 0.25
# Two sides meet at a ridge when their tops are this close in height and their edges
# this close together, in feet. Two homes' heights are taken from their own ground.
SAME_RIDGE_RISE = 4.0
SAME_RIDGE_GAP = 4.0
# A ridge this close to a street's direction, in degrees, is parallel to it, and one
# this close to square with it runs across. Few homes fall between.
STREET_ANGLE_SLACK = 20.0
# Stretches of a street's centerline shorter than this, in feet, say little about
# which way it runs, and wiggles up to `STREET_WIGGLE` ft are smoothed out.
MIN_STRETCH = 10.0
STREET_WIGGLE = 1.0
# A roof this much steeper or gentler than every neighbor's, in degrees, may not
# be compatible. It is about the step from 6 to 9 inches of rise per foot.
SLOPE_GAP = 10.0

ALONG, ACROSS = "along", "across"


def angle_between(one: float, other: float) -> float:
    """The angle between two lines' directions, from 0 to 90 degrees."""
    apart = abs(one - other) % 180
    return min(apart, 180 - apart)


def _ridge_length(face, peak: float) -> float:
    """How much of a face's top edge lies at the peak, in feet."""
    turn = math.radians(face.uphill)
    uphill = np.array([math.cos(turn), math.sin(turn)])
    steepest = math.sin(math.radians(LEVEL_EDGE))
    length = 0.0
    for part in shapely.get_parts(face.shape):
        for ring in (part.exterior, *part.interiors):
            corners = np.array(ring.coords)
            for start, end in zip(corners, corners[1:]):
                step = (end - start)[:2]
                size = np.linalg.norm(step)
                if (min(start[2], end[2]) < peak - NEAR_PEAK or not size
                        or abs(step @ uphill) > steepest * size):
                    continue
                past = (start + end)[:2] / 2 + uphill / 2
                if not shapely.contains_xy(part, *past):
                    length += size
    return length


def ridge_direction(faces: list, peak: float) -> float | None:
    """The direction of the ridge that some sloped faces meet at, or None when there isn't one.

    `faces` are those that reach the peak. They are measured whole, since the
    part of a home they cover may be only a few feet wide. A pyramid roof
    comes to a point, and a roof with cross gables as high as its main one
    has ridges both ways, so neither has a direction.
    """
    if not faces:
        return None
    ridges = sorted(((_ridge_length(face, peak), (face.uphill + 90) % 180)
                     for face in faces), reverse=True)
    direction = ridges[0][1]
    longest = sum(length for length, angle in ridges
                  if angle_between(angle, direction) <= SAME_LINE)
    crossing = sum(length for length, _ in ridges) - longest
    if ridges[0][0] < MIN_RIDGE or crossing > MAX_CROSSING_RIDGE * longest:
        return None
    return direction


def has_other_ridge(faces: list, main: list, ridge: float, peak: float) -> bool:
    """Whether a roof has a sizeable second ridge that runs another way than its main one.

    `faces` are the whole home's and `main` those that reach its peak.
    Any level top edge near the peak counts, though some only meet a wall.
    """
    along = sum(face.shape.area for face in main
                if angle_between(face.uphill + 90, ridge) <= SAME_LINE)
    return any(angle_between(face.uphill + 90, ridge) > SAME_LINE
               and face.slope >= FLAT_SLOPE and face.top >= peak - OTHER_RIDGE_DROP
               and face.shape.area >= MIN_OTHER_SHARE * along
               and _ridge_length(face, face.top) >= MIN_RIDGE for face in faces)


def has_both_sides(main: list, neighbors: list, ridge: float) -> bool:
    """Whether a roof slopes down on both sides of its ridge, counting an attached neighbor's half.

    `main` are the faces that reach its peak and `neighbors` the faces of
    attached homes' roofs. A roof with one side may lean on a taller
    neighbor's wall, and its top edge is then no ridge.
    """
    sides = [face for face in main if angle_between(face.uphill + 90, ridge) <= SAME_LINE]
    return any(abs((face.uphill - other.uphill) % 360 - 180) <= SAME_LINE
               and abs(face.top - other.top) <= SAME_RIDGE_RISE
               and face.shape.distance(other.shape) <= SAME_RIDGE_GAP
               for face in sides for other in [*sides, *neighbors])


def line_angles(street) -> list[float]:
    """The direction of each straight stretch of a street's centerline or a front lot line.

    A lot can face a street on both sides of a bend, so there may be several.
    """
    line = linemerge(street) if street.geom_type == "MultiLineString" else street
    steps = np.vstack([np.diff(shapely.get_coordinates(part.simplify(STREET_WIGGLE)), axis=0)
                       for part in shapely.get_parts(line)])
    lengths = np.linalg.norm(steps, axis=1)
    long = steps[lengths >= min(MIN_STRETCH, lengths.max())]
    return (np.degrees(np.arctan2(long[:, 1], long[:, 0])) % 180).tolist()


def ridge_and_streets(ridge: float | None, streets: list[float]) -> str | None:
    """Whether a ridge runs along a street, across every street, or None when it isn't clear.

    `streets` are the directions of the streets the lot faces. On a corner
    lot, or where a street bends, the ridge may run along any of them, since
    the ordinance only says "the street".
    """
    if ridge is None or not streets:
        return None
    angles = [angle_between(ridge, street) for street in streets]
    if min(angles) <= STREET_ANGLE_SLACK:
        return ALONG
    return ACROSS if min(angles) >= 90 - STREET_ANGLE_SLACK else None


def neighbors_slope_range(slope: float | None, neighbors: list[float]) -> tuple[float, float] | None:
    """The neighbors' gentlest and steepest slopes when a roof's stands out from them, else None.

    A slope between the neighbors' own is taken to fit. Flat roofs count as a
    slope of 0, so a gentle roof fits in among them. With no sloped roof
    nearby, there is nothing to compare with.
    """
    if slope is None or not neighbors:
        return None
    low, high = min(neighbors), max(neighbors)
    if not high:
        return None
    return None if low - SLOPE_GAP <= slope <= high + SLOPE_GAP else (low, high)
