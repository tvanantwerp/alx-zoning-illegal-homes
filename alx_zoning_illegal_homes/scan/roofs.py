"""Split a home's roof into flat faces, from laser scan points.

A roof is a handful of flat faces: two for a gable, four for a hip, one for
a flat roof, and a few more for each wing or dormer. The steps are:

1. The ground is the average level along the home's walls, as the ordinance
   measures height from the average finished grade.
2. The outline is cut into small squares, turned to line up with the home.
   Each square's height is the middle of the points that ended their pulse
   there. Points near the ground are left out.
3. Starting from the smoothest squares, faces grow outward for as long as
   the next square lies on the same plane.
4. Faces on one plane are joined, and slivers are shared out among their
   neighbors. So are narrow strips along the outline that stand higher than
   the roof beside them: those are a taller neighbor's roof or the wall
   between two townhouses. Treetops are dropped too: their points scatter
   through many heights, or they float far above the rest of the roof.
5. Dormers are patches that stand above a sloped face, part of the way up it.
   Each sloped face is also checked for whether anything carries on past its
   top, such as the neighbor's half of a gable.
6. Each face becomes a polygon with a height at every corner. Faces that
   meet share their corners, so the drawn roof has no gaps.

The reading is only trusted when faces cover nearly all of the home.
"""
import warnings
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon

from alx_zoning_illegal_homes.scan.faces import FLAT_SLOPE, Face
from alx_zoning_illegal_homes.scan.measure import (
    CLEAR, FEW_POINTS, NO_CLEAR_ROOF, NO_GROUND, NOT_THERE)
from alx_zoning_illegal_homes.scan.tiles import GROUND

# Distances and heights are in feet, and slopes in feet of rise per foot.
SQUARE = 1.5
# Points this far outside the outline still count, so eaves aren't cut off.
REACH = 3.0
# Anything lower than this over the ground isn't a home's roof.
MIN_ROOF_HEIGHT = 6.0

WALL_STEP = 3.0
GROUND_REACH = 8.0
GROUND_POINTS = 5
# The least share of the walls that must have ground beside them. Townhouses
# have it only at the front and back.
MIN_WALLS_WITH_GROUND = 0.15

# How well a square and its neighbors must fit one plane to start or spread a face.
# These are for a level face. Steep ones get more, since a small error in place
# makes a big one in height there (see `_steepness`).
SMOOTH = 0.35
ON_PLANE = 0.45
SAME_SLOPE = 0.28
# How closely two faces must agree to be one, and how loosely an odd square may join one.
SAME_FACE_SLOPE = 0.12
SAME_FACE_HEIGHT = 0.55
LOOSE_FIT = 1.0
MIN_FACE_SQUARES = 8
MAX_SLIVER_SQUARES = 60
# How far inside the outline a face must reach not to be a strip along its edge.
STRIP_WIDTH = 3.0
MIN_SHARE_INSIDE = 0.2
STRIP_RISE = 1.0

# A face is a treetop if fewer of its points than this lie on its plane. Nearly
# every real face has at least 60%, even with skylights.
MIN_SOLID = 0.5
# So is one that covers less of the roof than this and floats this far above the rest.
MAX_FLOATING_SHARE = 0.15
FLOATING_RISE = 10.0

DORMER_RISE = 1.0
MIN_DORMER_WIDTH = 3.5
MIN_DORMER_SQUARES = 9
# A 40 degree roof rises 1.3 ft from one square to the next.
MAX_DORMER_STEP = 1.3
# How far in from the eaves a dormer's front must stand, so that a cross gable,
# whose wall runs down to the ground, isn't taken for one.
DORMER_SETBACK = 2.5

# How far past a face's top edge to look for more roof, and how much lower it may be.
PAST_TOP = 4.5
TOP_EDGE = 1.2
SAME_ROOF_DROP = 7.0

MIN_COVERED = 0.8
MIN_RAISED = 0.75
MIN_ON_FACES = 0.6
# How much a drawn face may be simplified, and how far apart the heights of two
# faces may be at a corner for them to meet there. Faces that meet along most of
# their shared edge get more room, since a ridge may be drawn a few feet off.
SIMPLIFY = 2.0
MEET_WITHIN = 1.5
MEET_AT_MOST = 4.0
MIN_DRAWN_AREA = 4.0
CORNER_GRID = 0.1


