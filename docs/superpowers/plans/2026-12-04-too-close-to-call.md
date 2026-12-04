# "Too close to call" Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every rule check gives one of three answers: clearly passes, too close to call (past the limit, but within the map's slack for measuring error), or clearly breaks. Lots, the map page and the pop-up drawing all show the new answer.

**Architecture:** A new row status `CLOSE` and one shared comparison helper, `judge`, in `rule_results.py`. Every check that compares a measurement with a limit plus slack calls `judge` and handles all three answers itself. Close calls collect in `Findings.close_calls` beside `Findings.reasons`. From there they become a lot status of `"close"`, per-kind map flags and hover-panel text.

**Tech Stack:** Python 3.11, shapely, pytest (run with `.venv/bin/python -m pytest -p no:cacheprovider tests`); plain JS tested with `node --test tests/site/*.test.mjs`.

**Spec:** `docs/superpowers/specs/2026-12-04-too-close-to-call-design.md`

## Global Constraints

- The slack amounts do not change: `DISTANCE_MARGIN = 2.5` ft, `AREA_MARGIN = 0.03`, `WIDTH_MARGIN = 0.05`, `FLOOR_AREA_MARGIN = 0.10`, `HEIGHT_MARGIN = 5.0` ft, `COVERAGE_MARGIN = 0.03`, `CENTERLINE_MARGIN = 5.0` ft.
- "Too close to call" means past the limit by no more than the slack. A measurement on the right side of the limit is a clear pass, however close.
- A lot with any clear break is `"illegal"`, whatever close calls it also has. Close calls never count toward the headline percentage or the violation colors.
- "Not checked" keeps its meaning: information is missing. It is not used for close calls.
- The user-facing name is **"Too close to call"**, with the pill text "TOO CLOSE". The internal status is `"close"`.
- No text may still describe a close call as passing or as "the benefit of the doubt".
- Copy follows the project's style: plain words, no jargon, no section-number shorthand without words.
- Commit after each task. Don't push.

## Review Focus

1. **A lot with both a clear break and a close call of the same kind**, e.g. one yard fails and another is close. The lot is illegal; the kind's `has_` flag is set; its `close_` flag is also set; the hover panel shows both lists. (Test in Task 7.)
2. **Several homes or roof parts where one is close and another fails.** The row must end as `fails`, never `close`. `_keep_worst` must rank `close` between `passes` and `fails`. (Test in Task 1 and Task 3.)
3. **Older or undersized lots that are only close on a lot rule.** The older-lot excuse turns a close row into `older_lot`. The bulk checks' "marginal" fallback in `check_lot` must key on `CLOSE` rows, not on passing rows with numbers past the limit. (Test in Task 2.)
4. **A permit on file covering a close-call row.** The row becomes `permit_on_file`, and its close sentence goes when no row of that kind is still close. (Test in Task 7.)
5. **A planned-district lot whose ordinary-zoning result is close while its plan result is ok.** Ordinary flags and reasons are written, and the page uses them when "Judge them by ordinary zoning instead" is ticked. (Test in Task 7.)

---

### Task 1: The `CLOSE` status, the `judge` helper and `Findings.close_calls`

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/rule_results.py` (status constants near line 16; `margin_explanation` and `explain_margin`, lines 333–365; `BENEFIT_OF_DOUBT` and `YARD_BENEFIT_OF_DOUBT`, lines 99–105)
- Modify: `alx_zoning_illegal_homes/mapper/checks.py` (`_STATUS_RANK`, line 102; `Findings`, line 267; `check_lot`'s call to `explain_margin`, line 348)
- Test: `tests/test_rule_results.py`, `tests/test_checks.py`

**Interfaces:**
- Produces:
  - `CLOSE = "close"` in `rule_results.py`, exported alongside `FAILS` and the others.
  - `judge(measured: float, limit: float, slack: float, kind: str = "min", relative: bool = False) -> str` in `rule_results.py`. It returns `PASSES`, `CLOSE` or `FAILS`. `kind="min"` means measured must be at least limit; `"max"` means at most. With `relative=True`, slack is a share of the limit (`limit * slack`), otherwise a fixed amount.
  - `close_explanation(row: RuleResult) -> str | None` replaces `margin_explanation`. It returns the sentence for a `CLOSE` row with numbers, and `None` otherwise. `explain_margin` is renamed `explain_close_calls(results)` with the same fill-in-if-empty behavior.
  - `Findings.close_calls: list[Reason]`, default empty.
  - `_STATUS_RANK = {NO_RULE: 0, NOT_REQUIRED: 1, NOT_CHECKED: 2, PASSES: 3, CLOSE: 4, FAILS: 5}`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_rule_results.py`:

