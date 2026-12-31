/** How close a roof corner must be to a corner of the building's outline to stand over it, in feet. */
const SAME_CORNER = 0.3;

/**
 * Turns a building's measured roof into triangles and lines.
 *
 * `roof` is a list of faces, each a list of rings (the outer one first, then
 * holes) of [x, y, height] points. `outline` is the building's polygon list.
 * `triangulate` splits a face's rings into triangles, given as triples of
 * positions in the list of all the face's points.
 * Returns `surface`, the corners of triangles covering every face and the
 * walls below its edges, and `edges`, the ends of the lines to draw: around
 * each face, along the ground, and up the building's corners. Walls between
 * two faces that meet are inside the building, where nobody sees them.
 */
export function roofShape(roof, outline, triangulate) {
  const surface = [], edges = [];
  const corners = outline.flat(2);
  const standsOnCorner = ([x, y]) => corners.some(([cx, cy]) => Math.hypot(cx - x, cy - y) < SAME_CORNER);
  for (const rings of roof) {
    const points = rings.flat();
    for (const triangle of triangulate(rings)) surface.push(...triangle.map((i) => points[i]));
    for (const ring of rings) {
      ring.forEach((a, i) => {
        const b = ring[(i + 1) % ring.length];
        const [below, belowNext] = [[a[0], a[1], 0], [b[0], b[1], 0]];
        surface.push(below, belowNext, b, below, b, a);
        edges.push(a, b);
        if (standsOnCorner(a)) edges.push(below, a);
      });
    }
  }
  for (const ring of outline.flat()) {
    ring.forEach(([x, y], i) => {
      const [nextX, nextY] = ring[(i + 1) % ring.length];
      edges.push([x, y, 0], [nextX, nextY, 0]);
    });
  }
  return { surface, edges };
}