@dataclass
class Roof:
    """What the scan says about one home's roof. `faces` is empty unless `reading` is "clear"."""

    reading: str
    ground: float | None = None
    faces: list[Face] = field(default_factory=list)
    covered: float = 0.0
    raised: float = 0.0
    on_faces: float = 0.0


@dataclass
class _Squares:
    """The outline cut into squares lined up with the home.

    `height` is blank where a square has no roof. `along` and `across` say
    where in the square that height was measured, or its center where blank.
    `corner` is the low corner of the first square. `points` are the roof
    points in the same frame.
    """

    height: np.ndarray
    along: np.ndarray
    across: np.ndarray
    corner: np.ndarray
    points: np.ndarray
    origin: np.ndarray
    direction: np.ndarray
    covered: float
    raised: float

    def centers(self) -> tuple[np.ndarray, np.ndarray]:
        """The middle of every square, in the squares' frame."""
        return np.meshgrid(*(self.corner[i] + (np.arange(self.height.shape[i]) + 0.5) * SQUARE
                             for i in (0, 1)), indexing="ij")

    def within(self, shape) -> np.ndarray:
        """Which squares have their center inside a shape on the city's grid."""
        spots = self.to_city(np.column_stack([axis.ravel() for axis in self.centers()]))
        return shapely.contains_xy(shape, spots[:, 0], spots[:, 1]).reshape(self.height.shape)

    def to_city(self, coords: np.ndarray) -> np.ndarray:
        """Turn positions in the squares' frame back to the city's grid."""
        u = self.direction
        return self.origin + coords[:, :1] * u + coords[:, 1:2] * np.array([-u[1], u[0]])

    def to_frame(self, coords: np.ndarray) -> np.ndarray:
        """Turn positions on the city's grid to the squares' frame."""
        moved = coords[:, :2] - self.origin
        u = self.direction
        return np.column_stack([moved @ u, moved @ np.array([-u[1], u[0]])])


def ground_along_walls(outline, points: np.ndarray) -> float | None:
    """The average ground level along a home's walls, or None if too little of it shows."""
    ground = points[points[:, 3] == GROUND]
    ground = ground[~shapely.contains_xy(outline.buffer(0.5), ground[:, 0], ground[:, 1])]
    if len(ground) < GROUND_POINTS:
        return None
    walls = [line.interpolate(at) for line in shapely.get_parts(outline.boundary)
             for at in np.arange(0, line.length, WALL_STEP)]
    levels = []
    for spot in shapely.get_coordinates(walls):
        away = np.hypot(ground[:, 0] - spot[0], ground[:, 1] - spot[1])
        nearest = np.argpartition(away, GROUND_POINTS - 1)[:GROUND_POINTS]
        nearest = nearest[away[nearest] <= GROUND_REACH]
        if len(nearest):
            levels.append(np.median(ground[nearest, 2]))
    if len(levels) < MIN_WALLS_WITH_GROUND * len(walls):
        return None
    return float(np.mean(levels))