```python
@pytest.mark.parametrize("measured,limit,slack,kind,relative,expected", [
    (7.0, 7.0, 2.5, "min", False, "passes"),
    (6.0, 7.0, 2.5, "min", False, "close"),
    (4.5, 7.0, 2.5, "min", False, "close"),     # exactly at the slack: still close
    (4.4, 7.0, 2.5, "min", False, "fails"),
    (33.0, 30.0, 5.0, "max", False, "close"),
    (35.1, 30.0, 5.0, "max", False, "fails"),
    (0.52, 0.5, 0.10, "max", True, "close"),     # floor space ratio 0.52 vs 0.50 (+10%)
    (0.56, 0.5, 0.10, "max", True, "fails"),
])
def test_judge_gives_three_answers(measured, limit, slack, kind, relative, expected):
    assert judge(measured, limit, slack, kind, relative) == expected


def test_close_explanation_says_too_close_to_call():
    row = RuleResult("yard:left", "Left side yard", CLOSE, measured=6, required=7, unit="ft")
    text = close_explanation(row)
    assert "too close to call" in text and "6 ft" in text and "7 ft" in text
    assert "benefit of the doubt" not in text
    assert close_explanation(RuleResult("height", "Height", PASSES, measured=33, required=30,
                                        unit="ft", limit="max")) is None
```

Remove or rewrite the three existing tests in `tests/test_rule_results.py` that expect "benefit of the doubt" wording. They now describe `CLOSE` rows.

In `tests/test_checks.py`:

```python
def test_close_outranks_pass_and_fail_outranks_close():
    rows = {}
    for status in ("passes", "close", "passes"):
        _keep_worst(rows, RuleResult("yard:left", "Left side yard", status))
    assert rows["yard:left"].status == "close"
    _keep_worst(rows, RuleResult("yard:left", "Left side yard", "fails"))
    assert rows["yard:left"].status == "fails"
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_rule_results.py tests/test_checks.py -q`
Expected: FAIL with `ImportError` for `judge`, `CLOSE` and `close_explanation`.

- [ ] **Step 3: Implement**

Add `CLOSE`, `judge` and `close_explanation`, and rank `CLOSE` in `_STATUS_RANK`. Add `close_calls` to `Findings`. Copy for `close_explanation`, using the existing `_show` formatting:

- min: `"About {measured}, a little under the {required} minimum. That's within the map's measuring error, so it's too close to call."`
- max: `"About {measured}, a little over the {required} limit. That's within the map's measuring error, so it's too close to call."`
- For `yard:` rows, add this sentence: `"The city's building outlines are traced from roof edges, and eaves may reach up to 30 inches into a yard, so the walls may be far enough back."`

Delete `BENEFIT_OF_DOUBT`, `YARD_BENEFIT_OF_DOUBT` and `margin_explanation`. Every caller in `checks.py` (lines 699, 991, 1355, 1500, 1732, 1746, 2083, 2334, 2502, 2560, 2628) switches to `close_explanation`. Those calls only produce text for `CLOSE` rows, so until later tasks convert each check, they add nothing. That's expected.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_rule_results.py tests/test_checks.py -q`
Expected: PASS. The full suite may now show failures in tests that asserted "benefit of the doubt" text on passing rows. List them; each is fixed in the task that converts its check.

- [ ] **Step 5: Commit**

```bash
git add alx_zoning_illegal_homes/mapper/rule_results.py alx_zoning_illegal_homes/mapper/checks.py tests/test_rule_results.py tests/test_checks.py
git commit -m "Add a 'too close to call' result and one shared comparison for every check"
```

---

