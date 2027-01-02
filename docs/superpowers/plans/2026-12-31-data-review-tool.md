# Data Review Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local page where the owner settles, lot by lot, which source to trust when the city's data and the laser scan disagree and the choice decides the lot's answer.

**Architecture:** `build-review heights` runs the map's analysis once as is and once per kind of conflict with that kind switched to the other source, and writes the lots whose status changes to `reviews/heights/items.json`. `review heights` starts a server built on the standard library, bound to `127.0.0.1`. It serves a plain HTML/JS page and writes each answer to `reviews/heights/answers.json`. The page and server know nothing about heights: a later review only adds a list builder.

**Tech Stack:** Python 3.11 with geopandas and the standard library `http.server`, plain HTML/CSS/JS, pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-31-data-review-tool-design.md`

## Global Constraints

- No new dependencies. The server uses only Python's standard library.
- The server listens only on `127.0.0.1`.
- Nothing is fetched, saved or screenshotted from Google. The tool only builds links.
- The answer choices are the list's `sources`, then always "Too close to call" and "Neither is right".
- Item ids: `<kind>:<x>,<y>`, the building's center in state plane feet (EPSG:2283), rounded to 0.1 ft.
- The home-height gap is more than 3 ft between `city_height` and `scan_height` in `scan/heights.csv`.
- A lot goes in the list only when its main `status` changes. `ordinary_*` fields don't count.
- Rebuilding a list never touches `answers.json`.
- Answers are written to a temporary file and then renamed over the old one.
- In the sandbox: prefix `uv` with `UV_CACHE_DIR="$TMPDIR/uv-cache"`. Binding a port and `git commit` need the sandbox off. A full analysis takes about 6 minutes, so run it in the background.
- Plain language in all text the owner sees, following the project's existing style (see `README.md`).

## Review Focus

1. **First run, no answers file yet.** The page loads with nothing answered, and the first pick creates the file. Test: `test_answers_start_empty_when_the_file_is_missing` (Task 3).
2. **The list is rebuilt after answering.** An answer whose item's values changed is flagged on its row. An answer whose item left the list is shown under "No longer in the list", never dropped. Tests: `test_rebuilding_keeps_answers` (Task 2), and `"flags an answer whose values changed"` and `"lists answers whose item is gone"` (Task 5).
3. **A note with quotes, `<`, `&` or non-English text.** It round-trips through the file unchanged (`ensure_ascii=False`) and is escaped on the page. Tests: `test_note_round_trips_exactly` (Task 3) and `"escapes notes and addresses"` (Task 5).
4. **Another web page POSTing to the local server.** Requests whose `Origin` isn't the server's own get 403. Test: `test_post_from_another_origin_is_refused` (Task 4).
5. **The chosen port is already taken, or two quick picks on one row.** The default port is 0, so the system picks a free one and the URL is printed. Writes are serialized with a lock, and the last pick wins. Test: `test_two_quick_answers_leave_one_whole_answer` (Task 4) and `"saves for one row run one after another"` (Task 5).

---

### Task 1: A way to switch sources in the analysis

Set up first: work in a new worktree on branch `claude/data-review`, made from `main` with superpowers:using-git-worktrees (`git worktree add` needs the sandbox off). Copy the spec and this plan in, and commit them as the first commit.

**Files:**
- Modify: `alx_zoning_illegal_homes/scan/heights.py` (add `match_table`, and rewrite `fill_missing_heights` to use it)
- Modify: `alx_zoning_illegal_homes/mapper/analyze.py:928` (`analyze`) and `:771` (`_load_buildings`)
- Test: `tests/test_scan.py`

**Interfaces:**
- Produces: `match_table(buildings: gpd.GeoDataFrame, table: pd.DataFrame) -> pd.Series`. It maps a building's index to its table row's index, using the existing rule: center within `MAX_CENTER_SHIFT` (2 ft), and area within `MAX_SIZE_CHANGE` (5%). At most one row per building, the nearest. Unmatched buildings are left out.
- Produces: `analyze(keep_facts: dict | None = None, switch: Callable[[gpd.GeoDataFrame], gpd.GeoDataFrame] | None = None)`. When given, `switch` is applied to the buildings right after `_load_buildings()`, before they are placed on lots.

- [ ] **Step 1: Write the failing tests** in `tests/test_scan.py`:
  - `test_match_table_pairs_a_building_with_the_row_at_its_center`: one square building and two rows, one 1 ft off at the same area, one 10 ft off. Expect `{building_index: near_row_index}`.
  - `test_match_table_skips_a_row_of_a_different_size`: same center, area 10% larger. Expect an empty Series.
  - The existing `fill_missing_heights` tests stay as they are and must still pass.
- [ ] **Step 2: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest tests/test_scan.py -v`. Expect the two new tests to FAIL on import.
- [ ] **Step 3: Implement** `match_table`, and make `fill_missing_heights` call it on its blank garages. Add the `switch` parameter to `analyze`, and document it in the docstring in the project's plain style.
- [ ] **Step 4: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest -q`. Expect everything to pass.
- [ ] **Step 5: Commit** "Let the analysis run with one source switched for chosen buildings" (sandbox off).

### Task 2: The heights list builder and `build-review`

**Files:**
- Create: `alx_zoning_illegal_homes/review/__init__.py`, `review/lists/__init__.py`, `review/lists/heights.py`, `review/build.py`
- Modify: `pyproject.toml` (`[project.scripts]`: `build-review = "alx_zoning_illegal_homes.review.build:main"`)
- Test: `tests/test_review_heights.py`

**Interfaces:**
- Consumes: `match_table`, and `analyze(switch=...)` (Task 1). `load_table` and the labels in `scan/heights.py`.
- Produces, in `review/lists/heights.py`:
  - `Kind`, a dataclass with `name: str` (`"garage-height"`, `"missing-garage"`, `"home-height"`), `question: str` (`"Garage or shed height"`, `"Is this garage or shed there?"`, `"Home height"`), `map_uses: str` (the source the map uses now: `"City's data"` for the first two, `"Laser scan"` for homes), `rows(table) -> pd.DataFrame`, `switch(buildings, matched: pd.Series, table) -> gpd.GeoDataFrame`, and `values(row) -> dict[str, str]`.
  - `KINDS: tuple[Kind, ...]`, the three kinds.
  - The rows each kind picks: garage height is `type == "Garage or shed"` and `label == "differs"`. Missing garage is `type == "Garage or shed"`, `label == "only city"` and `reading == "no building there"`. Home height is `label == "differs"`, `reading == "clear"` and `abs(city_height - scan_height) > 3`, and its switch acts only on matched buildings with `is_home`.
  - The switches: garage height sets `height = scan_height` and `height_from_scan = True`. Missing garage drops the matched buildings. Home height sets `roof` to `[]`.
  - The value text: garages give `"9 ft"` and `"16.3 ft"`, and a missing garage gives the city's height and `"No building"`. Homes give `"Peak 34 ft"` and `"Peak 38.2 ft"`. Use `:g` after rounding to 0.1.
  - `changed_lots(base: gpd.GeoDataFrame, switched: gpd.GeoDataFrame) -> list[int]`: the lot indexes whose `status` differs.
  - `items_for(kind: Kind, rows: pd.DataFrame, base, switched) -> list[dict]`. Each row's center is joined to a lot polygon in `base` (`sjoin`, `within`). Only rows on lots from `changed_lots` are kept, grouped into one item per lot. Each item has the fields in the spec's "A list's format". `status` and `reasons` are keyed by source: the map's current source gets `base`, the other gets `switched`. `reasons` is `reasons + close_reasons`. When a lot has several rows, `values` joins them with `"; "`. `lat`/`lon` come from EPSG:2283 to EPSG:4326, and `ground` is the row's `ground` (feet).
  - `build() -> dict`: the whole list, with name `"heights"`, title `"Building heights where the source decides the answer"`, `built` (today's ISO date), sources `["City's data", "Laser scan"]`, and items sorted by address.
- Produces, in `review/lists/__init__.py`: `BUILDERS: dict[str, Callable[[], dict]] = {"heights": heights.build}`.
- Produces, in `review/build.py`: `REVIEWS_DIR = <repo>/reviews`, `write_list(review: dict, folder: Path) -> Path` (writes `items.json` with `indent=1`, `ensure_ascii=False`, and creates the folder), and `main()` (argument: a name from `BUILDERS`). It prints how many items each kind added.

- [ ] **Step 1: Write the failing tests** in `tests/test_review_heights.py`, with small made-up GeoDataFrames (two lot squares, `status`, `reasons` and `close_reasons` columns, CRS EPSG:2283) and table rows. No real data:
  - `test_changed_lots_lists_only_lots_whose_status_moves`: base `["ok", "illegal"]`, switched `["illegal", "illegal"]`, gives `[0]`.
  - `test_garage_rows_are_garages_that_differ`, `test_missing_garage_rows_are_city_only_with_no_building`, `test_home_rows_need_a_clear_reading_more_than_3_ft_apart` (3.0 ft is out, 3.1 ft is in).
  - `test_garage_switch_uses_the_scan_height_and_marks_it`, `test_missing_garage_switch_drops_the_building`, `test_home_switch_empties_only_home_roofs`.
  - `test_item_keys_status_by_source`: for a garage item, `status["City's data"]` is base, `status["Laser scan"]` is switched. For a home item it's the other way round.
  - `test_two_rows_on_one_lot_make_one_item` (its id uses the first row's rounded center, and `values` are joined with "; ").
  - `test_item_id_is_kind_and_rounded_center`: a row at x 11869414.74, y 6981019.86 gives `"garage-height:11869414.7,6981019.9"`.
  - `test_rebuilding_keeps_answers`: `write_list` into a `tmp_path` folder that holds `answers.json` leaves that file byte for byte the same.
- [ ] **Step 2: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest tests/test_review_heights.py -v`. Expect FAIL on import.
- [ ] **Step 3: Implement** the files above. `build()` calls `analyze()` once as is, then once per kind with `switch=lambda b: kind.switch(b, match_table(b, rows), table)`.
- [ ] **Step 4: Run** the tests. Expect PASS. Then run the whole suite.
- [ ] **Step 5: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run build-review heights` in the background (about 25 minutes). Check that `reviews/heights/items.json` exists and the printed counts are believable. Spot-check two items against `site/lots.geojson`. Report the counts to the owner. If the list is far longer than a few hundred, say so before going on.
- [ ] **Step 6: Commit** the code and `reviews/heights/items.json`: "Build a list of lots where the city's data or the scan decides the answer" (sandbox off).

### Task 3: Saving answers

**Files:**
- Create: `alx_zoning_illegal_homes/review/answers.py`
- Test: `tests/test_review_answers.py`

**Interfaces:**
- Produces: `EXTRA_CHOICES = ("Too close to call", "Neither is right")`.
- Produces: `load_answers(path: Path) -> dict` (`{}` when the file is missing).
- Produces: `save_answer(path: Path, review: dict, item_id: str, answer: str | None, note: str = "") -> dict | None`. It raises `ValueError` for an id not in `review["items"]`, or an answer not in `review["sources"] + EXTRA_CHOICES`. When `answer` is None, it removes the entry and returns None. Otherwise it stores and returns `{"answer", "note", "answered" (local time, ISO, to the second), "values" (copied from the item)}`. It writes with `indent=1` and `ensure_ascii=False`, to `path.with_suffix(".tmp")` and then `os.replace`.

- [ ] **Step 1: Write the failing tests:**
  - `test_answers_start_empty_when_the_file_is_missing`.
  - `test_saving_stores_answer_note_time_and_values`.
  - `test_saving_again_replaces_the_answer`.
  - `test_clearing_removes_the_answer`.
  - `test_unknown_item_or_choice_is_refused` (both raise `ValueError`, and the file is unchanged).
  - `test_extra_choices_are_always_allowed`.
  - `test_note_round_trips_exactly` (`'Say "hi" <b> & 3½ ft, café'`).
  - `test_answers_for_items_no_longer_listed_are_kept` (saving answer B leaves an existing answer for an id not in the list alone).
  - `test_failed_write_leaves_the_old_file` (monkeypatch `os.replace` to raise. The old file still parses, with the old answer).
- [ ] **Step 2: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest tests/test_review_answers.py -v`. Expect FAIL.
- [ ] **Step 3: Implement** `answers.py`.
- [ ] **Step 4: Run** the tests. Expect PASS.
- [ ] **Step 5: Commit** "Save review answers to a file, safely" (sandbox off).

