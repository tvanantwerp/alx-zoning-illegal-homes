import { test } from "node:test";
import assert from "node:assert/strict";
import { roofShape } from "../../site/lot-drawing/roof.js";

/** Splits a convex ring into a fan of triangles. */
const fan = ([ring]) => ring.slice(2).map((_, i) => [0, i + 1, i + 2]);
const outline = [[[[0, 0], [20, 0], [20, 30], [0, 30]]]];
const gable = [
  [[[0, 0, 20], [10, 0, 30], [10, 30, 30], [0, 30, 20]]],
  [[[20, 0, 20], [10, 0, 30], [10, 30, 30], [20, 30, 20]]],
];

test("a roof becomes sloped triangles on walls that reach the ground", () => {
  const { surface } = roofShape(gable, outline, fan);
  // Two triangles on top of each face, and two for each of its four walls.
  assert.equal(surface.length, 2 * (2 + 4 * 2) * 3);
  assert.equal(Math.max(...surface.map((p) => p[2])), 30);
  assert.equal(Math.min(...surface.map((p) => p[2])), 0);
});

test("upright lines are drawn only at the building's corners", () => {
  const { edges } = roofShape(gable, outline, fan);
  const upright = [];
  for (let i = 0; i < edges.length; i += 2) {
    const [a, b] = [edges[i], edges[i + 1]];
    if (a[0] === b[0] && a[1] === b[1]) upright.push(b);
  }
  assert.deepEqual(upright.map(([x, y, z]) => [x, y, z]).sort(), [[0, 0, 20], [0, 30, 20], [20, 0, 20], [20, 30, 20]]);
});
