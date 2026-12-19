import { test } from "node:test";
import assert from "node:assert/strict";
import {
  contextLabel,
  getBuildInfo,
  nextVersion,
  parseRemoteTags,
  resolveVersion,
  stampLabel,
} from "./build-info.ts";

const NOW = new Date("2026-12-17T18:00:00Z");
const SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678";

test("nextVersion matches release.yml numbering", () => {
  assert.equal(nextVersion(NOW, []), "2026.12.1");
  assert.equal(nextVersion(NOW, ["2026.12.2", "2026.12.10", "2026.11.7"]), "2026.12.11");
  // 02:00 UTC on Jan 1 is still Dec 31 in New York.
  assert.equal(nextVersion(new Date("2027-01-01T02:00:00Z"), ["2026.12.3"]), "2026.12.4");
});

test("contextLabel maps Netlify contexts", () => {
  assert.equal(contextLabel("production", "prod"), "production");
  assert.equal(contextLabel("deploy-preview", "feat/x"), "preview");
  assert.equal(contextLabel("branch-deploy", "dev"), "dev");
  assert.equal(contextLabel(undefined, null), "local");
});

test("parseRemoteTags keeps release tags and peels annotated ones", () => {
  const out = [`${SHA}\trefs/tags/2026.12.3^{}`, `eeee\trefs/tags/v1.0`].join("\n");
  assert.deepEqual(parseRemoteTags(out), [{ sha: SHA, name: "2026.12.3" }]);
});

test("resolveVersion prefers the exact tag, predicts on production, else null", () => {
  const tags = [{ name: "2026.12.2", sha: SHA }];
  assert.equal(resolveVersion({ sha: SHA, production: false, tags, now: NOW }), "2026.12.2");
  const untagged = [{ name: "2026.12.2", sha: "old" }];
  assert.equal(
    resolveVersion({ sha: SHA, production: true, tags: untagged, now: NOW }),
    "2026.12.3",
  );
  assert.equal(resolveVersion({ sha: SHA, production: false, tags: untagged, now: NOW }), null);
});

test("Docker build uses the baked-in args and never guesses without git", () => {
  const docker = getBuildInfo({
    env: {
      BUILD_VERSION: "2026.12.4",
      BUILD_COMMIT: SHA,
      BUILD_CONTEXT: "production",
      BUILD_BRANCH: "prod",
    },
    git: () => "master",
    now: NOW,
  });
  assert.equal(docker.branch, "prod");
  assert.equal(docker.label, "prod");
  assert.equal(docker.version, "2026.12.4");
  assert.equal(docker.commit, SHA);
  const bare = getBuildInfo({ env: { BUILD_CONTEXT: "production" }, git: () => null, now: NOW });
  assert.equal(bare.version, null);
  assert.equal(bare.commit, null);
});

test("stampLabel names the branch on production, else the context", () => {
  assert.equal(stampLabel("production", "prod"), "prod");
  assert.equal(stampLabel("production", null), "production");
  assert.equal(stampLabel("preview", "feat/x"), "preview");
  assert.equal(stampLabel("dev", "dev"), "dev");
});
