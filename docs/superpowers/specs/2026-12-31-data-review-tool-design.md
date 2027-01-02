# A local page for settling data conflicts by eye

The choices marked "owner" were made by the owner on 2026-12-31. The others are
the designer's calls, open to change.

## Why

For some buildings the city's data and the laser scan disagree, and the map has
to pick one. On some lots the pick decides whether the lot breaks a rule. The
owner can often settle those by looking at the building in Google Earth's 3D
view. This page lists those lots, shows what each source says, links to the spot
in Google Earth, and records which source the owner trusts for each one.

The owner expects to run reviews like this again for other kinds of conflicts.
So this is a general review tool with one first list, not a one-off page.

## Goals

- A command builds a review list: the lots where the source picked for a
  building decides the lot's answer.
- A second command starts a local server and opens a page that shows the list.
  For each lot the page shows the address, what's in question, what each source
  says, the lot's answer with each source, and a link to Google Earth.
- The owner picks one answer per item. The server saves it to a file in the
  repo at once.
- Later reviews add a new list builder and reuse the page and server as they
  are.
- Future agents working in this repo learn the tool exists and when to offer
  it: whenever two sources disagree and the owner could settle it by looking.
  This goes in a `CLAUDE.md` at the repo's root, which the repo doesn't have
  yet (owner).

## Non-goals

- Putting the answers into the map. That's a later step, once the owner is done
  (owner).
- Story counts and floor space. Floor space can't be seen from outside, and half
  stories are hard to judge from above.
- Hosting the page anywhere. It runs only on the owner's computer (owner).

## Anti-goals

- **Claude looking at Google imagery.** Google's rules forbid software that
  analyzes Street View images, and forbid using captured Google Earth views to
  build similar content. The owner looks. The tool never fetches, saves or
  screenshots anything from Google. It only builds links.
- **Losing answers.** Every pick is written to disk before the page shows it as
  saved.
- **A list too long to finish.** Only lots whose answer would change go in.

## Approaches

The open choice was how the page saves answers.

1. **A small local server (picked, owner).** One command opens the page and
   saves each pick to a file in the repo the moment it's made. It works in any
   browser and uses only Python's standard library.
2. **A plain file using Chrome's ability to write files.** No server, but only in
   Chrome, and Chrome asks for the answers file again every visit.
3. **A plain file that keeps answers in the browser, with a download button.**
   Simplest, but answers stay in one browser until downloaded, which is easy to
   forget during a long review.

The list itself could hold every conflict, or a random sample to set a general
rule. The owner wants specific lots fixed and doesn't expect one source to be
more trustworthy in general. So the list holds only lots whose answer the pick
would change (owner).

## What goes in the first list

There are three kinds of item. Each starts with the map as it is now and
switches one source:

| Kind | The map now uses | Switched to |
|---|---|---|
| Garage or shed height, where the two differ (`differs` in `scan/heights.csv`) | the city's height | the scan's |
| Garage or shed the city has a height for, where the scan sees no building (`only city` with `no building there`) | the building, at the city's height | no building |
| Home height, where the scan's clear roof and the city's peak are more than 3 ft apart | the scan's roof (`heights.py`) | the city's guess from its peak and stories |

The 3 ft for homes matches the slack the map already gives a scan height. It's
the gap between `city_height` and `scan_height` in `scan/heights.csv`, the two
peaks.

A lot goes in the list when its status (illegal, too close to call, or no problem
found) changes after the switch. A lot whose status stays the same, but whose
reasons change, is left out. The page shows the reasons with each source, so the
owner can still see what changes.