### Task 2: Lot size, width and frontage, and the older-lot rules

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_check_lot_area` (around line 661), `_check_townhouse_development` (692), `_check_width_and_frontage` (799, 807), `_lot_rule_margin` (863), `_excuse_older_lot` (818) and the 12-402 path `_judge_substandard_lot`, and the `marginal` test in `check_lot` (around line 320)
- Test: `tests/test_checks.py`, and `tests/test_undersized_lots.py` (or wherever the 12-402 tests live; find them with `grep -ln 12-402 tests`)

**Interfaces:**
- Consumes: `judge`, `CLOSE`, `Findings.close_calls` (Task 1).
- Produces: a lot rule row can be `CLOSE`, with a `Reason(kind, text)` in `findings.close_calls` (kind from `reason_kind(row.rule)`: `"lot_size"` or `"lot_width"`).

Close-call sentence pattern, used for every check from here on: the same wording as that check's failing reason, ending with `" That's within the map's measuring error, so it's too close to call."` For example: `"Lot is about 4,900 sq ft; the R-2-5 zone requires 5,000 sq ft. That's within the map's measuring error, so it's too close to call."`

- [ ] **Step 1: Write the failing tests**

```python
def test_lot_area_just_short_is_too_close_to_call():
    # R-2-5 asks 5,000 sq ft; 3% slack puts the clear-break line at 4,850.
    kinds, findings = check(box(0, 0, 49, 100), box(10, 30, 39, 60), "R-2-5",
                            block_face_lots=())   # no neighbor comparison
    row = next(r for r in findings.results if r.rule == "lot_area")
    assert row.status in ("close", "older_lot")
    assert "lot_size" not in kinds


def test_lot_width_just_short_is_close_and_listed():
    ...  # build a lot 48 ft wide where 50 ft is required (5% slack → 47.5);
    # assert row.status == "close", a "lot_width" Reason in findings.close_calls,
    # and "lot_width" not in kinds
```

Pick the zone and helpers so that one test hits each of: `close` with a close-call reason, `close` excused to `older_lot` in an older-lot zone (RA or RB), and in a 12-402 zone (R-2-5) a close row that 12-402 would excuse (→ `older_lot`) and one it wouldn't (→ stays `close`, never `fails`). Add one more test where a lot is close on lot size in an older-lot zone and its floor space would fail under one limit but pass under the other: the floor space row is `not_checked`, as today.

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_checks.py -q -k "close"`
Expected: FAIL. The rows come back `passes`.

- [ ] **Step 3: Implement**

Route each comparison through `judge(..., relative=True)` with `AREA_MARGIN` or `WIDTH_MARGIN`. On `CLOSE`, append to `findings.close_calls`. `_excuse_older_lot` collects rows that are `FAILS` **or** `CLOSE`. For each one it excuses, it sets `OLDER_LOT` and drops the matching reason or close call. The 12-402 path does the same. A `CLOSE` row that 12-402 does not excuse stays `CLOSE`. The `marginal` test in `check_lot` becomes `any(row.rule in LOT_RULES and row.status == CLOSE ...)`.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q`
Expected: the new tests pass. Existing tests that expected `passes` inside the slack for these rows now need `close`. Update each one, checking that the measurement really is past the limit.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Call lot size, width and frontage too close to call within the slack"
```

---

### Task 3: Yards

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_check_yards` and its `record` helper (around line 1270), `_front_row` (1347), `_contextual_front_row` (1487), `_side_rows` (1580) and `_counted_side_row` (1606), `_judge_yard` (1765, 1780), `_check_yards_without_front` (1830), `_check_named_street_setbacks` (2484; `CENTERLINE_MARGIN` when measured from the center)
- Test: `tests/test_front_yards.py`, `tests/test_named_street_setbacks.py`, `tests/test_checks.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `_judge_yard(record, record_close, name, label, gap, part_gaps, yard) -> tuple[str, float, str, Gap]`. The first item changes from a bool to a status (`PASSES`, `CLOSE` or `FAILS`). `_check_yards` keeps a `close_worst` dict beside `worst`, filled by `record_close(name, shortfall, text)`, so each yard adds at most one close-call sentence. A yard name that also has a clear break adds no close call. Its sentences go into `findings.close_calls` with kind `"yards"`.

- [ ] **Step 1: Write the failing tests**

One test for each of the following, each asserting the row status and the presence (or absence) of a `"yards"` entry in `findings.close_calls`:

- fixed side yard: 7 ft required, gap 6 → `close`; gap 4 → `fails`; gap 7.5 → `passes`
- taller-building ratio: rear yard needs 26 ft by height, part at 24 → `close`
- front yard fixed minimum: 25 ft required, at 23 → `close`
- front yard set by the neighbors: too close by 1 ft → `close`; too far back by 1 ft → `close`
- counted side yards (RM): a side measured 3 ft counts as a "maybe" yard. If the count needed is met only by counting it, the row is `close`.
- named-street setback measured from the centerline: short by 4 ft → `close` (5 ft slack)
- two homes on one lot, one yard close and the other failing → the row is `fails`, and no close call is listed for that yard
- yards with no street front known: short by 1 ft → `close`

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_front_yards.py tests/test_named_street_setbacks.py tests/test_checks.py -q -k "close"`
Expected: FAIL.

- [ ] **Step 3: Implement**

Convert each comparison to `judge(gap, required, DISTANCE_MARGIN, "min")`, or `"max"` for the too-far-back bound. Thread the status through `_side_rows` and `_rear_row` to the `RuleResult`s they build.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q`
Expected: PASS after updating existing tests whose rows now read `close`. Check each one is really inside the slack band.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Call yards too close to call within the slack"
```

---

### Task 4: Garages and sheds

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_accessory_yard_exception` (around line 1842), `_check_accessory_yards` (1869), `_check_accessory_sizes` (2126)
- Test: `tests/test_accessory_yards.py`, `tests/test_building_definitions.py`

**Interfaces:**
- Consumes: Tasks 1 and 3 (`_side_rows` and `_rear_row` now return three-way rows).
- Produces: `_accessory_yard_exception(facts, building, shed_area, other_garages, height, behind, nearest) -> tuple[str, str]`, where `behind` is now a status from `judge` rather than a bool. It returns `(status, explanation)`, with status one of `PASSES`, `CLOSE`, `NOT_CHECKED` or `FAILS`.

Rules (spec, "The garage exception in detail"). Each condition is judged with `judge`:

| Condition | Limit | Slack |
|---|---|---|
| shed floor area, each and in total | 100 sq ft (65 historic) | 10% |
| shed height | 10 ft (8 historic) | 5 ft |
| garage floor area | 250 sq ft (lot 2,500–7,999 sq ft) or 500 (8,000+) | 10% |
| garage height | 11.5 ft or 13.5 ft | 5 ft |
| garage distance from the side or rear line | 1 ft | 2.5 ft |
| garage behind the house's rear wall | 0 ft | 2.5 ft |

For each of the shed path and the garage path, the result is the worst of its conditions. The exception's result is the better of the two paths. A garage path that is not a clear break, and is less than 3 ft from the line with nothing else clearly failing, stays `NOT_CHECKED` when its distance is a clear pass (1–3 ft: doors, windows, alley unknown). When its distance is `CLOSE`, it becomes `CLOSE`. A garage drawn touching the line (0 ft) is therefore `CLOSE`. Unknown height stays `NOT_CHECKED`, as now. Forward of the house or in the front yard (lines 1918–1919) is also judged with `DISTANCE_MARGIN`: close → `CLOSE`. The `_check_accessory_sizes` comparisons (2145, 2150) use `judge` with `HEIGHT_MARGIN` and `FLOOR_AREA_MARGIN` (relative). Close calls go into `findings.close_calls` with kind `"yards"`, `"height"` or `"floor_area"`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_accessory_yards.py`, using the existing `_accessory_yards` helper (lot `box(0, 0, 100, 150)`, home `box(30, 40, 70, 80)`, R-12 by default). Pass `zone="R-2-5"` with a smaller lot where the 250 sq ft limit is needed; add a `lot` parameter to the helper if necessary.

```python
@pytest.mark.parametrize("x,area,height,expected", [
    (0.9, 200, 10, "close"),   # 0.9 ft from the line where 1 ft is needed
    (0.0, 200, 10, "close"),   # drawn touching the line
    (2.0, 200, 10, "not_checked"),  # 1–3 ft: doors, windows, alley unknown
    (4.0, 253, 10, "close"),   # 253 sq ft where 250 is allowed (lot under 8,000 sq ft)
    (4.0, 515, 10, "fails"),   # far too big
    (4.0, 200, 15, "close"),   # 15 ft where 11.5 is allowed (+5)
    (4.0, 200, 17, "fails"),
])
def test_rear_garage_on_a_small_lot_gets_the_usual_slack(x, area, height, expected): ...

def test_shed_just_over_100_sq_ft_is_too_close_to_call(): ...   # 102 sq ft, 7 ft tall, 0.6 ft from the line → "close"
def test_close_garage_lists_a_close_call_and_no_reason(): ...    # "yards" in close_calls kinds, not in reasons
```

