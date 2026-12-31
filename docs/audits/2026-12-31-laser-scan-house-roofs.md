# How well the laser scan measures house roofs (issue #178)

Checked 2026-12-31, before the map used any scan height for a home. The method
is described in `alx_zoning_illegal_homes/scan/roofs.py`, and how a height is
worked out from it in `alx_zoning_illegal_homes/mapper/heights.py`.

## Result

The scan shows roofs well enough to replace the guess from story counts.

- **Coverage:** 26,097 homes, about 98%, have a clear roof.
- **Peaks:** where the city also has a height, 84% of the scan's peaks are
  within 2 ft of it, 92% within 3 ft and 96% within 5 ft.
- **Shapes:** today's guess often gets these wrong. In a sample of 2,394 homes,
  728 had been taken to have flat roofs, and 465 of those have sloped ones.
- **By eye, at random:** side views of 48 homes picked at random, none used to
  build the method, were drawn from the scan's points with the measured eaves
  and peak on top. 46 had a clear reading. 45 matched the visible roof. One,
  under a tree, read about 1.5 ft high. Two others were wrong on the first look,
  and led to fixes.
- **By eye, where answers change:** 45 of the 47 homes that went from passing to
  failing on height in a trial build were drawn. The other two are large
  apartment buildings. The lines matched the roofs, but three of the homes had
  shapes the ordinance doesn't clearly cover, or that were read as a mansard
  roof by mistake. The rules for those were loosened. So were the ones for a
  dormer as wide as the roof, after 48 homes near a limit were drawn.

## When the scan and the city disagree on the peak

In a sample of 2,307 homes, 320 peaks were more than 3 ft apart. In 224 of them
the two agree on the roof's level above the sea and differ on the ground's. In
drawings, the city's ground was often 5 to 10 ft below the real ground, mostly
beside newer townhouses and apartment buildings.

Where the roofs differ, the scan's line was on the visible roof in nearly every
drawing. The exceptions led to these guards:

- **A taller neighbor.** An outline a few feet off takes in a strip of the next
  roof, or the raised wall between two townhouses. Narrow, higher strips along
  the outline are dropped.
- **Trees.** Two homes read as 52 and 74 ft tall. Roof points lie on one plane,
  and treetop points don't, or the treetop floats far above everything else.
- **Small towers and bumps.** The peak is the highest level that at least 15%
  of a roof reaches.

The ground is now the average along the walls, not the middle value in a ring
around the home. That cut the share of peaks more than 3 ft apart from 14% to
11% in the sample.

## Can it tell these apart?

| | Answer |
|---|---|
| Gable, hip, flat | Yes. |
| Gambrel | Yes, but few exist: 16 homes on the map. |
| Mansard | Yes, where the sides are 55 degrees or steeper: 7 homes. |
| Dormers | Mostly. 3,399 homes have some, and on 2,072 they are wider than 30% of the roof. Small ones are missed, and so are those whose front carries straight on up from the wall. |
| Low walls around flat roofs | They show, but too few points land on them to measure. Of 318 flat roofs, 97 have one. Most are 1 to 2.5 ft, which the ordinance leaves out anyway. 10 read over 3 ft, and only 4 of those over 3.5 ft. The map leaves them all out. |

## Limits

- An added story that leaves the outline alone can't be seen if it was built
  after December 2022.
- Homes the city dates to 2022 or later keep the old guess. Nearly every home
  dated 2023 or later shows as bare ground.
- Where a roof's sides have eaves at different heights, the map averages them.
- A cone-shaped turret that covers 15% of a roof sets its peak, as at 1 W
  Windsor Ave.
