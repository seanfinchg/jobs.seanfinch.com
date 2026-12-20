import BuildStamp from "@/components/BuildStamp";

// Shared by the results page and both first-launch pickers, so the live build
// (version, commit, Source) is visible from the very first screen.
export default function SiteFooter({ className = "" }: { className?: string }): React.JSX.Element {
  return (
    <footer
      className={`border-t border-white/10 pt-4 text-xs text-ultra-light-mode/60 ${className}`}
    >
      <a href="/llms.txt" className="underline underline-offset-4 hover:text-light-mode">
        Data / API
      </a>
      <BuildStamp />
    </footer>
  );
}
