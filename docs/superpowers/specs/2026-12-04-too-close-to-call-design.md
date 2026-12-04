# "Too close to call": a third answer for rules the map can't be sure about

## Why

The map measures from public map data, not surveys, so every check leaves
some slack for measuring error. Today anything inside that slack simply
**passes**, with a "benefit of the doubt" note. That makes the map call a lot
legal when it can't actually tell. In December 2026, 3,466 of the 10,102 lots
shown as "no problem found" (34%) passed only because of the slack. The
garage and shed exception (section 7-2501 and section 7-202(C)(2)) had the
opposite problem: it had no slack at all. So near-misses, such as a garage
0.9 ft from the line where 1 ft is needed, or 253 sq ft where 250 is
allowed, were called illegal. About 1,090 lots citywide were marked illegal
only because of a garage or shed.

The owner of the project doesn't want the map to call a building legal or
illegal when it genuinely can't tell. When a measurement is past a limit
but within the slack, the map should say **"too close to call"**.

## Goals

- Every rule check gives one of three answers where today it gives two:
  clearly passes, **too close to call**, or clearly breaks the rule.
- "Too close to call" means: the measurement is on the wrong side of the
  limit, but by no more than that check's slack. (This is the band where
  the map gives "the benefit of the doubt" today. A measurement on the
  right side of the limit is a clear pass, even when it's close.)
- Each check decides this itself, at the point where it compares a
  measurement with a limit. The slack is part of the judgment, not
  something worked out afterwards for display. This is the owner's
  explicit choice.
- The garage and shed exception gets the same slack as everything else:
  2.5 ft on setbacks, 10% on floor space, 5 ft on height. A garage that
  fits only with that slack is too close to call.
- Lots, the map, the hover panel, the pop-up drawing and the README all
  show the new answer.

## Non-goals

- The slack amounts themselves don't change: 2.5 ft on distances, 10% on
  floor space, 5 ft on height, 5% on width and frontage, 3% on lot size,
  3 points on coverage and open space, 5 ft on distances measured from a
  street's center.
- No new slack on the other side of a limit (the "either side" option was
  considered and turned down).
- No 1 ft shrink of garage outlines for roof overhangs. It was discussed
  and set aside for later.
- "Not checked" stays as it is. It means the map is missing information,
  such as a garage's doors and windows or a building's height. That's a
  different thing from a measurement too close to the limit.
- Houses drawn touching a lot line are still treated as a mapping error,
  with that yard skipped.

## Anti-goals

- A lot with a clear violation must never be softened because it also has
  close calls. It stays illegal.
- The headline number must not start counting close calls as violations.
- No silent mix: a check that applies slack but still answers only
  pass or fail, with no close-call answer, is a bug.

## Approaches considered

1. **One step at the end** turns passing rows with a number past the limit
   into close calls. This was small and consistent, but it treats the slack
   as an afterthought, and it misses checks that don't save their numbers.
2. **Each check decides for itself (chosen).** Every place that compares a
   measurement with a limit plus slack gives a three-way answer. It touches
   nearly every check, but it makes the slack an explicit part of each
   judgment and fits the existing code.
3. **The page works it out** from each lot's numbers. This was rejected:
   it misses the same checks as option 1, and it can't fill the hover panel.

## Design

### The rule result

- A new row status, `CLOSE = "close"`, in `rule_results.py`. In
  `_STATUS_RANK` it sits between `PASSES` and `FAILS`, so when several
  homes or parts are compared, a close call beats a pass and a clear break
  beats a close call.
- One shared helper does the comparison, so every check states its slack
  the same way. Something like
  `judge(measured, limit, slack, kind="min"|"max", relative=False) -> status`,
  where `relative=True` means the slack is a share of the limit (lot size,
  width, floor space). The builder picks its exact shape. Every judgment
  listed below must go through it, or through a wrapper around it.
