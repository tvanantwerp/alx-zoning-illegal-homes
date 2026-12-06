# Garages and sheds in yards: say why, and fix two wrong failures (issue #165)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a garage or shed in a required yard misses the small-shed or rear-garage exception, the map says which limit it missed and by how much. Two wrong failures are fixed: a garage that is beside the house instead of behind it, and a garage on a lot with a second large outbuilding.

**Architecture:** `_accessory_yard_exception` in `checks.py` stops returning one fixed sentence. It judges each limit as an `ExceptionCondition` (status, plain words, numbers), and a new helper in `rule_results.py` turns those into the row's explanation. `_check_accessory_yards` decides, before judging any building, which single outbuilding may use the garage exception. The pop-up drawing gets real outbuilding heights.

**Tech Stack:** Python 3.11, shapely, pytest (uv); the pop-up drawing is plain JavaScript in `site/lot-drawing/`.

**Spec:** `docs/audits/2026-12-04-garages-issue-165.md` (findings, numbers and the owner's decisions). The ordinance text is in `~/Documents/personal/alx-ordinance/`: `7-2501-freestanding-private-garages-to-the-rear-of-the-main-building.md` and `7-202-permitted-obstructions.md`.

## Global Constraints

- Start from `origin/main` at `f75614a` (the "too close to call" work, PR #166). Branch: `claude/garage-exception`.
- Statuses are `PASSES`, `CLOSE`, `NOT_CHECKED` and `FAILS` from `rule_results.py`. Compare a measurement with a limit only through `judge(...)`. Slack values don't change: `DISTANCE_MARGIN` 2.5 ft, `FLOOR_AREA_MARGIN` 10% (relative), `HEIGHT_MARGIN` 5 ft.
- Owner's decision (revised 2026-12-06): a garage behind the house's front wall but not completely behind its back wall is **not checked** (`NOT_CHECKED`), because the zoning director can approve that spot (section 7-2501(B)(2)(c)) and the map can't see whether that happened. "Too close to call" stays reserved for measurements within the map's measuring error. The director's approval is made during building permit review, and the city's permit portal doesn't show it to the public.
- Owner's decision: a garage clearly forward of the front wall, or in the front yard, still **fails** (unchanged).
- Write in the plainest words possible: no jargon, no section numbers without words saying what they are. Docstrings over inline comments. Inline comments only for a "why" that would otherwise be a mystery.
- Run Python tests with `.venv/bin/python -m pytest -p no:cacheprovider tests -q` and site tests with `node --test tests/site/`.
- Inside the sandbox, prefix `uv` with `UV_CACHE_DIR="$TMPDIR/uv-cache"`. `gh` and `git push` need the sandbox off.

## Review Focus

- A lot with **two** large outbuildings both in yards: only one may use the garage exception. The other is judged as a shed only, so it usually fails, and the lot fails. (Test in Task 3.)
- A garage both **too big and beside the house** must fail, not be softened to "not checked" by the director rule. The message names both problems. (Test in Task 2.)
- **Not eligible at all** (historic district, a zone or home type the garage rule doesn't cover, a lot under 2,500 sq ft): the message says why in words, never "over the 0 sq ft limit". (Tests in Task 1.)
- A garage **clearly forward of the house's front wall** still fails, with the existing sentence. The director rule must not reach it. (Test in Task 2.)
- **No height on record**, together with another clear miss (too big): the result is a fail naming the size, not "not checked". (Test in Task 1.)

---

### Task 1: Say which limit an outbuilding missed

Today every miss gets "falls outside the measured size, location or setback limits for sheds and freestanding garages", and a too-close-to-call one gets "close to the limits for sheds and freestanding garages". After this task the explanation names the limits and numbers, and a too-close-to-call row shows the garage or shed limit in the table instead of the house's yard.

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/rule_results.py` (new dataclass and helper, near `WITHIN_ERROR`)
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_accessory_yard_exception` (line 2042), `_check_accessory_yards` (line 2100)
- Test: `tests/test_accessory_yards.py`

**Interfaces:**
- Produces, in `rule_results.py`:

```python
@dataclass
class ExceptionCondition:
    """One limit of the small-shed or rear-garage exception, as judged for one outbuilding."""
    path: str                      # "shed" or "garage"
    status: str                    # PASSES, CLOSE, NOT_CHECKED or FAILS
    words: str                     # what is wrong, written to follow "it is" (see the table below)
    measured: float | None = None
    required: float | None = None
    unit: str = ""                 # "ft" or "sq ft"
    limit: str = "max"             # "min" or "max"

def exception_explanation(status: str, conditions: list[ExceptionCondition],
                          shed_allowed: bool, garage_barred: str | None) -> str: ...
```

- Produces, in `checks.py`: `_accessory_yard_exception(facts, building, shed_area, garage_use, height, behind, behind_front, nearest) -> tuple[str, str, ExceptionCondition | None]`, returning (status, explanation, the condition that decided a `CLOSE` result, or None). Task 1 adds `behind_front` and `garage_use` to the signature but uses only `garage_use in ("only", "taken")`, mapped from today's `other_garages` count (`"taken"` when it is above 0). Tasks 2 and 3 fill in the rest.

The words for each condition (`{}` filled in with `_show` from `rule_results.py`):

| Path | Condition | `words` |
|---|---|---|
| shed | its own floor space | `about {a}, over the {limit} a small shed may have` |
| shed | all sheds together | `one of several sheds that total about {t}, over the {limit} allowed in all` |
| shed | height | `about {h} tall, over the {limit} a small shed may be` |
| garage | floor space | `about {a}, over the {limit} a garage in a side or rear yard may have on a lot this size` |
| garage | height | `about {h} tall, over the {limit} a garage in a side or rear yard may be on a lot this size` |
| garage | distance from the lot line | `about {d} from the lot line, where a garage must be at least 1 ft away` |
| garage | behind the back wall, within the slack | `about {x} short of being completely behind the back wall of the house` |

`garage_barred` is a phrase for when the garage path doesn't apply at all, written to follow "The garage exception doesn't cover": `lots in the Old and Historic Alexandria or Parker-Gray districts`, `this kind of home in the {facts.rules.label}`, `lots under 2,500 sq ft`, or (Task 3) `a second garage: only one garage on a lot may stand in a side or rear yard, and another outbuilding here already does`.

`exception_explanation` writes:

- `CLOSE`: `It may be a {small shed allowed in the yard|garage allowed in a side or rear yard}, but it is {words of the deciding path's CLOSE conditions, joined with ", and "}. {WITHIN_ERROR}`. The deciding path is the better of the two, shed first when they tie.
- `FAILS`: `The outbuilding is in a required yard and doesn't fit the exceptions for small sheds or for garages behind the house.` then `As a small shed, it is {FAILS words joined with ", and "}.` or `Small sheds aren't allowed in yards for this kind of home.`, then `As a garage, it is {FAILS words}.` or `The garage exception doesn't cover {garage_barred}.`
- `PASSES` and `NOT_CHECKED` keep today's sentences.

`_check_accessory_yards` then adds, for a `FAILS` row with a measured yard (as today, reworded): ` So it needs the yard a house needs: it is about {d} from the lot line where the {yard} needs {r}.` and keeps that yard in `measured`/`required`. For a `CLOSE` row decided by a condition with numbers, it puts that condition's `measured`, `required`, `unit` and `limit` on the row instead of the house's yard.

- [ ] **Step 1: Record the counts before any change.** Run `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run create-map` (about 6 minutes). Write a script in the session scratchpad that reads `site/lots.geojson` and `site/lots/*.json` and counts (a) the `yard:accessory` row's status and (b) lot status (`illegal`, `close`, `ok`), for three areas: E Raymond Ave plus Randolph Ave numbers under 300; lots on Del Ray's avenues (E or W Raymond, Bellefonte, Mason, Del Ray, Windsor, Howell, Uhler, Custis, Hume, Monroe, Oxford, Nelson, Mount Ida / Mt Ida, Alexandria, Caton, Wyatt, Clifford, Duncan); and the whole city. Save its output as the baseline. Don't commit the script or `site/`.

- [ ] **Step 2: Write the failing tests** in `tests/test_accessory_yards.py`, using the existing `_small_lot_garage` and `_accessory_yards` helpers:

```python
def test_too_big_garage_says_so_and_shows_the_house_yard():
    _, row = _small_lot_garage(4.0, 515, 10)
    assert row.status == "fails"
    assert "about 515 sq ft, over the 250 sq ft a garage in a side or rear yard may have" in row.explanation
    assert "So it needs the yard a house needs" in row.explanation
    assert row.required == 7

def test_garage_touching_the_line_shows_the_garage_distance():
    _, row = _small_lot_garage(0.0, 200, 10)
    assert row.status == "close"
    assert (row.measured, row.required, row.unit, row.limit) == (0, 1, "ft", "min")
    assert "where a garage must be at least 1 ft away" in row.explanation

def test_garage_a_little_too_big_shows_the_garage_size():
    _, row = _small_lot_garage(4.0, 253, 10)
    assert row.status == "close"
    assert (row.measured, row.required, row.unit) == (253, 250, "sq ft")

def test_shed_a_little_too_big_is_called_a_small_shed():
    _, row = _accessory_yards([(box(0.6, 105, 10.6, 115), 102, 7)])
    assert row.status == "close"
    assert row.explanation.startswith("It may be a small shed allowed in the yard")

def test_historic_lot_says_the_garage_exception_does_not_cover_it():
    _, row = _accessory_yards([(box(2, 110, 22, 130), 300, 10)], historic=True)
    assert row.status == "fails"
    assert "The garage exception doesn't cover lots in the Old and Historic Alexandria" in row.explanation

def test_small_lot_says_the_garage_exception_does_not_cover_it():
    lot, home = box(0, 0, 24, 100), box(5, 20, 19, 60)
    _, row = _accessory_yards([(box(1.5, 70, 11.5, 90), 150, 10)], zone="R-2-5", lot=lot, home=home)
    assert "lots under 2,500 sq ft" in row.explanation
    assert "over the 0 sq ft" not in row.explanation

def test_too_big_garage_with_no_height_still_fails_for_its_size():
    _, row = _small_lot_garage(4.0, 515, None)
    assert row.status == "fails"
    assert "about 515 sq ft" in row.explanation
```

- [ ] **Step 3: Run them and confirm they fail.** `.venv/bin/python -m pytest -p no:cacheprovider tests/test_accessory_yards.py -q`. Expected: the new tests FAIL, the existing ones pass.

- [ ] **Step 4: Implement** `ExceptionCondition` and `exception_explanation` in `rule_results.py`, and the new `_accessory_yard_exception` signature and row numbers in `checks.py`, as described above. Keep the shed and garage limits, the 1–3 ft "doors or windows" `NOT_CHECKED` case and the missing-height case as they are today. Existing tests that assert the old sentences change only in their expected text.

- [ ] **Step 5: Run the full Python suite.** Expected: PASS.

- [ ] **Step 6: Commit.**

```bash
git add alx_zoning_illegal_homes/mapper/rule_results.py alx_zoning_illegal_homes/mapper/checks.py tests/test_accessory_yards.py
git commit -m "Say which shed or garage limit an outbuilding in a yard misses"
```

---

### Task 2: A garage beside the house is not checked

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_accessory_yard_exception`, `_check_accessory_yards`
- Test: `tests/test_accessory_yards.py`

**Interfaces:**
- Consumes: Task 1's `_accessory_yard_exception(..., behind, behind_front, ...)` and `ExceptionCondition`.
- `behind` stays `judge(depths.min(), home_depths.max(), DISTANCE_MARGIN, "min")`. `behind_front` is the new `judge(depths.min(), home_depths.min(), DISTANCE_MARGIN, "min")` (the same comparison the forward check already makes, so pass that value in).

Rule: when `behind` is `FAILS` and `behind_front` is not `FAILS`, the garage path's placement condition is `NOT_CHECKED`, with no numbers. Any other `FAILS` condition on the garage path still makes the path `FAILS`. Because `_EXCEPTION_ORDER` ranks `CLOSE` above `NOT_CHECKED`, a garage beside the house that is also within the slack on another limit comes out `CLOSE`; its explanation then lists the close conditions as Task 1 says and adds the director sentence below.

When the placement is what left the garage unchecked, the explanation is: `The garage stands beside the house rather than completely behind it. The zoning director can approve that spot when the lot leaves no room behind the house, but the map can't see whether that happened.` If the 1–3 ft "doors or windows" case also applies, add its existing sentence after this one.

- [ ] **Step 1: Write the failing tests.**

```python
def test_garage_beside_the_house_is_not_checked():
    # Behind the home's front wall (y=30) but not its back wall (y=60).
    _, row = _accessory_yards([(box(4, 40, 14, 55), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert "The zoning director can approve that spot" in row.explanation

def test_too_big_garage_beside_the_house_still_fails():
    _, row = _accessory_yards([(box(4, 40, 14, 55), 515, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "about 515 sq ft" in row.explanation

def test_garage_in_front_of_the_house_still_fails():
    _, row = _accessory_yards([(box(4, 10, 14, 25), 140, 10)], zone="R-2-5",
                              lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "forward of the main building" in row.explanation
```

- [ ] **Step 2: Run them and confirm the first fails.** `.venv/bin/python -m pytest -p no:cacheprovider tests/test_accessory_yards.py -q`

- [ ] **Step 3: Implement** the rule above.

- [ ] **Step 4: Run the full Python suite.** Expected: PASS.

- [ ] **Step 5: Commit.**

```bash
git add alx_zoning_illegal_homes/mapper/checks.py tests/test_accessory_yards.py
git commit -m "Leave a garage beside the house unchecked: the director can approve its spot"
```

---

### Task 3: Only one garage per lot, judged fairly

Today any second outbuilding over 100 sq ft (65 in the historic districts) counts as a second garage, so neither may use the garage exception. Section 7-2501(A) allows the exception "so long as it is the only garage on the lot". The map can't tell a garage from a big shed or studio, so it should let one outbuilding use the exception and not fail the lot on a guess.

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_check_accessory_yards`, `_accessory_yard_exception`
- Test: `tests/test_accessory_yards.py`

**Interfaces:**
- Consumes: Task 1's `garage_use` parameter.
- `garage_use` is one of:
  - `"only"`: no other outbuilding on the lot is over the shed limit.
  - `"taken"`: another outbuilding over the shed limit stands in a required yard and was given the garage exception. The garage path doesn't apply; `garage_barred` is the "second garage" phrase from Task 1.
  - `"unknown"`: the other large outbuildings all stand outside the required yards, so they may or may not be garages. The garage path gets one more condition, `NOT_CHECKED`, with the explanation `The map can't tell whether the lot's other large outbuilding is also a garage. Only one garage on a lot may stand in a side or rear yard.`

How `_check_accessory_yards` decides: first measure every outbuilding (gaps, height, whether it is in a required yard, as today). Among the outbuildings over the shed limit that are in a required yard, the one whose garage path judges best (`_EXCEPTION_ORDER`, ties going to the larger floor space) gets the exception. It gets `"only"` if no other outbuilding is over the shed limit, else `"unknown"` if the others are all outside required yards. Every other outbuilding over the limit in a yard gets `"taken"`. Outbuildings at or under the shed limit get `"only"`: they are judged as sheds, and their garage path doesn't matter.

- [ ] **Step 1: Write the failing tests.**

```python
def test_second_large_outbuilding_outside_the_yards_leaves_the_garage_not_checked():
    # A 200 sq ft garage 4 ft from the side line, and a 200 sq ft studio well inside the lot.
    _, row = _accessory_yards([(box(4, 68, 16, 88), 200, 10), (box(19, 70, 31, 82), 200, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "not_checked"
    assert "can't tell whether the lot's other large outbuilding is also a garage" in row.explanation

def test_two_large_outbuildings_in_yards_cannot_both_be_the_garage():
    _, row = _accessory_yards([(box(4, 68, 16, 88), 200, 10), (box(34, 68, 46, 88), 200, 10)],
                              zone="R-2-5", lot=SMALL_LOT, home=SMALL_HOME)
    assert row.status == "fails"
    assert "only one garage on a lot may stand in a side or rear yard" in row.explanation
```

- [ ] **Step 2: Run them and confirm they fail.** `.venv/bin/python -m pytest -p no:cacheprovider tests/test_accessory_yards.py -q`

- [ ] **Step 3: Implement** the two-pass decision above. The second-garage test's expected text comes from the `"taken"` explanation, since `_keep_worst` keeps the failing building's row.

- [ ] **Step 4: Run the full Python suite.** Expected: PASS.

- [ ] **Step 5: Commit.**

```bash
git add alx_zoning_illegal_homes/mapper/checks.py tests/test_accessory_yards.py
git commit -m "Let one outbuilding use the garage exception, and don't fail a garage over a building that may not be one"
```

---

### Task 4: Draw garages and sheds at their real height

The pop-up draws every outbuilding 12 ft tall (`DEFAULT_HEIGHT` in `lot_files.py`), because `_buildings` only looks up heights for homes. The checks already use the real heights.

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/lot_files.py`: `_buildings` (around line 128)
- Test: `tests/test_lot_files.py`

**Interfaces:**
- Consumes: `LotFacts.outbuildings`, each an `Outbuilding` whose `index` points into `LotFacts.all_buildings` and whose `height` is the roof peak or None.

- [ ] **Step 1: Write the failing test** `test_outbuildings_are_drawn_at_their_own_height`: a lot with a home and two outbuildings, one with `height=9.0` and one with `height=None`. The building dicts from `_buildings(facts, frame)` have `"height"` 9 and 12 (`DEFAULT_HEIGHT`).

- [ ] **Step 2: Run it and confirm it fails.** `.venv/bin/python -m pytest -p no:cacheprovider tests/test_lot_files.py -q`

- [ ] **Step 3: Implement.** For a building that isn't a home, use the height of the `Outbuilding` with that index when it has one, else `DEFAULT_HEIGHT`.

- [ ] **Step 4: Run the Python and site suites.** Expected: PASS.

- [ ] **Step 5: Commit.**

```bash
git add alx_zoning_illegal_homes/mapper/lot_files.py tests/test_lot_files.py
git commit -m "Draw garages and sheds at their recorded height in the pop-up"
```

---

### Task 5: README, counts and a reply for the issue

**Files:**
- Modify: `README.md` (the garage and shed paragraph under the side and rear yards item, around line 179)

- [ ] **Step 1: Update the README paragraph.** Say: the result names the limit a garage or shed missed; a garage beside the house rather than behind it is not checked, because the zoning director can approve that spot and that approval isn't public; only one outbuilding on a lot may use the garage exception, and when the map can't tell whether another large outbuilding is a garage, it leaves the garage unchecked.

- [ ] **Step 2: Rebuild and compare.** Run `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run create-map`, then the counting script from Task 1 Step 1. Compare with the baseline. Expect about 210 garages citywide (18 in Del Ray) to move from fail to not checked (Task 2), and some of the 177 "second garage" failures to move to not checked (Task 3). If a count moves the other way, stop and report it.

- [ ] **Step 3: Spot-check the reviewer's streets.** Read the `yard:accessory` explanation for 113, 124, 202 and 326 E Raymond Ave and 201 and 213 Randolph Ave. Each must name its limit in plain words. Paste them in the pull request description.

- [ ] **Step 4: Run both test suites.** Expected: PASS.

- [ ] **Step 5: Commit** `README.md`.

```bash
git add README.md
git commit -m "Explain how the map judges garages and sheds in yards"
```

- [ ] **Step 6: Draft a reply for issue #165** in the pull request description (don't post it to the issue). In plain words, say what was wrong and what changed: the map did apply the garage rule, but its message showed the house's 7 ft yard without saying the garage had missed the garage rule; many garages are drawn on or over the lot line because the city's lot lines and building outlines don't line up exactly, and those are now too close to call; garages beside the house are now not checked, because the zoning director can approve that spot and the map can't see whether that happened; a garage over 250 sq ft on a lot under 8,000 sq ft still has to meet the house's yards, and the message now says so. The owner posts it.
