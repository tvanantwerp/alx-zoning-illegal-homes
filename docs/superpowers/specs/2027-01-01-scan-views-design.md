# What the laser saw, on the review page

An addition to `2026-12-31-data-review-tool-design.md`. The owner approved it
on 2027-01-01. The choices marked "owner" are theirs. The rest are the
designer's calls.

## Why

To choose between the city's figure and the scan's, the owner wants to see the
points the laser hit around the building. A roof under a tree, a shed the scan
missed, or a wrong city height are plain in the points.

## What the owner sees

- **In each row, a side view and a top view, drawn flat (owner).**
  - The points are colored by what the laser hit: ground, roof, or other
    surfaces. Points where the pulse went on to something lower, such as
    leaves, are pale.
  - The side view looks at the building's long side. It draws the city's and
    the scan's heights as labeled lines over the ground.
  - The top view shades the points by height and draws the city's outline.
  - The area shown is the building and about 15 ft around it.
- **A "3D" button opens a view the owner can spin (owner).** It shows the same
  points, with the city's outline drawn at the ground, at the city's height,
  and at the scan's height.
- The views load as a row scrolls into view, so the page stays quick.

## How it's built

- The list builder adds a `buildings` field to each item, one entry per
  building: its center, area, the city's height, the scan's height, and the
  ground level.
- `build-review` then cuts the scan's points out around each item's buildings.
  It writes one small file per item to `reviews/<name>/points/`, and names the
  file in the item's `points` field. Those files stay out of git: they can be
  remade from the scan, which is only on this computer.
- Each points file holds the buildings' outlines, the direction of the long
  side, and the points. The points are whole tenths of a foot, measured from
  the building's center and from the ground, packed four numbers per point.
  The fourth is what the point hit: 0 ground, 1 roof, 2 other, 3 passed
  through.
- The server serves the points files by exact name only.
- The 3D view uses three.js 0.187.0, the version the map page uses. A copy is
  kept in the page's folder, so the page works offline (owner). That's about
  2.2 MB, because this version has no smaller, minified build.

## Non-goals

- Changing the answers or how they save.
- Showing the scan for lots that aren't in a review.
