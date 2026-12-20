import SiteFooter from "@/components/SiteFooter";

export interface DisciplineOption {
  key: string;
  label: string;
}

interface DisciplinePickerProps {
  options: DisciplineOption[];
  counts: Record<string, number>;
  onSelect: (key: string) => void;
  onSelectEverything: () => void;
}

// First-load gate, page 1 of 2: a fixed, small set of top-level disciplines
// (not the full fields.json list -- that's page 2, RolePicker, scoped to
// whichever of these gets picked here). "See everything" is a real,
// equally-first-class option (onSelectEverything) rather than an
// afterthought -- a multi-discipline viewer shouldn't have to fight the
// picker to get back to the unfiltered view.
export default function DisciplinePicker({
  options,
  counts,
  onSelect,
  onSelectEverything,
}: DisciplinePickerProps): React.JSX.Element {
  return (
    <div className="flex min-h-screen flex-col bg-ultra-dark-mode px-6 font-raleway text-ultra-light-mode">
      <main className="mx-auto flex w-full max-w-2xl flex-1 animate-fade-up flex-col justify-center py-10 text-center">
        <h1 className="font-jost text-3xl font-semibold text-light-mode">What field are you in?</h1>
        <p className="mt-2 text-sm text-ultra-light-mode/60">
          Pick one to narrow the job search to it, or see everything. You can change this later.
        </p>

        <div className="mt-8 grid grid-cols-1 gap-3 sm:grid-cols-3">
          {options.map((option) => (
            <button
              key={option.key}
              type="button"
              onClick={() => onSelect(option.key)}
              className="rounded-md border border-white/10 bg-dark-mode px-4 py-6 text-center text-light-mode
                         transition-colors hover:border-accent/50 hover:bg-dark-mode/70 focus:outline-none
                         focus:ring-2 focus:ring-accent/50"
            >
              <span className="font-medium">{option.label}</span>
              {/* 0 before field-counts.json has loaded reads the same as "this
                  discipline genuinely has no matches yet" -- both are
                  accurate in the moment, and the real count replaces it the
                  instant the fetch resolves. */}
              <span className="mt-1 block text-xs text-ultra-light-mode/60">
                {counts[option.key] ?? 0} roles
              </span>
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={onSelectEverything}
          className="mt-6 text-sm text-ultra-light-mode/60 underline underline-offset-4 hover:text-light-mode"
        >
          See everything instead
        </button>
      </main>
      <SiteFooter className="mx-auto mb-6 w-full max-w-2xl text-center" />
    </div>
  );
}
