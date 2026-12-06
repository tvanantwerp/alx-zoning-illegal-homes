import { test } from "node:test";
import assert from "node:assert/strict";
import { yardLabel } from "../../site/lot-drawing/labels.js";

const garages = { rule: "yard:accessory", name: "Garage and shed setbacks", status: "close" };

test("yard labels say whether the limit is a minimum or a maximum", () => {
  assert.equal(yardLabel({ ...garages, measured: 253, required: 250, unit: "sq ft", limit: "max" }),
               "Garage and shed setbacks 253 sq ft · at most 250 sq ft");
  assert.equal(yardLabel({ ...garages, measured: 0, required: 1, unit: "ft", limit: "min" }),
               "Garage and shed setbacks 0.0 ft · needs 1.0 ft");
});

test("yard labels keep the wording a row already carries", () => {
  const side = { rule: "yard:right", name: "Right side yard", status: "fails", measured: 6.5, required: 9, unit: "ft", limit: "min" };
  assert.equal(yardLabel({ ...side, detail: "its 18.0 ft tall part needs" }),
               "Right side yard 6.5 ft · its 18.0 ft tall part needs 9.0 ft");
  assert.equal(yardLabel({ ...side, rule: "yard:rear", name: "Rear yard", detail: "needs, counting half the alley" }),
               "Rear yard 6.5 ft · needs 9.0 ft, counting half the alley");
});
