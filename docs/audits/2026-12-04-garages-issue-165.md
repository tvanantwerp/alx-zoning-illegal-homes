# Garages failing in Del Ray (issue #165): findings

Investigated 2026-12-04, before the "too close to call" work (PR #166)
reached its garage and shed task. That work has since merged. The fix plan
built on it is `docs/superpowers/plans/2026-12-04-garage-exception.md`.

## What the reviewer saw

A neighbor on E Randolph or E Raymond Ave said their detached garage fails as
"too close to the property line", and that the map "seems to think they have
to be 7 feet from the property line". Section 7-2501 lets a garage behind the
house stand 1 ft from a side or rear line (3 ft if the facing wall has doors
or windows).

## What the map does

The map does check the 7-2501 garage exception and the 7-202(C)(2) small shed
exception. But when an outbuilding misses them, the message is always the
same: "falls outside the measured size, location or setback limits for sheds
and freestanding garages. It is about X ft from the lot line where the side
yard needs 7.0 ft." It never says which limit was missed, and the 7 ft
(the R-2-5 house side and rear yard minimum) is shown as the requirement. So
the reviewer reasonably read it as the map ignoring the garage rule.

## Why they fail

A rerun of every lot logged each garage and shed decision (scripts were in the
session scratchpad: `garage_probe.py`, `garage_report.py`). The rerun used the
working tree with the other session's unfinished yard changes in it.

| Area | Outbuildings in a required yard | Fail | Fail after planned slack |
|---|---|---|---|
| E Raymond Ave and 100–200 Randolph Ave | 51 | 30 | 14 |
| Other Del Ray avenues | 721 | 388 | 192 |
| Rest of city | 4,533 | 2,008 | 1,179 |

Conditions missed by the 30 failing on the reviewer's two streets (one
building can miss several): under 1 ft from the line 23, too big 14, not
behind the back wall 4, another outbuilding over 100 sq ft on the lot 2.

1. **Drawn touching or crossing the lot line (most common).** The distance
   is 0 because the outline touches the line or crosses it, often by 0.7 to
   2 ft into the neighbor's lot. The city's lot lines and roof outlines don't
   line up that closely. The slack work already makes these "too close to call".
2. **Too big for the garage exception.** For example, 303 sq ft on a 5,250
   sq ft lot, where 250 sq ft is the limit below 8,000 sq ft. The outbuilding
   area is already 80% of the roof outline. A garage this big really must meet
   the house's 7 ft yards, so failing is correct, but the message never says
   so. Within 10% of the limit becomes "too close to call" under the slack
   work. Citywide, 303 garages fail only for size even after slack (106 in
   Del Ray).
3. **Not completely behind the house's back wall.** The director may approve
   a spot that is behind the front wall instead. 210 garages citywide (18 in
   Del Ray) are behind the front wall, and that's their only remaining
   problem. **Decision (owner, 2026-12-04, revised 2026-12-06): call these
   "not checked".** The first choice was "too close to call", but that
   answer means a measurement within the map's error. Whether these garages
   are allowed depends on an approval the map can't see, which is what "not
   checked" means.
4. **"Only garage on the lot."** Any other outbuilding over 100 sq ft is
   counted as a second garage, so the real garage loses the exception, even
   when the other building may be a large shed or studio. This is the only
   remaining problem for 177 buildings citywide (28 in Del Ray).
5. **Shed just over 100 sq ft.** For example, 113 E Raymond: about 100.5 sq ft,
   so it isn't a "small shed" and falls to the garage test. The slack work
   covers this.

Other notes:

- No Del Ray lot is wrongly treated as being in a historic district.
- The 3D pop-up draws every garage and shed at 12 ft (`DEFAULT_HEIGHT` in
  `lot_files.py`), because `_buildings` only uses real heights for homes. The
  checks themselves use the real heights.

## Fixes to plan once the slack work lands

1. Say which limit decided an outbuilding's result, with its numbers. When an
   exception condition is the close or unknown one, show that condition's
   measurement and limit (e.g. 0 ft vs 1 ft, 274 vs 250 sq ft), not the house
   yard. When the outbuilding can't use the exception at all, say why, and
   then that the house yard applies.
2. Not behind the back wall but behind the front wall: "not checked",
   saying the director can approve the spot and the map can't see whether
   that happened.
3. "Only garage on the lot": let only one outbuilding use the garage exception.
   If the other big outbuilding is outside the required yards, the map can't
   tell whether it's a second garage, so don't fail on that alone.
4. Draw outbuildings at their real height in the pop-up.
5. README garage section, a reply on issue #165, and before-and-after counts.

## Can the director's approval be looked up?

Checked 2026-12-06. Not directly.

- The approval isn't a public case like a special use permit. The ordinance
  sets up no application, hearing or case number for it. It would be made by
  zoning staff while reviewing the garage's building permit. It can be
  appealed to the Board of Zoning Appeals (section 11-1201), and only then
  would it reach the planning archive the map already reads.
- The city's permit portal, APEX
  (https://apexselfservice.alexandriava.gov/EnerGov_Prod/SelfService), lets
  anyone search permits by address without logging in. Records go back to
  about 1990. The public part of a permit shows its number, type, status,
  dates, square feet and a short description, such as "Garage with concrete
  slab and pre-built walls/roof". Its attachments (plans) and staff notes are
  shown only to people listed on the permit, so the zoning sign-off itself
  can't be seen.
- The search box doesn't search descriptions. Finding garage permits means
  searching each address, then opening each building permit to read its
  description.
- A sample: of the 23 Del Ray outbuildings that fail for standing beside the
  house rather than behind it, 4 have a finished (finaled) building permit
  for a garage: 8 E Windsor Ave (2019, 192 sq ft), 412 E Bellefonte Ave
  (2019, 246 sq ft), 12 W Caton Ave (2021, 240 sq ft carport-style garage)
  and 12 W Bellefonte Ave (2004, rebuilt in the same spot). So the city has
  approved at least some garages where they stand, which supports not
  failing them.
- A later step could show "a building permit for a garage here was
  finished in YEAR" in the pop-up. That would mean reading the portal one
  address at a time, through the portal's own page requests rather than a
  published data feed, so it could break if the city changes the portal.
