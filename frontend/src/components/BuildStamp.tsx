const REPO = "https://github.com/seanfinchg/jobs.seanfinch.com";
const build = __BUILD_INFO__;
const shortSha = build.commit?.slice(0, 7);
const link = "underline underline-offset-4 hover:text-light-mode";

// "v2026.12.3 · a1b2c3d · prod · Source", so it's clear which commit and branch are live.
export default function BuildStamp() {
  return (
    <span className="ml-3" title={`Built ${build.builtAt}`}>
      {build.version && <>v{build.version} · </>}
      {shortSha && (
        <>
          <a
            href={`${REPO}/commit/${build.commit}`}
            className={link}
            title={`Built from ${build.label} at ${build.commit}`}
          >
            {shortSha}
          </a>
          {" · "}
        </>
      )}
      <>{build.label} · </>
      <a href={REPO} className={link}>
        Source
      </a>
    </span>
  );
}