- A close-call row's explanation says plainly what was found, replacing
  today's "benefit of the doubt" text. For example: "About 6 ft, where 7 ft
  is required. That's within the map's measuring error, so it's too close
  to call." Yard rows keep the point about roof outlines and 30 inches of
  eaves where it applies. `margin_explanation` and `explain_margin` are
  rewritten or removed to match: nothing should still describe a close
  call as passing.

### The lot result

- `Findings` gets a `close_calls: list[Reason]` beside `reasons`, using the
  same `kind` values (yards, floor_area, height, …). A check that returns
  `CLOSE` adds one plain sentence there, the way a failing check adds to
  `reasons`. The yard code's "worst per yard" bookkeeping (`record`) needs a
  close-call version so a lot gets one sentence per yard, not one per home
  part.
- Lot status, set in `analyze.py`: `"illegal"` if there are any reasons,
  otherwise `"close"` if there are any close calls, otherwise `"ok"`.
- Code that picks out checked lots by looking for `"illegal"` or `"ok"`
  must take `"close"` too: `main.py` (around lines 155, 195 and 232) and
  `lot_files.py` (around line 205). The summary counts `main.py` prints
  report close lots as their own number.
- Each record also carries `close_reasons` (the sentences) and
  `close_kinds`. Lots in planned districts carry the same for their
  ordinary-zoning results (`ordinary_close_reasons`,
  `ordinary_close_kinds`).
- Permits on file (`permits.py`): a permit that would settle a failing row
  settles a close-call row the same way, and its close-call sentence goes
  once no row of that kind is still close.
- Older lots: when the older-lot rule (section 12-1000) excuses a
  shortfall, it excuses a close call the same way (status `older_lot`).
- The "a special permit could allow this" notes (`_permit_could_allow`)
  apply to close-call rows as they do to failing ones.

### Every judgment to convert

Each of these compares a measurement with a limit plus slack, and becomes
three-way (line numbers are from `checks.py` as of commit e0cafc5):

| Check | Where |
|---|---|
| Lot size; townhouse development lot size | `_check_lot_area` (661), `_check_townhouse_development` (692) |
| Lot width and street frontage | `_check_width_and_frontage` (799, 807) |
| Front yard, fixed minimum | `_front_row` (1347) |
| Front yard set by the neighbors (both too close and too far back) | `_contextual_front_row` (1487) |
| Side and rear yards, fixed minimum and taller-building ratio | `_judge_yard` (1765, 1780) |
| Yards when no street front is known | `_check_yards_without_front` (1830) |
| Counted side yards (RM, historic RB): whether a side has a yard of at least 5 ft | `_side_rows` (1580), `_counted_side_row` (1606) |
| Garage or shed forward of the house or in the front yard | `_check_accessory_yards` (1918–1919) |
| Garage and shed exception: size, height, 1 ft setback, behind the house | `_accessory_yard_exception`, `_check_accessory_yards` (1934). **This has no slack today, so it gets it now.** |
| Floor space | `_check_floor_area` (2064) |
| Accessory building height and floor space (section 2-123.1) | `_check_accessory_sizes` (2145, 2150) |
| Height, including the older-lot and usual limits | `_check_height` (2303, 2315) |
| Setbacks from named streets | `_check_named_street_setbacks` (2484) |
| Height near the street | `_check_height_near_street` (2543) |
| Height near a residential rear lot line | `_check_height_at_rear` (2620) |
| Building coverage and open space | `_check_open_space` (2708, 2720) |

These use slack to decide **which rule applies** or to classify geometry,
not to judge a measurement against a limit. They stay two-way, and each
gets a short comment saying so:

- townhouse row too long for a permit to allow (180), and the height permit
  notes (2346, 2349): these decide which note to show
- alley credit (1052), buildings crossing the lot line (1256), porch
  handling (1340, 1389–1390), block-average and historic front yards
  (1533, 1559), lot-width thresholds for counted side yards (1578),
  parking-stall credit (2737), and the nearby-alley search in
  `analyze.py` (1058)
