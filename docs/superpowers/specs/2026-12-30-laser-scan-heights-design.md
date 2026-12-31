# Building heights from the federal laser scan

Issue #177, the first step of #169. Approved by the owner on 2026-12-30.

## Why

1,862 of the city's 7,231 garages and sheds have no height in the city's 3D
data, so the map can't check their yards. The US Geological Survey flew a
laser scan of the area in December 2022 that can measure many of them. The
same scan can later improve house heights (#178), the 45 ft roof rule (#179)
and yards (#180).

## Goals

- A `measure-buildings` command reads the scan once and writes a table with
  one row per building. The table is kept in git, because the published map
  is built on GitHub, where reading the whole scan each time would be slow.
- The city's height and the scan's height are kept side by side and labeled
  where they agree or differ. Neither is chosen as right.
- The map uses the scan's height only for a garage or shed with no city
  height, and says so.
- An unclear reading leaves the height blank, so the check stays "not
  checked" as it is today.
- Before any answer changes, the scan is tested against the garages and
  sheds that do have a city height, and a sample is checked by eye.

## Not in this step

- House heights, eaves, roof slope, ridge direction and walls.
- Any change where the city already has a height, even when the scan disagrees.

## Watch out for

- 1,069 of the garages and sheds with no height weren't on the city's
  September 2023 map. Some were built after the scan, and must stay blank
  rather than get the height of whatever stood there before.
- Tree branches hang over many small buildings.
- The city redraws and renumbers buildings. A measurement must not land on a
  different building.

## Approaches

1. **Read the scan once and keep a small table (chosen).** The published
   build stays fast and doesn't depend on the scan's server.
2. **Read the scan in every map build.** Always matches the latest
   buildings, but downloads about 6 GB each time and can break publishing.
3. **Do every step of #169 at once.** One big change that would be hard to
   review, with four different accuracy checks tangled together.
