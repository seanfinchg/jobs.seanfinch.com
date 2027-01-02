import { test } from "node:test";
import assert from "node:assert/strict";
import { parseLocation } from "./location.ts";

void test("a slash left over from removing Remote is not part of the place", () => {
  assert.deepEqual(parseLocation("New York / Remote").labels, ["New York", "Remote"]);
});

void test("Any Location names no place, so only Remote is shown", () => {
  assert.deepEqual(parseLocation("Any Location / Remote").labels, ["Remote"]);
});

void test("a location that is only Remote and a slash yields just Remote", () => {
  assert.deepEqual(parseLocation("Remote /").labels, ["Remote"]);
});

void test("pipe-separated offices still split into one label each", () => {
  assert.deepEqual(parseLocation("San Francisco, CA | Washington, DC").labels, [
    "San Francisco, CA",
    "Washington, DC",
  ]);
});