def _middle_points(points: np.ndarray, spots: np.ndarray) -> tuple[np.ndarray, tuple]:
    """The middle point by height in each square, and those squares' positions.

    `spots` gives each point's square.
    """
    order = np.lexsort((points[:, 2], spots[:, 1], spots[:, 0]))
    points, spots = points[order], spots[order]
    starts = np.flatnonzero(np.r_[True, np.any(np.diff(spots, axis=0) != 0, axis=1)])
    many = np.diff(np.r_[starts, len(points)])
    return points[starts + many // 2], tuple(spots[starts].T)


def _lay_squares(outline, points: np.ndarray, ground: float) -> _Squares | None:
    # GEOS warns, harmlessly, about some outlines with nearly straight runs of points.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        corners = shapely.get_coordinates(shapely.minimum_rotated_rectangle(outline))
    sides = np.diff(corners[:3], axis=0)
    longest = sides[np.argmax(np.hypot(*sides.T))]
    direction = longest / np.hypot(*longest)
    origin = np.array(outline.centroid.coords[0])
    squares = _Squares(*[None] * 5, origin, direction, 0.0, 0.0)

    ended = points[points[:, 4] == 1]
    over = ended[shapely.contains_xy(outline.buffer(REACH), ended[:, 0], ended[:, 1])]
    if len(over) < MIN_FACE_SQUARES:
        return None
    frame = np.column_stack([squares.to_frame(over), over[:, 2] - ground])
    # A border of blank squares leaves room for faces to reach past the outline.
    low = np.floor(frame[:, :2].min(axis=0) / SQUARE) * SQUARE - 2 * SQUARE
    spots = ((frame[:, :2] - low) // SQUARE).astype(int)
    size = tuple(spots.max(axis=0) + 3)
    high = frame[:, 2] >= MIN_ROOF_HEIGHT
    counts = np.zeros((2, *size))
    np.add.at(counts, (high.astype(int), spots[:, 0], spots[:, 1]), 1)

    roof, spots = frame[high], spots[high]
    height = np.full(size, np.nan)
    squares.corner, squares.height, squares.points = low, height, roof
    squares.along, squares.across = squares.centers()
    if len(roof):
        middle, where = _middle_points(roof, spots)
        squares.along[where], squares.across[where], height[where] = middle.T
    height[counts[1] <= counts[0]] = np.nan
    inside = squares.within(outline.buffer(-SQUARE / 2))
    hit = counts.sum(axis=0) > 0
    squares.covered = float(hit[inside].mean()) if inside.any() else 0.0
    seen = inside & hit
    squares.raised = float((~np.isnan(height))[seen].mean()) if seen.any() else 0.0
    return squares


def _around(grid: np.ndarray, fill) -> np.ndarray:
    """Each square's own value and its eight neighbors', stacked."""
    padded = np.pad(grid, 1, constant_values=fill)
    rows, columns = grid.shape
    return np.stack([padded[1 + i:1 + i + rows, 1 + j:1 + j + columns]
                     for i in (-1, 0, 1) for j in (-1, 0, 1)])


def _widen(mask: np.ndarray, times: int = 1) -> np.ndarray:
    for _ in range(times):
        mask = _around(mask, False).any(axis=0)
    return mask


def _steepness(a, b):
    """How much longer a sloped face is than the ground it covers: 1 when level, 2 at 60 degrees."""
    return np.sqrt(1 + np.square(a) + np.square(b))


def _local_planes(squares: _Squares) -> tuple[np.ndarray, np.ndarray]:
    """Fit a plane to each square and its neighbors.

    Returns the two slopes, and the misfit measured square to the plane.
    """
    height = squares.height
    around = _around(height, np.nan)
    known = ~np.isnan(around)
    enough = (known.sum(axis=0) >= 6) & ~np.isnan(height)
    slopes = np.full((*height.shape, 2), np.nan)
    misfit = np.full(height.shape, np.inf)
    if enough.any():
        weights, values = known[:, enough].T.astype(float), around[:, enough].T
        values = np.where(weights > 0, values, 0)
        spots = np.stack([(_around(axis, 0.0) - axis)[:, enough].T
                          for axis in (squares.along, squares.across)] + [np.ones(weights.shape)],
                         axis=-1)
        normal = np.einsum("nk,nki,nkj->nij", weights, spots, spots) + 1e-6 * np.eye(3)
        planes = np.linalg.solve(normal, np.einsum("nk,nki->ni", values, spots)[..., None])[..., 0]
        errors = (values - np.einsum("nki,ni->nk", spots, planes)) * weights
        slopes[enough] = planes[:, :2]
        misfit[enough] = (np.sqrt((errors ** 2).sum(axis=1) / weights.sum(axis=1))
                          / _steepness(planes[:, 0], planes[:, 1]))
    return slopes, misfit


class _Faces:
    """The faces found so far: a label for each square (-1 for none) and each face's plane."""

    def __init__(self, squares: _Squares):
        self.squares = squares
        self.label = np.full(squares.height.shape, -1)
        self.planes: dict[int, tuple] = {}

    def fit(self, members) -> tuple:
        """The plane that best fits some squares."""
        s = self.squares
        x, y, z = s.along[members], s.across[members], s.height[members]
        return tuple(np.linalg.lstsq(np.column_stack([x, y, np.ones(len(x))]), z, rcond=None)[0])

    def level(self, face: int, where) -> np.ndarray:
        """The height of a face's plane at some squares, whether or not they belong to it."""
        a, b, c = self.planes[face]
        return a * self.squares.along[where] + b * self.squares.across[where] + c

    def drop(self, face: int) -> None:
        """Forget a face, leaving its squares with none."""
        self.label[self.label == face] = -1
        del self.planes[face]

    def grow(self) -> None:
        """Grow faces from the smoothest squares outward."""
        s = self.squares
        slopes, misfit = _local_planes(s)
        smooth = misfit <= SMOOTH
        for spot in np.argsort(misfit, axis=None):
            start = np.unravel_index(spot, misfit.shape)
            if not smooth[start]:
                break
            if self.label[start] < 0:
                self._grow_from(start, slopes, smooth)

    def _grow_from(self, start, slopes, smooth) -> None:
        s, face = self.squares, len(self.planes) + int(self.label.max()) + 2
        a, b = slopes[start]
        c = s.height[start] - a * s.along[start] - b * s.across[start]
        members, waiting, refit_at = [start], [start], 20
        steepness = _steepness(a, b)
        self.label[start] = face
        rows, columns = self.label.shape
        while waiting:
            row, column = waiting.pop()
            for near in ((row + i, column + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                if (not (0 <= near[0] < rows and 0 <= near[1] < columns) or self.label[near] >= 0
                        or not abs(s.height[near] - a * s.along[near] - b * s.across[near] - c)
                        < ON_PLANE * steepness):
                    continue
                if smooth[near]:
                    if (abs(slopes[near][0] - a) + abs(slopes[near][1] - b)
                            >= SAME_SLOPE * steepness ** 2):
                        continue
                    waiting.append(near)
                self.label[near] = face
                members.append(near)
            if len(members) >= refit_at:
                a, b, c = self.fit(tuple(np.transpose(members)))
                steepness = _steepness(a, b)
                refit_at = 1.5 * len(members)
        where = tuple(np.transpose(members))
        if len(members) < MIN_FACE_SQUARES:
            self.label[where] = -1
        else:
            self.planes[face] = self.fit(where)

    def join(self) -> None:
        """Join faces that lie on one plane and are close together."""
        s, joined = self.squares, True
        while joined:
            joined = False
            for one in sorted(self.planes, key=lambda face: -(self.label == face).sum()):
                if one not in self.planes:
                    continue
                near = _widen(self.label == one, 3)
                for other in sorted(set(self.label[near]) - {-1, one}):
                    mine, theirs = self.label == one, self.label == other
                    (a, b, _), (d, e, _) = self.planes[one], self.planes[other]
                    steepness = _steepness(a, b)
                    if (np.hypot(a - d, b - e) <= SAME_FACE_SLOPE * steepness ** 2
                            and np.abs(self.level(one, theirs) - s.height[theirs]).mean()
                            < SAME_FACE_HEIGHT * steepness
                            and np.abs(self.level(other, mine) - s.height[mine]).mean()
                            < SAME_FACE_HEIGHT * steepness):
                        self.label[theirs] = one
                        del self.planes[other]
                        self.planes[one] = self.fit(self.label == one)
                        joined = True

    def drop_slivers(self) -> None:
        """Drop faces too narrow to hold a square and its neighbors, such as along a ridge."""
        for face in list(self.planes):
            mine = self.label == face
            if mine.sum() < MAX_SLIVER_SQUARES and not _around(mine, False).all(axis=0).any():
                self.drop(face)

    def drop_edge_strips(self, inside: np.ndarray) -> None:
        """Drop strips along the outline that stand higher than the roof beside them.

        `inside` marks the squares well inside the outline. An outline drawn a
        few feet off takes in a strip of the neighbor's roof, and townhouses
        often have a raised wall between them. A strip that is lower, such as
        a porch roof, stays.
        """
        for face in list(self.planes):
            mine = self.label == face
            if (mine & inside).sum() >= MIN_SHARE_INSIDE * mine.sum():
                continue
            beside = _widen(mine, 2) & ~mine & (self.label >= 0) & inside
            if beside.any() and (self.level(face, beside).mean()
                                 > self.squares.height[beside].mean() + STRIP_RISE):
                self.drop(face)

    def _points_of(self) -> dict[int, np.ndarray]:
        """The points in each face's squares."""
        s = self.squares
        spots = ((s.points[:, :2] - s.corner) // SQUARE).astype(int)
        owner = self.label[spots[:, 0], spots[:, 1]]
        order = np.argsort(owner, kind="stable")
        owner, points = owner[order], s.points[order]
        return {face: points[slice(*np.searchsorted(owner, [face, face + 1]))]
                for face in self.planes}

    def _on_plane(self, face: int, points: np.ndarray) -> np.ndarray:
        """Which points lie on a face's plane."""
        a, b, c = self.planes[face]
        return (np.abs(points[:, 2] - a * points[:, 0] - b * points[:, 1] - c)
                < SAME_FACE_HEIGHT * _steepness(a, b))

    def drop_treetops(self) -> None:
        """Drop faces whose points are scattered, and small ones floating far above the rest."""
        for face, points in self._points_of().items():
            if not len(points) or self._on_plane(face, points).mean() < MIN_SOLID:
                self.drop(face)
        s = self.squares
        area = (self.label >= 0).sum()
        middle = {face: np.median(s.height[self.label == face]) for face in self.planes}
        floating, highest = 0, sorted(middle, key=middle.get, reverse=True)
        for count, (face, below) in enumerate(zip(highest, highest[1:]), start=1):
            floating += (self.label == face).sum()
            if floating >= MAX_FLOATING_SHARE * area:
                break
            if middle[face] > middle[below] + FLOATING_RISE:
                # Treetops at several heights float together above the same gap.
                for treetop in highest[:count]:
                    if treetop in self.planes:
                        self.drop(treetop)

    def share_out(self, limit: float, rounds: int, everywhere: bool = False) -> None:
        """Give squares with no face to the neighboring face that fits best.

        With `everywhere`, that includes squares with no height, which go to
        whichever neighboring face is lowest there, as an eave would be.
        """
        s = self.squares
        for _ in range(rounds):
            spare = np.argwhere((self.label < 0) & (everywhere | ~np.isnan(s.height)))
            found = []
            for row, column in spare:
                near = set(self.label[max(row - 1, 0):row + 2, max(column - 1, 0):column + 2]
                           .ravel()) - {-1}
                if not near:
                    continue
                at, known = (row, column), not np.isnan(s.height[row, column])
                fit = {face: (abs(self.level(face, at) - s.height[at])
                              / _steepness(*self.planes[face][:2])) if known
                       else self.level(face, at) for face in near}
                best = min(fit, key=fit.get)
                if everywhere or fit[best] < limit:
                    found.append((at, best))
            if not found:
                break
            for at, face in found:
                self.label[at] = face

    def edges(self) -> dict[int, tuple[float, float]]:
        """The heights of each face's low and high edges, from the points that lie on it."""
        found = {}
        for face, points in self._points_of().items():
            on = points[self._on_plane(face, points)][:, 2]
            if not len(on):
                on = self.level(face, self.label == face)
            found[face] = float(np.percentile(on, 1)), float(np.percentile(on, 99))
        return found


def _patches(mask: np.ndarray):
    """Yield each connected patch of marked squares, as indexes."""
    left = set(map(tuple, np.argwhere(mask)))
    while left:
        waiting = [left.pop()]
        patch = []
        while waiting:
            row, column = waiting.pop()
            patch.append((row, column))
            for near in ((row + i, column + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                if near in left:
                    left.remove(near)
                    waiting.append(near)
        yield tuple(np.transpose(patch))


def _is_smooth(height: np.ndarray, patch) -> bool:
    """Whether neighboring squares of a patch are about as high, unlike those of a branch."""
    alone = np.full(height.shape, np.nan)
    alone[patch] = height[patch]
    steps = np.concatenate([np.abs(np.diff(alone, axis=axis)).ravel() for axis in (0, 1)])
    steps = steps[~np.isnan(steps)]
    return bool(len(steps)) and float(np.median(steps)) <= MAX_DORMER_STEP


def _dormers_on(faces: _Faces, face: int, eaves: float, top: float) -> tuple[float, float | None]:
    """The width of a sloped face's dormers together, and their eaves' height.

    A dormer rises out of the face part of the way up and ends below its top.
    A raised patch that reaches down to the eaves is a cross gable or a wing.
    """
    s = faces.squares
    a, b, _ = faces.planes[face]
    rise = np.hypot(a, b)
    if np.degrees(np.arctan(rise)) < FLAT_SLOPE:
        return 0.0, None
    sideways = (s.across * a - s.along * b) / rise
    mine = faces.label == face
    left, right = np.percentile(sideways[mine], [1, 99])
    level = faces.level(face, ...)
    above = ((s.height > level + DORMER_RISE) & (s.height < top + 0.8)
             & (level > eaves - 1.0) & (level < top - 0.8)
             & (sideways >= left) & (sideways <= right))
    found = []
    for patch in _patches(above):
        wide = np.ptp(sideways[patch]) + SQUARE
        if (len(patch[0]) >= MIN_DORMER_SQUARES and wide >= MIN_DORMER_WIDTH
                and (level[patch].min() - eaves) / rise >= DORMER_SETBACK
                and _is_smooth(s.height, patch)):
            found.append((wide, float(np.percentile(s.height[patch], 10))))
    if not found:
        return 0.0, None
    widths, lows = np.transpose(found)
    return float(widths.sum()), float(np.average(lows, weights=widths))


def _heights_around(squares: _Squares, points: np.ndarray, ground: float) -> dict[tuple, float]:
    """The middle height in every square in and around the home, trees and neighbors included."""
    ended = points[points[:, 4] == 1]
    ended = np.column_stack([squares.to_frame(ended), ended[:, 2] - ground])
    spots = ((ended[:, :2] - squares.corner) // SQUARE).astype(int)
    middle, where = _middle_points(ended, spots)
    return dict(zip(zip(*(axis.tolist() for axis in where)), middle[:, 2].tolist()))


def _ends_high(faces: _Faces, face: int, top: float, around: dict[tuple, float]) -> bool:
    """Whether a sloped face drops off at its top edge, with no roof carrying on past it.

    `around` is from `_heights_around`.
    """
    s = faces.squares
    a, b, _ = faces.planes[face]
    rise = np.hypot(a, b)
    if np.degrees(np.arctan(rise)) < FLAT_SLOPE:
        return False
    edge = (faces.label == face) & (faces.level(face, ...) > top - TOP_EDGE)
    past = np.column_stack([s.along[edge] + PAST_TOP * a / rise,
                            s.across[edge] + PAST_TOP * b / rise])
    spots = ((past - s.corner) // SQUARE).astype(int).tolist()
    drops = [around[row, column] < top - SAME_ROOF_DROP
             for row, column in spots if (row, column) in around]
    return bool(drops) and float(np.mean(drops)) > 0.5


def _outlines(faces: _Faces, outline) -> dict[int, Polygon | MultiPolygon]:
    """Turn each face's squares into a polygon with straight sides, cut to the outline."""
    s = faces.squares
    for patch in [patch for face in faces.planes for patch in _patches(faces.label == face)]:
        if len(patch[0]) < MIN_FACE_SQUARES // 2:
            faces.label[patch] = -1
    faces.share_out(np.inf, 60, everywhere=True)
    half = SQUARE / 2
    along, across = s.centers()
    boxes = shapely.box(along - half, across - half, along + half, across + half)
    names = [face for face in faces.planes if (faces.label == face).any()]
    rough = np.array([shapely.union_all(boxes[faces.label == face]) for face in names])
    simple = shapely.coverage_simplify(rough, SIMPLIFY)
    found = {}
    for face, shape in zip(names, simple):
        placed = shapely.transform(shape, s.to_city).intersection(outline)
        # The table keeps tenths of a foot. Rounding now keeps outlines from crossing themselves.
        parts = [part for part in shapely.get_parts(shapely.set_precision(placed, CORNER_GRID))
                 if part.geom_type == "Polygon" and part.area >= MIN_DRAWN_AREA]
        if parts:
            found[face] = shapely.MultiPolygon(parts) if len(parts) > 1 else parts[0]
    return found


def _meeting_faces(corners) -> set[tuple[int, int]]:
    """Pairs of faces that meet along most of their shared edge, given each corner's heights."""
    gaps: dict[tuple, list[float]] = {}
    for heights in corners:
        for one in heights:
            for other in heights:
                if one != other:
                    gaps.setdefault((one, other), []).append(abs(heights[one] - heights[other]))
    return {pair for pair, found in gaps.items() if np.median(found) <= MEET_WITHIN}


def _raise_corners(faces: _Faces, shapes: dict, edges: dict) -> dict:
    """Give every corner a height, the same one for faces that meet there."""
    s = faces.squares
    corners: dict[tuple, dict[int, float]] = {}
    for face, shape in shapes.items():
        coords = shapely.get_coordinates(shape)
        a, b, c = faces.planes[face]
        low, high = edges[face]
        level = np.clip(s.to_frame(coords) @ np.array([a, b]) + c, low - 0.5, high + 0.5)
        for spot, height in zip(coords, level):
            corners.setdefault((round(spot[0], 1), round(spot[1], 1)), {})[face] = float(height)
    meeting = _meeting_faces(corners.values())
    for heights in corners.values():
        order = sorted(heights, key=heights.get)
        group = [order[0]]
        for face in [*order[1:], None]:
            if face is not None:
                gap = heights[face] - heights[group[-1]]
                limit = MEET_AT_MOST if (group[-1], face) in meeting else MEET_WITHIN
                if gap <= limit:
                    group.append(face)
                    continue
            shared = float(np.mean([heights[each] for each in group]))
            heights.update(dict.fromkeys(group, shared))
            group = [face]

    return {face: _with_heights(shape, lambda spot, face=face: corners[spot][face])
            for face, shape in shapes.items()}


def _with_heights(shape, height_at):
    """Rebuild a polygon with a height at each corner. `height_at` takes a rounded position."""
    def ring(line):
        return [(x, y, height_at((round(x, 1), round(y, 1)))) for x, y, *_ in line.coords]

    parts = [Polygon(ring(part.exterior), [ring(hole) for hole in part.interiors])
             for part in shapely.get_parts(shape)]
    return MultiPolygon(parts) if len(parts) > 1 else parts[0]


def measure_roof(outline, points: np.ndarray) -> Roof:
    """Split one home's roof into faces.

    `outline` is in feet on the city's grid, and `points` are as
    `tiles.read_points` returns them.
    """
    ground = ground_along_walls(outline, points)
    if ground is None:
        return Roof(NO_GROUND)
    squares = _lay_squares(outline, points, ground)
    if squares is None or squares.covered < MIN_COVERED:
        return Roof(FEW_POINTS, ground, covered=squares.covered if squares else 0.0)
    if squares.raised < MIN_RAISED:
        return Roof(NOT_THERE, ground, covered=squares.covered, raised=squares.raised)

    faces = _Faces(squares)
    faces.grow()
    faces.drop_slivers()
    faces.join()
    faces.drop_edge_strips(squares.within(outline.buffer(-STRIP_WIDTH)))
    faces.drop_treetops()
    faces.share_out(LOOSE_FIT, 4)
    roof = squares.within(outline) & ~np.isnan(squares.height)
    on_faces = float((faces.label[roof] >= 0).mean()) if roof.any() else 0.0
    found = Roof(CLEAR, ground, [], squares.covered, squares.raised, on_faces)
    if not faces.planes or on_faces < MIN_ON_FACES:
        found.reading = NO_CLEAR_ROOF
        return found

    edges = faces.edges()
    dormers = {face: _dormers_on(faces, face, *edges[face]) for face in faces.planes}
    around = _heights_around(squares, points, ground)
    ends_high = {face: _ends_high(faces, face, edges[face][1], around) for face in faces.planes}
    # This spreads the faces over blank squares, so everything else is measured first.
    shapes = _raise_corners(faces, _outlines(faces, outline), edges)
    turn = np.arctan2(squares.direction[1], squares.direction[0])
    for face, drawn in shapes.items():
        a, b, _ = faces.planes[face]
        found.faces.append(Face(
            drawn, float(np.degrees(np.arctan(np.hypot(a, b)))),
            float(np.degrees(np.arctan2(b, a) + turn) % 360), *edges[face], *dormers[face],
            ends_high[face]))
    return found