### Task 4: The server and `review`

**Files:**
- Create: `alx_zoning_illegal_homes/review/server.py`
- Modify: `pyproject.toml` (`review = "alx_zoning_illegal_homes.review.server:main"`)
- Test: `tests/test_review_server.py`

**Interfaces:**
- Consumes: `load_answers` and `save_answer` (Task 3), and `REVIEWS_DIR` (Task 2).
- Produces: `make_server(folder: Path, port: int = 0) -> ThreadingHTTPServer`, bound to `127.0.0.1`. The routes:
  - `GET /`: `page/index.html`.
  - `GET /page/<name>`: only the files in `review/page/`, chosen by exact name. Anything else is 404.
  - `GET /api/list`: `items.json`.
  - `GET /api/answers`: the answers.
  - `POST /api/answers`: body `{"id", "answer", "note"}`. It returns 200 with `{"id", "saved": <record or null>}`, 400 with `{"error": <plain sentence>}` for a `ValueError` or bad JSON, and 403 when an `Origin` header is present and isn't `http://127.0.0.1:<port>`.
  - One `threading.Lock` around each save.
- Produces: `main()`, with arguments `name`, `--port` (default 0) and `--no-open`. It prints `Reviewing <title> at http://127.0.0.1:<port>/ — press Ctrl+C to stop`, opens the browser with `webbrowser.open` unless `--no-open` is given, and exits cleanly on Ctrl+C. If `items.json` is missing, it says to run `uv run build-review <name>` and exits with code 1.

