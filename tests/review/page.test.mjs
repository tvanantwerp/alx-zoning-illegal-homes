import { test } from "node:test";
import assert from "node:assert/strict";
import { earthLink, choices, rowHtml, progress, changedSinceAnswered, orphans, inOrder }
  from "../../alx_zoning_illegal_homes/review/page/review.js";

const CITY = "City's data", SCAN = "Laser scan";
const item = (o) => ({
  id: "garage-height:1.0,2.0", address: "12 E OAK ST", question: "Garage or shed height",
  values: { [CITY]: "9 ft", [SCAN]: "16.3 ft" },
  status: { [CITY]: "ok", [SCAN]: "illegal" },
  reasons: { [CITY]: [], [SCAN]: ["Too tall."] },
  lat: 38.81, lon: -77.05, ground: 50, ...o });
const review = { sources: [CITY, SCAN], items: [item(), item({ id: "b" })] };
const all = choices(review);

test("builds the Earth link at the building", () => {
  assert.equal(earthLink(item()),
    "https://earth.google.com/web/@38.810000,-77.050000,15.2a,120d,35y,0h,60t,0r");
});
test("offers each source plus the two extra choices", () => {
  assert.deepEqual(all, [CITY, SCAN, "Too close to call", "Neither is right"]);
});
test("marks the saved choice", () => {
  const html = rowHtml(item(), { answer: SCAN, note: "", values: item().values }, all);
  assert.match(html, /value="Laser scan" checked/);
  assert.doesNotMatch(html, /value="City&#39;s data" checked/);
});
test("shows the answer now and switched", () => {
  const html = rowHtml(item(), null, all);
  assert.match(html, /no problem found/);
  assert.match(html, /illegal/);
  assert.match(html, /Too tall\./);
  assert.match(html, /target="_blank" rel="noopener"/);
});
test("escapes notes and addresses", () => {
  const html = rowHtml(item({ address: "<b>1 A ST</b>" }),
                       { answer: SCAN, note: "<b>tall</b> & \"wide\"", values: item().values }, all);
  assert.doesNotMatch(html, /<b>/);
  assert.match(html, /&lt;b&gt;tall&lt;\/b&gt; &amp; &quot;wide&quot;/);
});
test("counts progress only for listed items", () => {
  assert.deepEqual(progress(review, { b: { answer: SCAN }, gone: { answer: CITY } }),
                   { answered: 1, total: 2 });
});
test("flags an answer whose values changed", () => {
  assert.equal(changedSinceAnswered(item(), { values: item().values }), false);
  assert.equal(changedSinceAnswered(item(), { values: { [CITY]: "8 ft", [SCAN]: "16.3 ft" } }), true);
  assert.match(rowHtml(item(), { answer: SCAN, note: "", values: { [CITY]: "8 ft" } }, all),
               /The data changed since you answered/);
});
test("lists answers whose item is gone", () => {
  assert.deepEqual(orphans(review, { b: { answer: SCAN }, gone: { answer: CITY } }),
                   [["gone", { answer: CITY }]]);
});
test("saves for one row run one after another, in the order they were made", async () => {
  const done = [];
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const first = inOrder("row", async () => { await wait(30); done.push("old pick"); });
  const second = inOrder("row", async () => { done.push("new pick"); });
  await Promise.all([first, second]);
  assert.deepEqual(done, ["old pick", "new pick"]);
});
test("a failed save doesn't stop the next one", async () => {
  const failed = inOrder("row2", async () => { throw new Error("offline"); });
  await assert.rejects(failed);
  assert.equal(await inOrder("row2", async () => "saved"), "saved");
});
test("shows the heights the rules check under each source", () => {
  const html = rowHtml(item({ checked: { [SCAN]: [{ name: "Height", measured: 32.5, required: 35, status: "passes" }],
                                         [CITY]: [] } }), null, all);
  assert.match(html, /The rules measure: Height 32\.5 ft, limit 35 ft/);
});
test("a garage row lists only the garage's rule, a home row only the home's", () => {
  const rows = [{ name: "Height", measured: 21.3, required: 45, status: "passes" },
                { name: "Accessory building height", measured: 4.2, required: 21.3, status: "fails" }];
  const garage = rowHtml(item({ kind: "garage-height", checked: { [CITY]: rows, [SCAN]: [] } }), null, all);
  assert.match(garage, /Accessory building height 4\.2 ft, limit 21\.3 ft/);
  assert.doesNotMatch(garage, /measure: Height 21\.3/);
  const home = rowHtml(item({ kind: "home-height", checked: { [CITY]: rows, [SCAN]: [] } }), null, all);
  assert.doesNotMatch(home, /Accessory/);
});
test("shows a row's suggestion and its reason", async () => {
  const html = rowHtml(item({ suggestion: { answer: SCAN, reason: "82% of the roof is <high>." } }), null, all);
  assert.match(html, /Suggested: Laser scan/);
  assert.match(html, /82% of the roof is &lt;high&gt;\./);
  assert.match(html, /data-look="no"/);
});
test("marks a row with no suggested answer as needing a look", async () => {
  const sent = rowHtml(item({ suggestion: { answer: null, reason: "Only 4% is higher." } }), null, all);
  assert.match(sent, /Needs your look/);
  assert.match(sent, /data-look="yes"/);
  assert.match(rowHtml(item(), null, all), /data-look="yes"/);
});
test("offers to accept only suggestions in rows not yet answered", async () => {
  const { acceptable } = await import("../../alx_zoning_illegal_homes/review/page/review.js");
  const list = { items: [
    item({ id: "a", suggestion: { answer: SCAN, reason: "r" } }),
    item({ id: "b", suggestion: { answer: SCAN, reason: "r" } }),
    item({ id: "c", suggestion: { answer: null, reason: "r" } }),
    item({ id: "d" })] };
  assert.deepEqual(acceptable(list, { b: { answer: CITY } }).map((i) => i.id), ["a"]);
});
