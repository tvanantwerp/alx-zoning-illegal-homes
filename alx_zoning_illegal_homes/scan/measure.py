"""Work out one building's height from laser scan points.

A laser pulse that meets a tree often carries on through the leaves, but
none gets through a roof. So the lowest point over each small square of a
building is most likely its roof, and anything higher is most likely a
branch. The steps are:

1. The ground is the middle height of the points marked as ground in a ring
   just outside the building.
2. The building's outline, pulled in a little to leave out walls, gutters
   and small drawing errors, is cut into small squares. Each square keeps
   the lowest point that ended its pulse.
   Near an edge, slanted pulses slip under the roof and hit the ground, so
   a square counts as roof when most of its points are well above the
   ground, and its lowest point is picked from those.
3. Squares join into one surface where the step between them is small. The
   biggest surface is the roof. Branches that no pulse got through are cut
   off from it by a jump.
4. The roof's top is close to its highest square. Taking the very highest
   would let one stray point decide.

The reading is only trusted when points cover most of the building, nearly
all of its squares count as roof, and most of them join into one smooth
surface. A building put up after the scan shows bare ground. One hidden under
a thick tree shows a ragged surface. A house with several roof levels often
has no one surface that covers most of it, so many houses get no height here.
"""
from dataclasses import dataclass

import numpy as np
import shapely

from alx_zoning_illegal_homes.scan.tiles import GROUND

# Distances and heights are in feet.
RING_INNER, RING_OUTER = 1.0, 10.0
MIN_GROUND_POINTS = 5
EDGE_TRIM = 1.5
SQUARE = 1.5
MIN_SQUARES = 6
# Anything lower than this over the ground isn't a roof.
MIN_ROOF_HEIGHT = 4.0
# The tallest step between neighboring squares of one roof. A 45 degree roof
# rises 1.5 ft from one square to the next. Branches jump by more.
MAX_STEP = 1.6
TOP_PERCENTILE = 95
MIN_COVERED = 0.6
MIN_RAISED = 0.85
MIN_WHOLE = 0.8
MAX_ROUGHNESS = 0.35

CLEAR = "clear"
NO_GROUND = "no ground nearby"
FEW_POINTS = "too few points"
NOT_THERE = "no building there"
NO_CLEAR_ROOF = "no single clear roof"


@dataclass
class Measurement:
    """What the scan says about one building.

    `reading` is "clear", or a few words saying why the height isn't
    trusted. `height` is the roof's top above the ground, and is None unless
    the reading is clear. `ground` is feet above sea level. `squares` counts
    the squares measured, `covered` is their share of the building, `raised`
    is the share of them that count as roof, and `whole` is the share of
    those in the biggest surface. `roughness` is how far a typical square
    stands from its neighbors, in feet.
    """

    reading: str
    height: float | None = None
    ground: float | None = None
    squares: int = 0
    covered: float = 0.0
    raised: float = 0.0
    whole: float = 0.0
    roughness: float | None = None


def _roof_by_square(points: np.ndarray, inside, ground: float) -> tuple[np.ndarray, int]:
    """Lay squares over `inside` and find the roof's height above `ground` in each.

    Returns the grid, blank where a square has no points or mostly low ones,
    and how many squares had any points.
    """
    west, south, east, north = inside.bounds
    columns = int((east - west) // SQUARE) + 1
    rows = int((north - south) // SQUARE) + 1
    row = ((points[:, 1] - south) // SQUARE).astype(int)
    column = ((points[:, 0] - west) // SQUARE).astype(int)
    height = points[:, 2] - ground
    high = height >= MIN_ROOF_HEIGHT
    grid = np.full((rows, columns), np.inf)
    np.minimum.at(grid, (row[high], column[high]), height[high])
    counts = np.zeros((2, rows, columns))
    np.add.at(counts, (high.astype(int), row, column), 1)
    grid[counts[1] <= counts[0]] = np.nan
    return grid, int((counts.sum(axis=0) > 0).sum())


def _middle_of_neighbors(grid: np.ndarray) -> np.ndarray:
    """The middle height of the up to eight squares around each square."""
    padded = np.pad(grid, 1, constant_values=np.nan)
    around = [padded[1 + down:padded.shape[0] - 1 + down, 1 + over:padded.shape[1] - 1 + over]
              for down in (-1, 0, 1) for over in (-1, 0, 1) if (down, over) != (0, 0)]
    stacked = np.stack(around)
    blank = np.isnan(stacked).all(axis=0)
    stacked[:, blank] = 0
    middle = np.nanmedian(stacked, axis=0)
    middle[blank] = np.nan
    return middle


def _largest_surface(grid: np.ndarray) -> np.ndarray:
    """Mark the biggest patch of squares joined by steps no taller than MAX_STEP."""
    unseen = set(zip(*np.nonzero(~np.isnan(grid))))
    largest = []
    while unseen:
        waiting = [unseen.pop()]
        patch = []
        while waiting:
            row, column = waiting.pop()
            patch.append((row, column))
            for down in (-1, 0, 1):
                for over in (-1, 0, 1):
                    near = (row + down, column + over)
                    if near in unseen and abs(grid[near] - grid[row, column]) <= MAX_STEP:
                        unseen.remove(near)
                        waiting.append(near)
        largest = max(largest, patch, key=len)
    marked = np.zeros(grid.shape, dtype=bool)
    if largest:
        marked[tuple(np.transpose(largest))] = True
    return marked


def measure(outline, points: np.ndarray) -> Measurement:
    """Measure one building from the points around it.

    `outline` is in feet. `points` has a row for each point: x, y and
    height in feet, the kind of point, and whether it ended its pulse, as
    `tiles.read_points` returns them.
    """
    ring = outline.buffer(RING_OUTER).difference(outline.buffer(RING_INNER))
    ground_points = points[points[:, 3] == GROUND]
    near = ground_points[shapely.contains_xy(ring, ground_points[:, 0], ground_points[:, 1])]
    if len(near) < MIN_GROUND_POINTS:
        return Measurement(NO_GROUND)
    ground = float(np.median(near[:, 2]))

    inside = outline.buffer(-EDGE_TRIM)
    if inside.is_empty:
        return Measurement(FEW_POINTS, ground=ground)
    ended = points[points[:, 4] == 1]
    over = ended[shapely.contains_xy(inside, ended[:, 0], ended[:, 1])]
    if len(over) == 0:
        return Measurement(FEW_POINTS, ground=ground)
    grid, measured = _roof_by_square(over, inside, ground)
    is_roof = ~np.isnan(grid)
    covered = min(measured * SQUARE ** 2 / inside.area, 1.0)
    raised = float(is_roof.sum() / measured)
    roof = _largest_surface(grid)
    whole = float(roof.sum() / max(is_roof.sum(), 1))
    step = np.abs(grid - _middle_of_neighbors(np.where(roof, grid, np.nan)))[roof]
    step = step[~np.isnan(step)]
    roughness = float(np.median(step)) if len(step) else None
    found = Measurement(CLEAR, None, ground, measured, covered, raised, whole, roughness)
    if raised < MIN_RAISED:
        found.reading = NOT_THERE
    elif measured < MIN_SQUARES or covered < MIN_COVERED or roughness is None:
        found.reading = FEW_POINTS
    elif whole < MIN_WHOLE or roughness > MAX_ROUGHNESS:
        found.reading = NO_CLEAR_ROOF
    else:
        found.height = float(np.percentile(grid[roof], TOP_PERCENTILE))
    return found