- [ ] **Step 1: Write the failing tests.** Start the server on a thread with `make_server(tmp_path)` and a tiny `items.json`, then use `urllib.request`:
  - `test_page_list_and_answers_are_served`.
  - `test_posted_answer_is_saved_to_the_file`.
  - `test_bad_choice_gets_400_with_a_reason`.
  - `test_post_from_another_origin_is_refused` (`Origin: http://evil.example` gets 403, and nothing is saved).
  - `test_files_outside_the_page_folder_are_not_served` (`/page/../server.py` gets 404).
  - `test_two_quick_answers_keep_the_last` (two POSTs from two threads, and the file holds one of them, whole).
- [ ] **Step 2: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest tests/test_review_server.py -v` with the sandbox off (it binds a port). Expect FAIL.
- [ ] **Step 3: Implement** `server.py`. For now, a placeholder `review/page/index.html` that says "Review page" is enough.
- [ ] **Step 4: Run** the tests. Expect PASS.
- [ ] **Step 5: Commit** "Serve a review page that saves answers as they are made" (sandbox off).

### Task 5: The page

**Files:**
- Create: `alx_zoning_illegal_homes/review/page/index.html`, `review/page/review.js` (an ES module), `review/page/review.css`
- Test: `tests/review/page.test.mjs`

**Interfaces:**
- Consumes: `/api/list` and `/api/answers` (Task 4). The item fields from Task 2.
- Produces, as pure functions exported from `review.js`, which the test imports:
  - `earthLink(item) -> string`: `https://earth.google.com/web/@<lat>,<lon>,<ground in m>a,120d,35y,0h,60t,0r`, with lat/lon to 6 places, and ground converted from feet to meters (× 0.3048) at 1 place.
  - `choices(review) -> string[]`: `review.sources` followed by "Too close to call" and "Neither is right".
  - `rowHtml(item, answer, choices) -> string`: one table row. It holds the address, the question, one value cell per source, `status` as "now → switched" using the map's words ("illegal", "too close to call", "no problem found", "not checked" for `illegal`, `close`, `ok`, `not_checked`), an "Earth" link with `target="_blank" rel="noopener"`, one radio per choice, a "Clear" button, a note field, and a details row with each source's reasons. Every text is escaped.
  - `progress(review, answers) -> {answered, total}`: counts only answers whose id is in the list.
  - `changedSinceAnswered(item, answer) -> boolean`: true when `answer.values` differs from `item.values`.
  - `orphans(review, answers) -> [id, answer][]`.
