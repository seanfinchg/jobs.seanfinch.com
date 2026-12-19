// Build info for the footer and /version.json: release version, commit, context, build time.
// Never fails the build: every git call is guarded, and missing values fall back to null.
//   version  BUILD_VERSION (Docker build arg from image.yml), else the exact release tag on
//            HEAD; on a production build without one yet, the number release.yml is about to
//            tag (it runs on the same prod push); otherwise null.
//   commit   BUILD_COMMIT (Docker build arg), COMMIT_REF (Netlify) or git rev-parse HEAD.
//   context  BUILD_CONTEXT or Netlify's CONTEXT, mapped to production | preview | <branch> | local.
//   branch   BUILD_BRANCH (Docker build arg), BRANCH (Netlify) or the checked-out branch.
//   label    what the footer shows beside the commit: the branch on production (prod), else context.
// The production dashboard is built inside the Docker image, which has no .git: there the
// values come only from the build args baked into the image.
import { spawnSync } from "node:child_process";

export interface BuildInfo {
  version: string | null;
  commit: string | null;
  context: string;
  branch: string | null;
  label: string;
  builtAt: string;
}

export type Git = (args: string[]) => string | null;
type Tag = { name: string; sha: string };

const RELEASE_TAG = /^[0-9]{4}\.[0-9]{2}\.[1-9][0-9]*$/;

const runGit: Git = (args) => {
  const result = spawnSync("git", args, {
    encoding: "utf8",
    timeout: 15_000,
    env: { ...process.env, GIT_TERMINAL_PROMPT: "0" },
  });
  return result.status === 0 ? result.stdout.trim() : null;
};

// Same rule as release.yml: YYYY.MM in New York time, N = highest this month + 1.
export const nextVersion = (date: Date, tags: string[]): string => {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
  }).formatToParts(date);
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  const prefix = `${part("year")}.${part("month")}`;
  const highest = tags.reduce((max, tag) => {
    const n = tag.startsWith(`${prefix}.`) && RELEASE_TAG.test(tag) ? Number(tag.split(".")[2]) : 0;
    return n > max ? n : max;
  }, 0);
  return `${prefix}.${highest + 1}`;
};

export const contextLabel = (context: string | undefined, branch: string | null): string => {
  if (context === "production") return "production";
  if (context === "deploy-preview") return "preview";
  if (context === "branch-deploy") return branch ?? "branch";
  return context || "local";
};

// Release tags from `git ls-remote --tags` output ("<sha>\trefs/tags/<name>[^{}]").
export const parseRemoteTags = (lsRemote: string): Tag[] =>
  lsRemote
    .split(/\r?\n/)
    .map((line) => {
      const [sha = "", ref = ""] = line.split("\t");
      return { sha, name: ref.replace(/^refs\/tags\//, "").replace(/\^\{\}$/, "") };
    })
    .filter((tag) => RELEASE_TAG.test(tag.name));

export const resolveVersion = (input: {
  sha: string | null;
  production: boolean;
  tags: Tag[];
  now: Date;
}): string | null => {
  const { sha, production, tags, now } = input;
  const exact = sha ? tags.find((tag) => tag.sha === sha) : undefined;
  if (exact) return exact.name;
  if (production)
    return nextVersion(
      now,
      tags.map((tag) => tag.name),
    );
  return null;
};

// The footer label: production names the branch it was built from, so a prod merge commit
// (titled "Merge pull request #N from .../stage" on GitHub) still reads as prod.
export const stampLabel = (context: string, branch: string | null): string =>
  context === "production" ? branch || "production" : context;

export const getBuildInfo = (
  options: { env?: NodeJS.ProcessEnv; git?: Git; now?: Date } = {},
): BuildInfo => {
  const { env = process.env, git = runGit, now = new Date() } = options;
  const commit = env["BUILD_COMMIT"] || env["COMMIT_REF"] || git(["rev-parse", "HEAD"]) || null;
  const branch =
    env["BUILD_BRANCH"] || env["BRANCH"] || git(["rev-parse", "--abbrev-ref", "HEAD"]) || null;
  const context = contextLabel(env["BUILD_CONTEXT"] || env["CONTEXT"], branch);
  const pinned = env["BUILD_VERSION"];
  let version = pinned && RELEASE_TAG.test(pinned) ? pinned : null;
  if (!version) {
    // Remote tags first (Netlify's clone may not have them); local tags as a fallback.
    const remote = git(["ls-remote", "--tags", "origin"]);
    let tags = remote === null ? [] : parseRemoteTags(remote);
    if (remote === null) {
      const here = new Set((git(["tag", "--points-at", "HEAD"]) ?? "").split(/\r?\n/));
      tags = (git(["tag", "--list"]) ?? "")
        .split(/\r?\n/)
        .filter((name) => RELEASE_TAG.test(name))
        .map((name) => ({ name, sha: here.has(name) && commit ? commit : "" }));
    }
    // Inside the Docker image there is no git and no tags: don't guess a number there.
    const production = context === "production" && tags.length > 0;
    version = resolveVersion({ sha: commit, production, tags, now });
  }
  const label = stampLabel(context, branch);
  return { version, commit, context, branch, label, builtAt: now.toISOString() };
};
