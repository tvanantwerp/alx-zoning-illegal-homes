"""Shared setup for tests that check made-up lots."""
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from alx_zoning_illegal_homes.mapper.checks import BlockFaceLot, Home, LotFacts, check_lot
from alx_zoning_illegal_homes.mapper.lot_lines import classify
from alx_zoning_illegal_homes.mapper.rules import ZONES
from alx_zoning_illegal_homes.scan.faces import Face

MAIN = ("MAIN", LineString([(-300, -25), (500, -25)]))
# Unless a test says otherwise, a lot sits among much bigger lots, so an
# undersized lot in R-20 to R-2-5 still fails the rule for undersized lots.
BIG_BLOCK_FACE = (BlockFaceLot(area=1e6, width=1e3, frontage=1e3),)


def check(lot, home, zone, home_type="single", neighbors=None, attached=None,
          height=20, floor_area=1000, units=1, rules=None, streets=(), all_buildings=None,
          sections=(), year_built=None, historic=False, near_eisenhower=False, stories=None,
          height_map=None, retail=None, row=None, outbuildings=(), street_setbacks=None,
          townhouse_development=None, residential_abutters=None, alleys=None,
          block_face_lots=BIG_BLOCK_FACE, roof=(), neighbor_slopes=(), address_street="MAIN",
          attached_roofs=()):
    """Check one lot holding one home, fronting Main St to its south.

    Pass `rules` to use those instead of the zone's own, `streets` to add
    (name, centerline) pairs beside Main St, as for a corner lot, and
    `sections` to give the home roof sections as (shape, height) pairs, and
    `stories` to give its number of stories.
    `year_built` is the year the oldest home went up, `historic` puts the
    lot in a historic district, and `near_eisenhower` puts it within
    1,000 ft of Eisenhower Avenue. `height_map` is the height district
    map's rule for the lot and `retail` whether the home has ground floor shops.
    `row` is the TownhouseRow the home stands in. `outbuildings` are the
    lot's garages and sheds, as Outbuildings indexing into `all_buildings`.
    `street_setbacks` holds section 7-1006 setbacks keyed by street name.
    `block_face_lots` are the same-zone neighbors the rule for undersized
    lots compares with, as BlockFaceLots. `roof` holds the home's roof faces
    from the laser scan, as `scan.faces.Face`s, and `neighbor_slopes` the
    slopes of nearby roofs, in degrees. `attached_roofs` holds the roof faces
    of the homes in `attached`. `address_street` is the street in
    the lot's address.
    """
    facts = LotFacts(
        shape=lot,
        area=lot.area,
        rules=rules if rules is not None else ZONES[zone],
        home_type=home_type,
        homes=[Home(shape=home, height=height, floor_area=floor_area,
                    sections=list(sections), stories=stories,
                    ground_floor_retail=retail, roof=list(roof))],
        lines=classify(lot, neighbors, [MAIN, *streets], address_street),
        units=units,
        all_buildings=[home] if all_buildings is None else all_buildings,
        attached_neighbors=attached,
        residential_abutters=residential_abutters,
        year_built=year_built,
        in_historic_district=historic,
        near_eisenhower_avenue=near_eisenhower,
        height_map=height_map,
        row=row,
        townhouse_development=townhouse_development,
        outbuildings=list(outbuildings),
        street_setbacks=street_setbacks or {},
        alleys=alleys,
        block_face_lots=list(block_face_lots),
        neighbor_slopes=list(neighbor_slopes),
        attached_roofs=list(attached_roofs),
    )
    findings = check_lot(facts)
    return {reason.kind for reason in findings.reasons}, findings


def between_neighbors(lot):
    """Lots on both sides and behind, so every edge but the front is shared."""
    x0, y0, x1, y1 = lot.bounds
    return unary_union([box(x0 - 80, y0, x0, y1), box(x1, y0, x1 + 80, y1),
                        box(x0 - 80, y1, x1 + 80, y1 + 100)])


def flat_face(shape, top, slope=0.0, **extra):
    """A roof face over a box at one height, whatever slope it claims."""
    corners = [(x, y, top) for x, y in shape.exterior.coords[:-1]]
    return Face(Polygon(corners), slope, 0.0, top, top, **extra)


def gable_faces(shape, eaves, peak, slope=35.0, ridge="north", **extra):
    """The two faces of a gable roof over a box.

    Its ridge runs from south to north, or from west to east when `ridge` is "east".
    """
    x0, y0, x1, y1 = shape.bounds
    if ridge == "east":
        middle = (y0 + y1) / 2
        south = Polygon([(x0, y0, eaves), (x0, middle, peak), (x1, middle, peak), (x1, y0, eaves)])
        north = Polygon([(x0, y1, eaves), (x0, middle, peak), (x1, middle, peak), (x1, y1, eaves)])
        return [Face(south, slope, 90.0, eaves, peak, **extra),
                Face(north, slope, 270.0, eaves, peak, **extra)]
    middle = (x0 + x1) / 2
    west = Polygon([(x0, y0, eaves), (middle, y0, peak), (middle, y1, peak), (x0, y1, eaves)])
    east = Polygon([(x1, y0, eaves), (middle, y0, peak), (middle, y1, peak), (x1, y1, eaves)])
    return [Face(west, slope, 0.0, eaves, peak, **extra),
            Face(east, slope, 180.0, eaves, peak, **extra)]
