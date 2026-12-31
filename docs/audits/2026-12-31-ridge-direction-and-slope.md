# Which roofs earn the 45 ft limit in RM and CD (issue #179)

Checked 2026-12-31. The method is in `alx_zoning_illegal_homes/mapper/ridges.py`.

## The rule

RM, and houses and townhouses in CD, allow 35 ft, or up to 45 ft "if the ridge
line of the roof is parallel to the street and the slope of the roof is
compatible with neighboring buildings" (sections 3-1106(D) and 4-506(C)). The
map used to give every sloped roof 45 ft.

## Result

156 lots have a home over 35 ft that was being given 45 ft:

| The ridge | Lots | Limit now |
|---|---|---|
| Runs along a street the lot faces | 121 | 45 ft |
| Can't be told, or the roof could count as flat | 33 | 45 ft, as before |
| Runs across the street | 2 | 35 ft |

Five homes get a different answer on height:

| Home | Before | Now | Why |
|---|---|---|---|
| 303 S Union St, 40 ft | passes | fails | Ridge runs across the street |
| 202 S Saint Asaph St, 38 ft | passes | fails | Ridge runs across the street |
| 209 S Saint Asaph St, 42 ft | passes | too close to call | Slopes 12 degrees; roofs nearby slope 27 to 33 |
| 715 S Washington St, 36 ft | passes | too close to call | Slopes 16 degrees; the sloped roof nearby slopes 26 |
| 5 Potomac Ct, 34 ft | passes | too close to call | Ridge runs across the street, and its dormers may put it over 35 ft |

Only 209 S Saint Asaph St changes color on the map. The other four lots already
broke, or were too close to call on, another rule. No other rule's results changed.

## How it was checked

- **Ridge direction.** 112 roofs were drawn from above from the scan's points,
  without the map's answer, and read by eye first: 48 picked at random from homes
  over 35 ft, 48 from the rest, and 16 on two lots whose answers had changed. The
  map and the eye agreed on 91 and never disagreed. On 10 neither could tell, on 8 only
  the map gave a direction, and on 3 only the eye did.
- **Angle to the street.** There is little middle ground. In a first pass, of
  1,831 ridges compared with their street, all but 8 were within 10 degrees of
  parallel or of square to it.
- **Slope.** 12 homes were drawn from the side with the measured slope on top.
  The slopes matched, except on one flat-topped roof under 35 ft (708 S Lee St),
  where the slope makes no difference.
- **Homes that change.** Four of the five were also drawn close up. The fifth,
  715 S Washington St, was among the 112.

The drawings led to four fixes:

- Ridges were cut to one part of a home, which can be only 6 ft wide.
- Homes in rows around a court share one lot at 498 N Saint Asaph St, and were
  all compared with the one street that lot touches.
- 919 S Lee St faces a bend, and was compared with the wrong stretch of street.
- 333 N Pitt St ends a row that runs back from the street and faces a court.

## Choices the ordinance leaves open

- **"Compatible" slopes.** It gives no number. The map asks whether a roof is
  over 10 degrees gentler than the gentlest sloped roof within 100 ft, or steeper
  than the steepest. That is about the step from 6 to 9 inches of rise per foot.
  Since the number is the map's own, it makes a home too close to call and never
  a clear break.
- **"The street" on a corner lot.** The ridge may run along either street.
- **Homes that may face a lane or court.** They are never said to have a ridge
  across the street.

## Limits

- A roof with a small flat top can have the edge of that flat part read as its ridge.
- Homes the scan doesn't show clearly, and those dated 2022 or later, can't be checked.