- station and Eisenhower Avenue distances in `places.py`

If the builder finds a judgment that isn't on either list, it goes in
the first list.

**The garage exception in detail.** Each condition is judged three ways
with the usual slack: floor area against 250 or 500 sq ft (+10%), height
against 11.5 or 13.5 ft (+5 ft), distance from the line against 1 ft
(+2.5 ft), and being behind the house (+2.5 ft, as now). The small-shed
test gets the same treatment against 100 or 65 sq ft and 10 or 8 ft. The
exception's result is the worst of its conditions. The existing
"not checked" result for a garage 1 to 3 ft from the line (doors, windows,
alley unknown) stays. A garage drawn touching the line is now **too close
to call**, not a clear break: aerial photos show many really do sit near
the line, but the map can't tell 0.5 ft from 1.5 ft.

### The map page (`site/index.html`)

- A new theme color, `--close`, in light and dark. It must stand apart
  from the violation colors (`--p1`…`--p4`), "no problem" and "not
  checked".
- Coloring: not checked → gray. At least one selected kind clearly broken
  → violation colors, counting only clear breaks, as now. Otherwise, at
  least one selected kind too close to call → `--close`. Otherwise → no
  problem. This needs one flag per kind for close calls, such as
  `close_yards` and `ordinary_close_yards`, written by `main.py` the way
  `has_` and `ordinary_` flags are.
- Legend gains: "Too close to call: within the map's measuring error of a
  limit."
- Headline: the percentage still counts only clear breaks. A second line
  below it reads "Another N are too close to call", counting lots with no
  clear break and at least one close call among the selected rules.
- Rule checkbox counts: they stay clear breaks only (builder's call; easy
  to change).
- Hover panel: a close-call lot shows "Too close to call:" with its
  sentences. An illegal lot that also has close calls lists its clear
  violations as now, then its close calls under their own heading.
- "How to read this map": a short paragraph on what too close to call
  means, and an update to the bullet on measuring error.

### The pop-up drawing (`site/lot-drawing/`)

- Rule table: a "TOO CLOSE" pill in its own style. The measured-value bar
  marks close-call rows in the close color.
- The 3D scene highlights close-call rows the way it highlights failing
  ones, in the close color. Close-call rows can take focus like failing
  ones.
- The table's summary of broken rules lists close calls separately.

### README

- "What gets checked" and "Limits": explain the three answers, the slack
  for each kind of measurement, and that the slack now decides "too close
  to call" rather than a pass.
- Garage and shed section: the exception now has the usual slack, and a
  garage drawn touching a lot line is too close to call.

## Testing

- Python: for each check in the first list, a test with one measurement
  just inside the limit (passes), one past it but within the slack
  (close), and one past the slack (fails). The existing tests in
  `tests/helpers.py` already build lots and homes for this.
- The garage cases from the investigation: 0.9 ft from the line, 253 sq ft
  on a 5,250 sq ft lot, and a 102 sq ft shed. All are too close to call.
  A 515 sq ft garage on a 5,750 sq ft lot still fails.
- One guard test: a lot with a clear break and a close call is illegal,
  and its close call is still listed.
- Lot status, flags and the planned-district ordinary versions are
  written correctly (`test_export.py`, `test_lot_files.py`).
- Site tests (`tests/site/*.test.mjs`): the table labels and pill for
  close calls.
- After the change, rebuild the map and compare counts with today:
  illegal, close and ok lots, citywide and for north Del Ray. Expect about
  3,500 lots to move from "no problem found" to too close to call, and
  several hundred garage-only lots to move from illegal to too close to call.

## Left to the builder

- The exact signature of the shared helper, and whether rows store their
  slack.
- The wording of close-call sentences, kept to the project's plain style.
- The `--close` colors.
- Whether the rule checkbox counts should also show close calls (default:
  no).
