import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";

type Schema = components["schemas"];
export type Choices = Schema["ImportChoices"];
export type EntryChoice = Schema["EntryChoice"];
export type HeadingChoice = Schema["HeadingChoice"];
export type HeadingCandidate = Schema["HeadingCandidate"];
export type DoubtfulHeadings = Schema["DoubtfulHeadings"];
export type Entry = Schema["EntryPreview"];
export type Encoding = Schema["ManuscriptEncoding"];
export type Preview = Schema["ManuscriptPreview"];
export type ImportSummary = Schema["ManuscriptImportSummary"];
export type PlannedScene = Schema["PlannedScene"];
export type Receipt = Schema["ImportedManuscript"];
export type Removal = Schema["RemovedManuscript"];
export type Report = Schema["ImportReport"];
export type Finding = Schema["Finding"];
export type SourcePlace = Schema["SourcePlace"];

type Rules = Pick<
  Choices,
  "marker" | "one_chapter" | "sections_as_chapters"
> & {
  doubtful_headings?: DoubtfulHeadings;
};
export type ImportOptions = {
  encoding?: Encoding;
  rules: Rules;
  entriesBySplit: Record<string, readonly EntryChoice[]>;
  headingsByEncoding?: Partial<
    Record<Encoding | "auto", readonly HeadingChoice[]>
  >;
  headingDraft?: {
    mode: DoubtfulHeadings;
    headings: readonly HeadingChoice[];
  };
  after: string;
};
export type Selection = ImportOptions & { file: File };

export const encodings: readonly Encoding[] = [
  "utf-8",
  "gb18030",
  "big5",
  "utf-16",
  "utf-16-le",
  "utf-16-be",
];

export function choices(selection: Selection): Choices {
  return {
    ...selection.rules,
    doubtful_headings: selection.rules.doubtful_headings ?? "auto",
    after_scene_id: selection.after || null,
    entries: [...entryChoices(selection)],
    headings: [...headingChoices(selection)],
  };
}

export function headingLocation({
  part,
  line,
  paragraph,
}: SourcePlace | HeadingChoice) {
  return JSON.stringify([part, line ?? null, paragraph ?? null]);
}

export function originalEntry(
  entry: Entry,
  choice: EntryChoice | undefined,
  findings: readonly Finding[],
): Entry {
  if (choice?.heading == null && choice?.volume_heading == null) return entry;
  const corrections = findings.filter(
    (item) => item.kind === "corrected_heading" && item.entry_id === entry.id,
  );
  const volume =
    choice.volume_heading == null
      ? undefined
      : corrections.find(
          (item) =>
            headingLocation(item.place) === headingLocation(entry.place),
        );
  const chapter =
    choice.heading == null
      ? undefined
      : corrections.find((item) => item !== volume);
  return {
    ...entry,
    heading: chapter?.text ?? entry.heading,
    volume_heading: volume?.text ?? entry.volume_heading,
  };
}

export function headingChoices({ encoding, headingsByEncoding }: Selection) {
  return headingsByEncoding?.[encoding ?? "auto"] ?? [];
}

export function changeHeadings(
  selection: Selection,
  entries: readonly HeadingChoice[],
) {
  return {
    ...selection,
    headingsByEncoding: {
      ...selection.headingsByEncoding,
      [selection.encoding ?? "auto"]: [...entries].sort((left, right) =>
        headingLocation(left).localeCompare(headingLocation(right)),
      ),
    },
  };
}

function splitKey(selection: Selection) {
  const { encoding, rules } = selection;
  const headings = headingChoices(selection);
  const mode = rules.doubtful_headings ?? "auto";
  const base = [
    encoding,
    rules.marker,
    rules.one_chapter,
    rules.sections_as_chapters,
  ];
  return JSON.stringify(
    mode === "auto" && !headings.length ? base : [...base, mode, headings],
  );
}

export function entryChoices(selection: Selection): readonly EntryChoice[] {
  return (selection.entriesBySplit[splitKey(selection)] ?? []).filter(
    changedEntry,
  );
}

function changedEntry(choice: EntryChoice) {
  return (
    choice.heading != null ||
    choice.volume_heading != null ||
    choice.merge ||
    (choice.placement != null && choice.placement !== "scene")
  );
}

export function changeEntries(
  selection: Selection,
  entries: readonly EntryChoice[],
) {
  return {
    ...selection,
    entriesBySplit: {
      ...selection.entriesBySplit,
      [splitKey(selection)]: entries.filter(changedEntry),
    },
  };
}

function form(selection: Selection) {
  const data = new FormData();
  data.set("file", selection.file);
  if (selection.encoding) data.set("encoding", selection.encoding);
  data.set("choices", JSON.stringify(choices(selection)));
  return data;
}

export function hasDifference({
  figures,
  entries_with_difference,
  difference_outside_entries,
}: Report) {
  return (
    figures.difference !== 0 ||
    entries_with_difference.length > 0 ||
    difference_outside_entries !== 0
  );
}

export async function previewManuscript(
  api: Api,
  project: string,
  selection: Selection,
  signal: AbortSignal,
) {
  const { data } = await api.POST(
    "/api/projects/{project_id}/manuscript-import/preview",
    {
      params: { path: { project_id: project } },
      body: { file: selection.file.name },
      bodySerializer: () => form(selection),
      signal,
    },
  );
  return data!;
}

export async function confirmManuscript(
  api: Api,
  project: string,
  selection: Selection,
  preview: Preview,
) {
  const { data } = await api.POST(
    "/api/projects/{project_id}/manuscript-import",
    {
      params: { path: { project_id: project } },
      body: { file: selection.file.name, token: preview.token },
      bodySerializer: () => {
        const data = form(selection);
        data.set("token", preview.token);
        if (hasDifference(preview.report)) {
          data.set(
            "accepted_difference",
            String(preview.report.figures.difference),
          );
        }
        return data;
      },
    },
  );
  return data!;
}

export async function removeManuscript(api: Api, project: string, id: string) {
  const { data } = await api.DELETE(
    "/api/projects/{project_id}/manuscript-import/{import_id}",
    {
      params: { path: { project_id: project, import_id: id } },
    },
  );
  return data!;
}

export function sessionError(error: unknown) {
  return (
    error instanceof ApiError &&
    [
      "auth.authentication_required",
      "auth.password_change_required",
      "auth.origin_not_allowed",
    ].includes(error.code)
  );
}

export async function listManuscriptImports(
  api: Api,
  project: string,
  signal: AbortSignal,
) {
  const { data } = await api.GET(
    "/api/projects/{project_id}/manuscript-import",
    {
      params: { path: { project_id: project } },
      signal,
    },
  );
  return data!;
}