Change the existing case `(12, 0.5, "fails")` in `test_rear_garage_checks_measurable_conditions_and_reports_unknowns` to `"close"`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_accessory_yards.py tests/test_building_definitions.py -q`
Expected: FAIL on the new cases.

- [ ] **Step 3: Implement the three-way exception and sizes**

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Give garages and sheds the usual slack, and call near-misses too close to call"
```

---

### Task 5: Floor space, height and open space

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py`: `_check_floor_area` (2064), `_check_height` (2303, 2315), `_check_height_near_street` (2543), `_check_height_at_rear` (2620), `_check_open_space` (2708, 2720), and the `marginal` comparison in `check_lot`, which must now compare whether **either** result is `FAILS` or `CLOSE`
- Test: `tests/test_checks.py`, `tests/test_heights.py`, `tests/test_height_near_street.py`, `tests/test_kr_stepback.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: rows `floor_area`, `height`, `height_near_street`, `height_at_rear`, `coverage` and `open_space` can be `CLOSE`, with close calls of kind `"floor_area"`, `"height"` or `"open_space"`.

- [ ] **Step 1: Write the failing tests**, one per rule:

- floor space at 105% of the limit → `close`; at 111% → `fails`
- height 33 ft against 30 → `close`; 36 → `fails`
- height near the street: a part 3 ft over the allowed height → `close`
- height at the rear stepback: 4 ft over → `close`
- coverage 2 points over the maximum → `close`; open space 2 points under → `close`
- `_permit_could_allow` notes appear on a close floor space row in a tract zone, as they do on a failing one

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q -k "close"`
Expected: FAIL on the new tests.

- [ ] **Step 3: Implement.** `_check_height_near_street`'s limit is `STREET_HEIGHT_RATIO * distance`. Its slack is applied to the distance (`CENTERLINE_MARGIN`), so judge `worst.roof.height` against `worst.allowed`, with slack `STREET_HEIGHT_RATIO * CENTERLINE_MARGIN`, kind `"max"`.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Call floor space, height and open space too close to call within the slack"
```

---

### Task 6: Mark the slack that picks a rule, and guard against missed judgments

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/checks.py` (lines 180, 1052, 1256, 1340, 1389–1390, 1533, 1559, 1578, 2346, 2349, 2737), `alx_zoning_illegal_homes/mapper/analyze.py` (1058), `alx_zoning_illegal_homes/mapper/places.py`
- Test: `tests/test_checks.py`

**Interfaces:** none new.

- [ ] **Step 1: Write the failing guard test**

```python
def test_every_use_of_slack_is_a_judgment_or_says_why_not():
    """Each *_MARGIN in checks.py is passed to judge(), or its line says it picks a rule."""
    source = Path(checks.__file__).read_text().splitlines()
    loose = [n for n, line in enumerate(source, 1)
             if re.search(r"\b[A-Z_]*MARGIN\b", line)
             and not re.match(r"\s*[A-Z_]*MARGIN\s*=", line)   # the definitions
             and "judge(" not in line
             and "# slack picks the rule" not in line]
    assert not loose, f"slack used outside judge() without a reason, lines {loose}"
