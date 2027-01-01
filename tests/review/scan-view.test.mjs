import { test } from "node:test";
import assert from "node:assert/strict";
import { decode, sideCoordinates, pointColor, heightLines, noPoints, sideView }
  from "../../alx_zoning_illegal_homes/review/page/scan-view.js";

const file = (o) => ({ origin: [0, 0], ground: 100, angle: 0, outlines: [],
  buildings: [{ city: 9, scan: 16.3 }], points: [13, -20, 163, 1, 0, 0, 0, 0], ...o });

test("decodes tenths into feet", () => {
  const d = decode(file());
  assert.equal(d.count, 2);
  assert.ok(Math.abs(d.x[0] - 1.3) < 1e-6 && Math.abs(d.y[0] + 2) < 1e-6);
  assert.ok(Math.abs(d.z[0] - 16.3) < 1e-5);
  assert.deepEqual([...d.code], [1, 0]);
});
test("side view runs along the long side", () => {
  const along = sideCoordinates(decode(file({ points: [0, 50, 10, 1] })), 90);
  assert.ok(Math.abs(along.u[0] - 5) < 1e-6);
  assert.ok(Math.abs(along.z[0] - 1) < 1e-6);
  const across = sideCoordinates(decode(file({ points: [50, 0, 10, 1] })), 0);
  assert.ok(Math.abs(across.u[0] - 5) < 1e-6);
});
test("passed-through points are pale", () => {
  assert.notEqual(pointColor(3), pointColor(2));
  assert.match(pointColor(3), /rgba\(.*0\.[0-4]\d*\)/);
});
test("height lines skip a missing scan height", () => {
  assert.deepEqual(heightLines(file()), [{ label: "City 9 ft", height: 9, source: "city" },
                                         { label: "Scan 16.3 ft", height: 16.3, source: "scan" }]);
  assert.deepEqual(heightLines(file({ buildings: [{ city: 5, scan: null }] })),
                   [{ label: "City 5 ft", height: 5, source: "city" }]);
  const two = heightLines(file({ buildings: [{ city: 9, scan: 16 }, { city: 8, scan: 8.5 }] }));
  assert.equal(two[2].label, "City 8 ft (building 2)");
});
test("draws nothing but a note when there are no points", () => {
  assert.equal(noPoints(file({ points: [] })), "The scan has no points here.");
  assert.equal(noPoints(file()), null);
});
test("side view keeps only the slice through the building", () => {
  // A 10 by 4 ft building along x; one point beside it, one 20 ft off to the side.
  const outline = [[-50, -20], [50, -20], [50, 20], [-50, 20], [-50, -20]];
  const view = sideView(file({ outlines: [outline], points: [0, 30, 50, 1, 0, 200, 50, 2] }));
  assert.equal(view.count, 1);
});
test("side view height stops a little above the highest line", () => {
  const view = sideView(file({ points: [0, 0, 590, 3, 0, 0, 50, 1] }));
  assert.ok(view.top < 30 && view.top > 16.3);
  assert.equal(view.tallest, 59);
});
test("the heights the rules check become solid lines, one per source", async () => {
  const { checkedLines } = await import("../../alx_zoning_illegal_homes/review/page/scan-view.js");
  const item = { checked: {
    "Laser scan": [{ name: "Height", measured: 32.5, required: 35, status: "passes" },
                   { name: "Height near the street", measured: 30, required: 35, status: "passes" }],
    "City's data": [{ name: "Height", measured: 24.1, required: 35, status: "passes" }] } };
  assert.deepEqual(checkedLines(item), [
    { label: "rules 32.5 ft", height: 32.5, source: "scan" },
    { label: "rules 24.1 ft", height: 24.1, source: "city" }]);
  assert.deepEqual(checkedLines({}), []);
});
test("garage rows draw the garage's measured height, never the house's", async () => {
  const { checkedLines } = await import("../../alx_zoning_illegal_homes/review/page/scan-view.js");
  const rows = (garage) => [{ name: "Height", measured: 21.3, required: 45, status: "passes" },
    ...(garage == null ? [] : [{ name: "Accessory building height", measured: garage, required: 21.3, status: "fails" }])];
  const item = { kind: "missing-garage", checked: { "City's data": rows(4.2), "Laser scan": rows(null) } };
  assert.deepEqual(checkedLines(item), [
    { label: "rules 4.2 ft", height: 4.2, source: "city" }]);
});
