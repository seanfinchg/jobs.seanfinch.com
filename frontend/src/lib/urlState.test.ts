import { test } from "node:test";
import assert from "node:assert/strict";
import { parseFilterState, serializeFilterState, type UrlFilterState } from "./urlState.ts";

const DEFAULTS: UrlFilterState = {
  discipline: null,
  search: "",
  locationTags: [],
  roles: [],
  levels: [],
  gradYears: [],
  topOnly: false,
  salaryMin: null,
  hideDefense: false,
};

const FULL: UrlFilterState = {
  discipline: "cs",
  search: "Acme & Co",
  locationTags: ["state:Massachusetts", "remote"],
  roles: ["security", "appsec"],
  levels: ["new-grad", "mid"],
  gradYears: ["2027", "unspecified"],
  topOnly: true,
  salaryMin: 120000,
  hideDefense: true,
};

test("an empty query sets nothing", () => {
  assert.deepEqual(parseFilterState(""), {});
  assert.deepEqual(parseFilterState("?"), {});
});

test("default state serializes to an empty query", () => {
  assert.equal(serializeFilterState(DEFAULTS), "");
});

test("every filter survives a round trip", () => {
  const query = serializeFilterState(FULL);
  assert.ok(query.startsWith("?"));
  assert.deepEqual(parseFilterState(query), FULL);
});

test("list filters use one repeated parameter per value", () => {
  const params = new URLSearchParams(serializeFilterState({ ...DEFAULTS, roles: ["a", "b"] }));
  assert.deepEqual(params.getAll("role"), ["a", "b"]);
});

test("values with commas, spaces and symbols are encoded safely", () => {
  const state = { ...DEFAULTS, locationTags: ["country:Korea, Republic of"], search: "a+b=c?" };
  assert.deepEqual(parseFilterState(serializeFilterState(state)), {
    locationTags: ["country:Korea, Republic of"],
    search: "a+b=c?",
  });
});

test("only the keys present in the query are returned", () => {
  assert.deepEqual(parseFilterState("?level=mid&top=1"), { levels: ["mid"], topOnly: true });
});

test("blank and duplicate list values are dropped", () => {
  assert.deepEqual(parseFilterState("?role=&role=qa&role=qa&role=%20"), { roles: ["qa"] });
});

test("an invalid salary is ignored", () => {
  for (const bad of ["abc", "-5", "0", "12.5", ""]) {
    assert.equal(parseFilterState(`?salary=${bad}`).salaryMin, undefined, bad);
  }
  assert.equal(parseFilterState("?salary=90000").salaryMin, 90000);
});

test("flags accept 1 or true and read anything else as off", () => {
  assert.equal(parseFilterState("?top=1").topOnly, true);
  assert.equal(parseFilterState("?top=true").topOnly, true);
  assert.equal(parseFilterState("?top=0").topOnly, false);
  assert.equal(parseFilterState("?nodefense=yes").hideDefense, false);
});

test("a blank discipline is ignored", () => {
  assert.equal(parseFilterState("?d=").discipline, undefined);
  assert.equal(parseFilterState("?d=finance").discipline, "finance");
});

test("a whitespace-only search is left out of the link", () => {
  assert.equal(serializeFilterState({ ...DEFAULTS, search: "   " }), "");
});

test("parameters owned by someone else are kept", () => {
  const query = serializeFilterState({ ...DEFAULTS, topOnly: true }, "?utm_source=mail&top=0");
  const params = new URLSearchParams(query);
  assert.equal(params.get("utm_source"), "mail");
  assert.equal(params.get("top"), "1");
});

test("clearing a filter removes its parameter", () => {
  const query = serializeFilterState(DEFAULTS, "?d=cs&role=qa&salary=1000");
  assert.equal(query, "");
});
