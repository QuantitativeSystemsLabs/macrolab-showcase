// Decision 194(2): the header script's visible group name follows the new label; the dot logic is unchanged.
import test from "node:test";
import assert from "node:assert/strict";
import { GROUP_NAME, dotState } from "../../static/js/nav_core.js";

test("the Lab 1 freshness group reads Manager Attribution data", () => {
  assert.equal(GROUP_NAME.lab1, "Manager Attribution data");
  assert.equal(GROUP_NAME.curves, "Curves");
});

test("the header dot's rule is unchanged", () => {
  assert.equal(dotState([]), "unknown");
});
