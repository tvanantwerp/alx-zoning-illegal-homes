# Which roofs earn the 45 ft limit in RM and CD (issue #179)

Checked 2026-12-31. The method is in `alx_zoning_illegal_homes/mapper/ridges.py`
and `_ridge_and_streets` in `mapper/checks.py`.

## The rule

RM, and houses and townhouses in CD, allow 35 ft, or up to 45 ft "if the ridge
line of the roof is parallel to the street and the slope of the roof is
compatible with neighboring buildings" (sections 3-1106(D) and 4-506(C)). The
map used to give every sloped roof 45 ft.

## Result

156 lots have a home over 35 ft that was being given 45 ft:

| The ridge | Lots | Limit now |
|---|---|---|
| Runs along a street the lot faces | 109 | 45 ft |
| Isn't clear, or the roof could count as flat | 46 | 45 ft, as before |
| Runs across the street | 1 | 35 ft |

One home gets a different answer: 202 S Saint Asaph St, at 38 ft, now fails on
height because its ridge runs across the street. Its lot already broke another
rule, so no lot changes color on the map. No other rule's results changed. No
home's answer changes because of its slope.

## What an independent review changed

The first version changed five homes' answers. A review found that four were wrong
or unsure:

- **5 Potomac Ct** is at the head of a dead end. The street's centerline points
  straight at it, so a ridge along its front read as "across". The ridge must
  now be square to the front lot line too.
- **209 S Saint Asaph St** was called out for a 12 degree slope among steeper
  roofs. The comparison had left out a 10 degree roof 73 ft away, and flat roofs.
  Both now count.
- **715 S Washington St** had a tree read as a small piece of roof. A piece under
  15% of the home no longer sets its ridge or slope.
- **303 S Union St** has a second gable along the street, 3 ft lower than the main
  one. A second ridge that high now leaves the answer unclear.

Homes that may face a lane or court were also told that their ridge runs along
the street. Now they are told that the map can't tell.

## How it was checked

- **Ridge direction.** 112 roofs were drawn from above from the scan's points and
  read by eye before seeing the map's answer. The final code agrees with the eye on
  91 and never disagrees. On the other 21, one or both couldn't tell. Some of
  these drawings led to fixes, so this isn't an independent score.
- **Along or across.** 32 more homes were drawn with the street and front lot line,
  16 of each answer in mixed order. All 15 "along" answers that could be read
  were right. Of the 16 "across" ones, 2 looked wrong and 5 unsure. None of the 16
  was over 35 ft. That led to two more rules: a second ridge
  counts even when it is as high as the first, and a one-sided roof has a ridge
  only where an attached neighbor has the other half.
- **Across, again.** With those rules in place, 15 "across" homes not looked at
  before were drawn, and 202 S Saint Asaph St again. 14 of the 15 were right and 1
  was too small to judge. 202 S Saint Asaph St was plainly right.
- **Slope.** 12 homes were drawn from the side with the measured slope on top. The
  slopes matched, except on one flat-topped roof under 35 ft (708 S Lee St).

## Choices the ordinance leaves open

- **"Compatible" slopes.** It gives no number. The map asks whether a roof is
  over 10 degrees gentler than the gentlest roof within 100 ft, or steeper than
  the steepest. That is about the step from 6 to 9 inches of rise per foot.
  Since the number is the map's own, it can only make a home too close to call.
- **"The street" on a corner lot.** The ridge may run along either street.
- **Doubt keeps 45 ft.** "Across" is the only answer that counts against a home,
  so it needs the most proof. Some homes whose ridge does run across are
  left at 45 ft as unclear.

## Limits

- A roof with a small flat top can have the edge of that flat part read as its ridge.
- Homes the scan doesn't show clearly, and those dated 2022 or later, can't be checked.
- The height measured at 715 S Washington St still includes the tree. It doesn't
  decide that lot's answer today.
