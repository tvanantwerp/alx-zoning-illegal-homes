# Notes for agents

## Data review page

When two sources disagree about something the owner could settle by looking
at the building in Google Earth's 3D view, and the choice changes lots'
answers, offer a review. The owner decides whether to run it.

- `uv run build-review <name>` builds the list. `uv run review <name>` serves
  the page on 127.0.0.1, and the owner answers there.
- A new kind of review is a builder in `alx_zoning_illegal_homes/review/lists/`,
  registered in `BUILDERS`. The page and server stay as they are. The item
  format, and why the list holds only lots whose answer changes, are in
  `docs/superpowers/specs/2026-12-31-data-review-tool-design.md`.
- The owner does all the looking at Google imagery. Agents only build links,
  because Google's terms forbid software that analyzes its images.
- `reviews/<name>/answers.json` is the owner's record of decisions. Leave it
  as the owner wrote it. `create-map` applies it through
  `alx_zoning_illegal_homes/review/decisions.py`; a new kind of review that
  should change the map adds its applier there.
