const REPO = "https://github.com/seanfinchg/jobs.seanfinch.com";
const build = __BUILD_INFO__;
const shortSha = build.commit?.slice(0, 7);
const link = "underline underline-offset-4 hover:text-light-mode";

// "v2026.12.3 · a1b2c3d · Source" (plus the context off production), so it's clear what's live.
export default function BuildStamp() {
  return (
    <span className="ml-3" title={`Built ${build.builtAt}`}>
      {build.version && <>v{build.version} · </>}
      {shortSha && (
        <>
          <a href={`${REPO}/commit/${build.commit}`} className={link}>
            {shortSha}
          </a>
          {" · "}
        </>
      )}
      {build.context !== "production" && <>{build.context} · </>}
      <a href={REPO} className={link}>
        Source
      </a>
    </span>
  );
}
