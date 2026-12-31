# House eaves, peaks and roof shapes from the laser scan

Issue #178, part of #169. The choices marked "owner" were made by the owner on
2026-12-31.

## Why

The ordinance measures a gable or hip roof halfway between its eaves and its
ridge. The city's 3D data has only the peak, so the map guesses the eaves and
the shape from the number of stories. That guess leaves 163 lots "too close to
call" on height alone. In a random sample, 248 of the 387 homes it took to have
flat roofs have sloped ones. The December 2022 laser scan shows the roofs
themselves.

## Goals

- `measure-buildings` splits each home's roof into flat faces and writes them
  to a table kept in git, with the city's figures beside the scan's.
- `heights.py` measures each part of a home from those faces, and falls back to
  today's guess where the scan is unclear.
- The 3D drawing shows the measured roof.
- A sample is checked by eye before the switch.

## Decisions

- **The scan's peak wins over the city's when its reading is clear (owner).**
  In 40 drawn disagreements the scan nearly always matched the visible roof and
  ground. The city's ground level was often 5 to 10 ft too low.
- **A scan height gets 3 ft of slack, not 5 ft (owner).** Guessed heights keep
  5 ft.
- **Dormers (owner).** In the zones section 2-154(D) lists, dormers wider than
  30% of the roof move the measurement up. Elsewhere the wording can be read as
  counting any dormer, so a home whose answer would change is "too close to
  call". That holds for yards and for height near the street as well.
- **Widths near 30% are "too close to call" too.** The scan's widths are good to
  a foot or two for each dormer, so only dormers over 45% of the whole roof are
  surely wide. A side that is just gentler than the other is never surely a
  dormer.
- **Roofs the ordinance doesn't mention get the same treatment:** a slope that
  goes one way, one so gentle it could be called flat, and a top that is partly
  flat. If the roof would then count as flat, the limit for flat roofs applies.
- **Homes built in 2022 or later keep the guess.** Nearly every home the city
  dates to 2023 or later shows as bare ground.
- **Ground is the average along the walls,** not the middle value in a ring.
  That is closer to the ordinance's "average finished grade", and matters for
  townhouses with a low back and a high front.
- **Garages and sheds are unchanged.**

## Watch out for

- Outlines a few feet off, which catch a taller neighbor's roof or the wall
  between two townhouses.
- Trees over roofs, chimneys, and stair towers on apartment buildings.
- Buildings the city draws across two lots: each lot gets its own piece.
- Changes made after the scan that leave the outline alone, such as an added
  story. The map can't see these.

## Approaches

1. **Save the roof's faces and work out heights in the map build (chosen).** One
   small file feeds the height check, the yard check and the drawing, so they
   can't disagree.
2. **Save only eaves, peak and shape for each home.** Smaller, but it can't
   supply the drawing, or a home drawn across two lots.
3. **Read the scan in every map build.** Downloads about 6 GB each time.
