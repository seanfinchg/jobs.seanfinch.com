// The dashboard's filters, mirrored into the page's query string so a reload
// keeps them and a copied link opens the same view. Pure string-in,
// string-out helpers with no imports, so node:test can run them directly.

export interface UrlFilterState {
  discipline: string | null;
  search: string;
  locationTags: string[];
  roles: string[];
  levels: string[];
  gradYears: string[];
  topOnly: boolean;
  salaryMin: number | null;
  hideDefense: boolean;
}

// Short, stable parameter names: they end up in links people share, so
// renaming one breaks every link already sent.
const PARAM = {
  discipline: "d",
  search: "q",
  locationTags: "loc",
  roles: "role",
  levels: "level",
  gradYears: "grad",
  topOnly: "top",
  salaryMin: "salary",
  hideDefense: "nodefense",
} as const;

const OWN_PARAMS = new Set<string>(Object.values(PARAM));

function readList(params: URLSearchParams, name: string): string[] | undefined {
  if (!params.has(name)) return undefined;
  const values = params
    .getAll(name)
    .map((v) => v.trim())
    .filter((v) => v !== "");
  return [...new Set(values)];
}

function readFlag(params: URLSearchParams, name: string): boolean | undefined {
  const value = params.get(name);
  if (value === null) return undefined;
  return value === "1" || value === "true";
}

/** Reads whichever filters the query string sets. Keys it does not set are
 * left out, so the caller can fall back to its own default for each. */
export function parseFilterState(query: string): Partial<UrlFilterState> {
  const params = new URLSearchParams(query);
  const state: Partial<UrlFilterState> = {};

  const discipline = params.get(PARAM.discipline)?.trim();
  if (discipline) state.discipline = discipline;

  const search = params.get(PARAM.search);
  if (search !== null) state.search = search;

  const locationTags = readList(params, PARAM.locationTags);
  if (locationTags) state.locationTags = locationTags;
  const roles = readList(params, PARAM.roles);
  if (roles) state.roles = roles;
  const levels = readList(params, PARAM.levels);
  if (levels) state.levels = levels;
  const gradYears = readList(params, PARAM.gradYears);
  if (gradYears) state.gradYears = gradYears;

  const topOnly = readFlag(params, PARAM.topOnly);
  if (topOnly !== undefined) state.topOnly = topOnly;
  const hideDefense = readFlag(params, PARAM.hideDefense);
  if (hideDefense !== undefined) state.hideDefense = hideDefense;

  const salary = params.get(PARAM.salaryMin)?.trim();
  if (salary && /^\d+$/.test(salary) && Number(salary) > 0) {
    state.salaryMin = Number(salary);
  }

  return state;
}

/** The query string (with its leading "?", or "" when nothing is set) for
 * `state`. Filters at their defaults are left out to keep links short, and
 * any parameter this module does not own is kept from `currentQuery`. */
export function serializeFilterState(state: UrlFilterState, currentQuery = ""): string {
  const params = new URLSearchParams();
  for (const [key, value] of new URLSearchParams(currentQuery)) {
    if (!OWN_PARAMS.has(key)) params.append(key, value);
  }

  if (state.discipline) params.set(PARAM.discipline, state.discipline);
  if (state.search.trim()) params.set(PARAM.search, state.search);
  for (const tag of state.locationTags) params.append(PARAM.locationTags, tag);
  for (const role of state.roles) params.append(PARAM.roles, role);
  for (const level of state.levels) params.append(PARAM.levels, level);
  for (const year of state.gradYears) params.append(PARAM.gradYears, year);
  if (state.topOnly) params.set(PARAM.topOnly, "1");
  if (state.salaryMin != null && state.salaryMin > 0) {
    params.set(PARAM.salaryMin, String(state.salaryMin));
  }
  if (state.hideDefense) params.set(PARAM.hideDefense, "1");

  const query = params.toString();
  return query ? `?${query}` : "";
}