```

Use a multi-line-aware check if `judge(` calls span lines. The simplest form is to keep each `judge(...)` call that names a margin on one line.

- [ ] **Step 2: Run it and confirm it fails**, listing the lines named in the spec's second list.

- [ ] **Step 3: Add the comment** `# slack picks the rule, not a judgment: <a few words why>` to each listed line. Any line the test flags that isn't on the spec's second list is a missed judgment: convert it as in Tasks 2–5 and add a test.

- [ ] **Step 4: Run the full suite.** Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Say why each remaining use of slack isn't a judgment, and test that none is missed"
```

---

### Task 7: Permits, lot records and map data

**Files:**
- Modify: `alx_zoning_illegal_homes/mapper/permits.py` (`apply_permits`, line 116)
- Modify: `alx_zoning_illegal_homes/mapper/analyze.py` (record around lines 1170–1210)
- Modify: `alx_zoning_illegal_homes/mapper/main.py` (`PROPERTY_NAMES`, `export` flags around line 169, status filters at lines 155, 195 and 232, and the printed summary in `main`)
- Modify: `alx_zoning_illegal_homes/mapper/lot_files.py` (status filter around line 205)
- Test: `tests/test_permits_on_file.py`, `tests/test_export.py`, `tests/test_lot_files.py`, `tests/test_analyze.py`

**Interfaces:**
- Consumes: `Findings.close_calls` (Task 1).
- Produces, for the page (Tasks 8 and 9):
  - lot `status`: `"illegal"` if there are reasons, otherwise `"close"` if there are close calls, otherwise `"ok"`
  - record keys `close_reasons: list[str]`, `close_kinds: list[str]`, `ordinary_close_reasons`, `ordinary_close_kinds`
  - GeoJSON properties: `close` (the close sentences, like `reasons`), `ordinary_close`, flags `close_<kind>: 1` and `ordinary_close_<kind>: 1`, and `id` for `"close"` lots too
  - lot files (`site/lots/<id>.json`): rows keep `status: "close"`. No new keys needed.

- [ ] **Step 1: Write the failing tests**

- `apply_permits`: a `CLOSE` floor space row with a matching permit → `permit_on_file`, and the `"floor_area"` close call is removed. A `CLOSE` row with a non-matching permit is left `CLOSE`.
- export: a record with `status="close"`, `close_reasons=["Side yard ... too close to call."]` and `close_kinds=["yards"]` gives properties `status == "close"`, `close == [...]`, `close_yards == 1`, `"has_yards" not in properties`, and `"id" in properties`.
- export: a record that is illegal for `"height"` and close for `"yards"` gives `has_height == 1`, `close_yards == 1` and `problems == 1`.
- export: a planned-district record with `ordinary_close_kinds=["height"]` gives `ordinary_close_height == 1`.
- lot files: a `"close"` lot gets a file written.

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests/test_permits_on_file.py tests/test_export.py tests/test_lot_files.py tests/test_analyze.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement.** In `apply_permits`, consider `CLOSE` rows as it does `FAILS` rows. Then, as it already does for reasons, drop close calls whose kind has no `CLOSE` row left. In `main`, print: `"{close:,} more are too close to call."` after the illegal line.

- [ ] **Step 4: Run the full suite.** Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A alx_zoning_illegal_homes tests
git commit -m "Carry close calls through permits, lot records and the map data"
```

---

### Task 8: The pop-up drawing

**Files:**
- Modify: `site/lot-drawing/table.js` (`LABELS`, `PILL_CLASS`, the bar class at line 57, `verdict` at line 65, the focus rule at line 111)
- Modify: `site/lot-drawing/scene.js` (the `failing` filter at line 170 and the `"fail"` tags)
- Modify: `site/index.html` CSS: `.pill.close`, `.tag.close`, `.bar.close`, and `--close` / `--close-soft` in both themes
- Test: `tests/site/table.test.mjs`

**Interfaces:**
- Consumes: rows with `status: "close"`.
- Produces: CSS variables `--close` and `--close-soft`, also used by Task 9.

- [ ] **Step 1: Write the failing tests** in `tests/site/table.test.mjs`:

```js
test("close calls get their own pill and bar", () => {
  const html = rulesTable({ label: "R-8", rules: [row({ status: "close", measured: 7800 })] }, null);
  assert.match(html, /pill close[^>]*>TOO CLOSE</);
  assert.match(html, /bar close/);
});
test("verdict lists breaks and close calls separately", () => {
  const v = verdict({ rules: [row(), row({ rule: "height", name: "Height", status: "close" })] });
  assert.match(v, /Breaks 1 rule/);
  assert.match(v, /Too close to call: .*Height/);
  assert.equal(verdict({ rules: [row({ status: "close" })] }).startsWith("Too close to call"), true);
});
test("close rows take keyboard focus like failing ones", () => { /* tabindex="0" on close rows */ });
```

Adjust the regexes to the table's real markup.

- [ ] **Step 2: Run them and confirm they fail**

Run: `node --test tests/site/*.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Implement.** In the scene, show close rows' tags with class `"tag close"` instead of `"tag fail"`. The height ceiling and the other fail-only overlays also appear for close rows, in the close color. Pick `--close` colors that stand apart from `--p1`…`--p4` (orange to red), `--ok` (gray-green) and `--older` (blue) in both themes; a violet works.

- [ ] **Step 4: Run the site tests.** Expected: PASS (all 39 existing tests plus the new ones).

- [ ] **Step 5: Commit**

```bash
git add site tests/site
git commit -m "Show close calls in the pop-up drawing"
```

---

### Task 9: The map page

**Files:**
- Modify: `site/index.html`: the legend (around line 487), `fillColorExpression` and `problemCountExpression` (around line 625), `updateHeadline` (around line 664) and its markup, `describe` (around line 732), and the "How to read this map" text (around line 497)

**Interfaces:**
- Consumes: properties `close`, `ordinary_close`, `close_<kind>` and `ordinary_close_<kind>` (Task 7), and `--close` (Task 8).
- Produces: nothing new.

- [ ] **Step 1: Implement the coloring.** Add `closeFlagFor(kind, inDistrict)`, returning `"ordinary_close_"` or `"close_"` plus the kind (the same rule as `flagFor`), and a `closeCountExpression()`. The order in `fillColorExpression` becomes: not checked → unchecked; problem count 0 and close count > 0 → `close`; problem count 0 → `ok`; then p1–p4 as now.

- [ ] **Step 2: Implement the legend and headline.** The legend gets a new line after "Breaks 4 or more": `Too close to call: within the map's measuring error of a limit`. Under the headline caption, a new line: `Another <strong>N</strong> are too close to call.` N counts checked lots that clearly break no selected rule but are close on at least one. Hide the line when N is 0 or no rule is selected. Rule checkbox counts don't change.

- [ ] **Step 3: Implement the hover panel.** In `describe`:
  - A lot with no reasons but with close sentences shows `<div class="verdict close">Too close to call:</div>` and the list of sentences, with the same 3-item limit and "Click for all" handling as reasons.
  - An illegal lot shows its reasons as now. When `full`, it adds a "Too close to call:" heading with its close sentences.
  - Planned districts use `ordinary_close` when judged by ordinary zoning. The "Under … instead" line mentions close calls when there are any.

- [ ] **Step 4: Update "How to read this map".** Add a paragraph: `"Too close to call" means a measurement is past a limit, but by less than the map's margin for measuring error. The map can't tell whether the home really breaks that rule.` Reword the measuring-error bullet so it no longer says a margin is given in the home's favor.

- [ ] **Step 5: Check it by hand.** Run `uv run create-map`, serve `site/`, and look at north Del Ray (Randolph, Raymond and Howell Avenues east of Mount Vernon Avenue) in both themes: lot colors, legend, headline, the hover panel for a close lot and for an illegal lot with close calls, the ordinary-zoning tick box on a planned-district lot, and the pop-up drawing. The sandbox may block the local server. If it does, ask the user to run `! python3 -m http.server -d site 8765` and check `http://127.0.0.1:8765` together.

- [ ] **Step 6: Commit**

```bash
git add site/index.html
git commit -m "Show too-close-to-call lots on the map, legend, headline and hover panel"
```

---

### Task 10: README and before-and-after counts

**Files:**
- Modify: `README.md`: "What gets checked" (the garage and shed paragraph around line 164) and "Limits" (around line 444)

- [ ] **Step 1: Update the README.**
  - The three answers.
  - The slack for each kind of measurement, now deciding "too close to call" instead of a pass.
  - Garages and sheds now get the usual slack, and a garage drawn touching a lot line is too close to call.
  - In "Limits", replace "Every check leaves a margin … gives it the benefit of the doubt" wording to match.

- [ ] **Step 2: Rebuild and compare.** Run `uv run create-map` (with `UV_CACHE_DIR="$TMPDIR/uv-cache"` inside the sandbox). Count illegal, close and ok lots citywide and on the north Del Ray streets (Randolph, Raymond, Mount Ida, Bellefonte, Howell, Mansion, Lloyds, Windsor, Custis). Compare with the baseline: citywide 12,076 illegal and 10,102 ok checked lots before this change. Expect about 3,500 lots to move from ok to close, and several hundred garage-only lots to move from illegal to close. Write the numbers into the pull request description, not the README.

- [ ] **Step 3: Run both test suites.**

Run: `.venv/bin/python -m pytest -p no:cacheprovider tests -q && node --test tests/site/*.test.mjs`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "Explain too close to call in the README"
```
