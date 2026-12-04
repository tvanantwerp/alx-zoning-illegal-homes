import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const page = readFileSync(new URL("../../site/index.html", import.meta.url), "utf8");

/**
 * Pulls the lot summary card's `describe` function out of the page and runs it on
 * its own, with the few page helpers it needs. Ordinary rules stay off.
 */
function loadDescribe() {
  const helpers = page.match(/const escapeHtml = .*\n.*const asList = .*\n/)[0];
  const start = page.indexOf("const ruleCount = ");
  const end = page.indexOf("let selectedFeature = null;");
  const context = { SKIPPED: {} };
  vm.runInNewContext(`let ordinaryRules = false;\n${helpers}${page.slice(start, end)}\n` +
                     "globalThis.describe = describe;", context);
  return context.describe;
}

const describe = loadDescribe();
const facts = { lot_area: 4900, width: 49.2, frontage: 50, height: 32.4 };
const factsLine = "Lot: 4,900 sq ft · Width: 49 ft · Street frontage: 50 ft · Height: about 32 ft";

test("the full report shows the lot facts for a lot that is only too close to call", () => {
  const html = describe({ status: "close", address: "1 Main St", close: ["Lot is close."], ...facts }, true);
  assert.ok(html.includes("Too close to call:"));
  assert.ok(html.includes(factsLine));
});

test("the full report shows the lot facts for an illegal lot", () => {
  const html = describe({ status: "illegal", address: "1 Main St", reasons: ["Too small."], ...facts }, true);
  assert.ok(html.includes("Could not be built today:"));
  assert.ok(html.includes(factsLine));
});

test("the hover card leaves the lot facts out", () => {
  const html = describe({ status: "close", address: "1 Main St", close: ["Lot is close."], ...facts }, false);
  assert.ok(!html.includes("Lot: 4,900 sq ft"));
});
