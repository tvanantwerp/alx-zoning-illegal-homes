# How well the laser scan measures garages and sheds (issue #177)

Checked 2026-12-30, before the map used any scan height. The method is
described in `alx_zoning_illegal_homes/scan/measure.py`.

## Result

The scan is good enough to fill in heights the city doesn't have.

- **Coverage:** 5,681 of the city's 7,231 garages and sheds got a clear
  height. That includes 1,324 of the 1,862 with no city height.
- **Accuracy:** where the city gives a believable height (6 ft or more), 87%
  of the scan's heights are within 2 ft of it and 97% within 5 ft. The map
  already allows 5 ft of slack on heights.
- **By eye:** side views of 84 garages and sheds were drawn from the scan's
  points: 28 picked at random from those the scan fills in, the 14 tallest and
  6 lowest of those, and 36 where the two sources differ by more than 4 ft. The
  scan's height matched a visible roof in all but one doubtful case, a 44 sq ft
  shed under a bush measured at 4.2 ft.

| City's height | Compared | Within 2 ft | Within 5 ft |
|---|---|---|---|
| Under 6 ft | 259 | 8% | 43% |
| 6 to 9 ft | 1,110 | 86% | 98% |
| 9 to 12 ft | 1,712 | 92% | 99% |
| 12 to 16 ft | 914 | 86% | 97% |
| 16 ft or more | 362 | 69% | 85% |

The settings were chosen on eight blocks holding 339 garages and sheds. The
counts above are for the whole city, those blocks included.

## The city's heights are sometimes wrong

- 259 garages and sheds with a clear scan height are under 6 ft in the city's
  data, many of them 1 to 3 ft. The scan is typically 5 ft higher.
- In all 28 drawings where the scan was more than 4 ft above a believable city
  height, the roof was plainly where the scan put it.
- 38 homes are recorded as under 8 ft tall. The map no longer compares a
  garage's height with a house like that, because any real garage would look
  too tall.

The map still uses the city's height wherever there is one. The scan's sits
beside it in `alx_zoning_illegal_homes/scan/heights.csv`.

## What went wrong along the way

- The lowest point over each spot isn't enough near a roof's edge, because
  slanted pulses slip under it and hit the ground.
- Branches that hide part of a roof can look like a higher roof. Joining
  squares into one surface by small steps separates the two.
- The scan's makers marked most house roofs as a separate kind of point.
  Leaving that kind out makes most houses vanish.
- The coarser layers of the scan alone hold too few points. Half as many small
  buildings came out clear, so every layer is read.

## Limits

- 21 of the 1,862 stood where the city's September 2023 map drew a noticeably
  different building. If such a swap happened after the scan, the old roof
  could be measured.
- One such swap is possible: a 313 sq ft garage where the 2023 map drew one of
  812 sq ft. The scan shows a roof running well past the smaller outline, so
  its 14.3 ft may be the older garage's height.
- 49 of the 1,324 are recorded by the city as built in 2024, yet the 2022 scan
  shows a clear roof there. The year looks like when the city drew the shed,
  not when it was built. Sheds with that year and no city height read clear
  about as often as the others (49 of 72, or 68%, against 71%). Townhouses
  with that year nearly all read as "no building there" (89 of 91), as new
  buildings should. So the map uses these heights.
- 389 garages and sheds with a city height read as "no building there". Some
  are probably open structures or newer than the scan. They stay blank.