- The rest of `review.js` wires the page: load both files, render, POST on a radio change and on the note's `change` event, and mark the row "Saved" only after a 200. On an error, the row shows "Not saved: <reason>" and keeps the pick. There's a "Show only unanswered" checkbox, a progress line at the top, and "No longer in the list" at the bottom. A row whose values changed shows "The data changed since you answered".
- The look follows `site/index.html`'s fonts and colors.

- [ ] **Step 1: Write the failing tests** in `tests/review/page.test.mjs` with `node:test`:
  - `"builds the Earth link at the building"`: lat 38.81, lon -77.05, ground 50 ft gives `@38.810000,-77.050000,15.2a,120d,35y,0h,60t,0r`.
  - `"offers each source plus the two extra choices"`.
  - `"marks the saved choice"`.
  - `"shows the answer now and switched"`.
  - `"escapes notes and addresses"` (`<b>` in a note or address never appears as a tag).
  - `"counts progress only for listed items"`.
  - `"flags an answer whose values changed"`.
  - `"lists answers whose item is gone"`.
- [ ] **Step 2: Run** `node --test tests/review/`. Expect FAIL.
- [ ] **Step 3: Implement** the page.
- [ ] **Step 4: Run** `node --test tests/review/` and the whole pytest suite. Expect PASS.
- [ ] **Step 5: Try it by hand** (sandbox off): `uv run review heights --no-open`. Open the URL with Playwright. Answer one item, reload, and check that the answer stays. Clear it. Write a note. Check that `reviews/heights/answers.json` matches, then delete the file. Don't open the Earth links yourself, since that would mean looking at Google's imagery. Ask the owner to open three and say whether each lands on the right building at a useful angle. If they don't, adjust the camera settings in `earthLink` and in its test.
- [ ] **Step 6: Commit** "Add the review page" (sandbox off).