**How the switch is found (designer's call).** Run the whole analysis once as it
is. Then run it once per kind, with that kind's switch applied to every such
building at once, and compare each lot's status between the two runs. Each lot
is checked on its own, so switching every building at once shouldn't change a
neighbor's answer. The one known exception is the roof slope rule in RM and CD,
which compares a roof with the roofs nearby. If the alternative runs prove too
slow, the builder may rerun only the affected lots instead.

When a lot has more than one switched building of the same kind, it is one
item, and the table lists every building. A lot whose switch changes its answer
for two kinds is two items.

Only the lot's main status counts. Lots in planned districts also carry how they
would fare under ordinary zoning, and a change there alone doesn't put a lot in
the list (designer's call).

## What the owner can answer

For each item, exactly one of these:

- **City's data is right**
- **Laser scan is right**
- **Too close to call**: the owner can't safely say which is right (owner).
- **Neither is right**: for example, the garage has been torn down, or it's
  there but at neither height (designer's call).

And an optional note. Picking again replaces the earlier answer. Clearing an
answer is allowed.

## The page

Plain HTML, CSS and JavaScript with no build step, like `site/`. One table, one
row per item:

```
 #  Address          What's in question     City says     Scan says     Answer now → switched   Look   Your answer
 1  12 E Oak St      Garage height          9 ft          16.3 ft       ok → illegal            Earth  (•)City ( )Scan ( )Too close ( )Neither  [note]
 2  401 N Ware St    Is this garage there?  12 ft         no building   illegal → ok            Earth  ...
```

- A count of answered items out of the total, and a toggle to show only the
  unanswered ones.
- Each row can open to show the lot's reasons under each source, so the owner
  can see which rule is at stake.
- The Earth link opens in a new tab, centered on the building and tilted so its
  height shows. The link has this form:
  `https://earth.google.com/web/@<lat>,<lon>,<ground>a,<distance>d,35y,0h,60t,0r`.
  The builder should check by hand that it opens where it should.
- A row shows its answer as saved only after the server confirms it. If saving
  fails, the row says so and keeps the pick unsaved.

## Files and commands

- `alx_zoning_illegal_homes/review/`: the package.
  - `server.py`: the server, built on Python's built-in `http.server`. It serves
    the page, a review's items and its answers, and accepts answers. It listens
    only on `127.0.0.1`.
  - `page/`: the page's HTML, CSS and JavaScript.
  - `lists/heights.py`: the first list builder. Later builders go beside it.
- `reviews/<name>/items.json`: a built list, kept in git so the answers always
  have the list they answered.
- `reviews/<name>/answers.json`: the answers, kept in git.
- `uv run build-review heights` builds or rebuilds the list.
  `uv run review heights` starts the server and opens the page.

### A list's format

```json
{
  "name": "heights",
  "title": "Building heights where the source decides the answer",
  "built": "2026-12-31",
  "sources": ["City's data", "Laser scan"],
  "items": [
    {
      "id": "garage-height:11869414.7,6981019.9",
      "address": "12 E Oak St",
      "lot_id": 1234,
      "question": "Garage height",
      "values": {"City's data": "9 ft", "Laser scan": "16.3 ft"},
      "status": {"City's data": "ok", "Laser scan": "illegal"},
      "reasons": {"City's data": [], "Laser scan": ["..."]},
      "lat": 38.81, "lon": -77.05, "ground": 15.0
    }
  ]
}
```

The page reads the choices from `sources` and always adds "Too close to call"
and "Neither is right". So a later review can name other sources, such as "the
assessor", without changing the page.

**Item ids.** The city renumbers its buildings, so an id is the kind plus the
building's center in state plane feet, rounded to 0.1 ft, as in
`scan/heights.csv`. A lot with several switched buildings uses the first one's
id.

### Answers

```json
{
  "garage-height:11869414.7,6981019.9": {
    "answer": "Laser scan",
    "note": "Two-story garage, clearly taller than the house's first floor",
    "answered": "2026-12-31T15:04:00",
    "values": {"City's data": "9 ft", "Laser scan": "16.3 ft"}
  }
}
```

Each answer keeps a copy of the values it was given, so a later rebuild of the
list can tell when the data under an answer has changed. Rebuilding a list never
touches `answers.json`. Answers whose item has dropped out of the list are kept.
The page lists them at the bottom as "no longer in the list".

The server writes the whole file each time: first to a temporary file, then
renamed over the old one, so a crash can't leave half a file.

## Testing

- The list builder: small, made-up lots where the switch does and doesn't change
  the status. Tests go in `tests/test_review_heights.py`.
- The server: saving, replacing and clearing an answer, a bad request, and the
  file surviving a failed write. Tests go in `tests/test_review_server.py`.
- The page: the JavaScript that turns a list and its answers into rows, tested
  the way `tests/site/` tests the map page.
- By hand: open a few Earth links, and run one review end to end.

## Left to the builder

- How to switch home heights to the city's guess in the second run. Emptying the
  home's `roof` faces, which `building_height` already treats as "no scan
  reading", looks like the simplest way.
- Converting state plane feet (EPSG:2283) to latitude and longitude, and the
  ground level and distance for the Earth link.
- The page's look, within the project's existing style.
- Whether to sort the list by address, by kind, or by how far apart the values
  are.
