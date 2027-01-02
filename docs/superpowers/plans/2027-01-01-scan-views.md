# Scan Views Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show, in each review row, the laser scan's points around the building: a side view, a top view, and a 3D view the owner can spin.

**Architecture:** `build-review` cuts each item's points out of the scan into `reviews/<name>/points/<file>.json`. The server serves those files by exact name. The page draws the flat views on canvases as rows scroll into view, and opens a three.js view on demand.

**Tech Stack:** Python with laspy (already in the `scan` group) and shapely, plain JS with canvas, three.js 0.187.0 copied into the page folder, pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2027-01-01-scan-views-design.md`, which adds to `docs/superpowers/specs/2026-12-31-data-review-tool-design.md`.

## Global Constraints

- The points files are kept out of git. three.js is committed, under `review/page/vendor/`.
- The point codes are 0 ground, 1 roof, 2 other, 3 passed through. Coordinates are whole tenths of a foot from the item's center and its ground level.
- The margin around the buildings is 15 ft.
- No new dependencies.

## Review Focus

1. **An item whose building has no points** (a shed the scan can't see). The views draw the ground and the city's line, and say "The scan has no points here" when there are none at all. Test: `test_an_empty_area_still_writes_a_file` (Task 1), and `"draws nothing but a note when there are no points"` (Task 3).
2. **A lot with several buildings.** Every outline is drawn, and each building's lines are labeled. Test: `test_every_building_of_an_item_is_outlined` (Task 1).
3. **A points file that's missing, or that fails to load.** The row says "No scan view for this lot" and keeps working. This is checked by hand (Task 3).
4. **A points request for a path outside the folder** gets 404. Test: `test_points_outside_the_folder_are_not_served` (Task 2).
5. **Many rows on one page.** Rows load their points only when scrolled into view. This is checked by hand (Task 3).

---

### Task 1: Items carry their buildings, and the build cuts out their points

**Files:** Modify `review/lists/heights.py` and `review/build.py`. Create `review/points.py`. Modify `.gitignore` (`reviews/*/points/`). Test in `tests/test_review_points.py`, and extend `tests/test_review_heights.py`.

**Interfaces:**
- `items_for` adds `item["buildings"] = [{"x", "y", "area", "city_height", "scan_height", "ground"}]`, one per row, with blanks as `None`.
- `review/points.py`:
  - `MARGIN = 15.0`.
  - `pack(points: np.ndarray, origin: tuple[float, float], ground: float) -> list[int]` takes `read_points` rows, gives a flat `[x, y, z, code, ...]`.
  - `long_side(outlines: list) -> float` gives the angle of the long side of the rectangle around the outlines, in degrees.
  - `points_file(item: dict, outlines: list, points: np.ndarray) -> dict` gives `{"origin", "ground", "angle", "outlines" (local tenths), "buildings" (heights above ground, in ft), "points"}`.
  - `write_points(review: dict, folder: Path, read=read_points, find_tiles=...) -> None` finds each item's outlines by matching its buildings to `loader.load_buildings()` with `match_table`, reads the points over the outlines plus `MARGIN`, writes `folder/points/<n>.json` with `n` the item's position, and sets `item["points"] = "<n>.json"`.
- `build.main` calls `write_points(review, folder)` before `write_list`.

- [ ] Write the failing tests: `test_pack_codes_ground_roof_other_and_passed_through`, `test_pack_is_relative_to_center_and_ground_in_tenths`, `test_long_side_of_a_wide_box_is_0_and_of_a_tall_box_is_90`, `test_every_building_of_an_item_is_outlined`, `test_an_empty_area_still_writes_a_file`, and, in the heights tests, `test_items_list_their_buildings`.
- [ ] Run them, and see them fail. Implement. Run the whole suite. Commit.

### Task 2: The server serves points and the page's library

**Files:** Modify `review/server.py`. Add `review/page/vendor/three.module.js`, `three.core.js` and `OrbitControls.js` (0.187.0). Test in `tests/test_review_server.py`.

- `GET /api/points/<name>` serves `folder/points/<name>` only when `<name>` is exactly one of that folder's files.
- `/page/<path>` also serves files in `page/vendor/`, again only by exact relative path.
- [ ] Write the failing tests: `test_points_file_is_served`, `test_points_outside_the_folder_are_not_served`, and `test_library_files_are_served`. Run them, and see them fail. Implement. Run the suite. Commit.

### Task 3: The page draws the views

**Files:** Modify `review/page/review.js`, `index.html` and `review.css`. Create `review/page/scan-view.js`. Test in `tests/review/scan-view.test.mjs`.

- Pure functions, exported from `scan-view.js`:
  - `decode(file) -> {x, y, z, code}`, as Float32Arrays in feet.
  - `sideCoordinates(decoded, angleDegrees) -> {u, z}`, where u runs along the long side.
  - `pointColor(code) -> string`, with pale for 3.
  - `heightLines(file) -> [{label, height}]`, one per source per building, such as "City 9 ft" and "Scan 16.3 ft", leaving out blanks.
- The wiring: an IntersectionObserver loads `/api/points/<item.points>` and draws two canvases, 240 by 160. A "3D" button opens a dialog with a three.js scene of the points, with the outline rings at the ground and at each height, and OrbitControls. An import map points `three` and `three/addons/controls/OrbitControls.js` at `/page/vendor/`.
- [ ] Write the failing tests: `"decodes tenths into feet"`, `"side view runs along the long side"`, `"passed-through points are pale"`, `"height lines skip a missing scan height"`, and `"draws nothing but a note when there are no points"` (for the `noPoints(file)` helper). Run them, and see them fail. Implement. Run the tests.
- [ ] Rebuild the list (about 25 minutes), keeping the owner's answers. Check by hand: the views draw, 3D spins, a missing file says so, and rows load as they scroll. Commit the list.