### Task 6: Tell people and future agents

**Files:**
- Create: `CLAUDE.md` at the repo's root
- Modify: `README.md` (a short "Reviewing data conflicts" section after "Run it")

Use the mattpocock-skills:writing-for-agents skill for `CLAUDE.md`.

- [ ] **Step 1: Write `CLAUDE.md`.** It should say:
  - **The tool exists.** There's a local review page that settles conflicts by the owner's eye, with the two commands.
  - **When to offer it:** whenever two sources disagree on something the owner could see from outside in Google Earth's 3D view, and the choice changes lots' answers. Offer it; don't run it unasked.
  - **Adding a review:** write a builder in `review/lists/`, register it in `BUILDERS`, and use the item format from the spec.
  - **Google's rules:** agents must not look at or analyze Google imagery themselves. The owner does the looking.
  - **The answers:** `reviews/<name>/answers.json` is the owner's decisions. Read it when asked to apply them. Never edit or delete it.
  - **The spec:** link to it.
- [ ] **Step 2: Write the README section,** for human readers: what the review page is for, the two commands, where answers go, and that the page needs a terminal left running.
- [ ] **Step 3: Run** `UV_CACHE_DIR="$TMPDIR/uv-cache" uv run pytest -q` and `node --test tests/review/`. Expect everything to pass.
- [ ] **Step 4: Commit** "Tell readers and agents about the review page" (sandbox off).
