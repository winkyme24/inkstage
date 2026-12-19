import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import { sceneParams } from "./draft-data";

type Schema = components["schemas"];
export type Finding = Schema["ReviewFindingOutput"];
export type FindingState = Schema["ReviewFindingState"];
export type ReviewSource = Schema["ReviewStart"];
export type ReviewRun =
  Schema["ReviewRunDetail"] | Schema["ReviewPayerRunDetail"];
export type ReviewRow = Schema["ReviewCostedRun"];
export type ReviewPreview =
  Schema["ReviewOwnKeysPreview"] | Schema["ReviewPayerPreview"];

export const collection =
  "/api/projects/{project_id}/scenes/{scene_id}/reviews";
const review = "/api/projects/{project_id}/reviews/{run_id}";
export const reviewParams = (project_id: string, run_id: string) => ({
  project_id,
  run_id,
});

export async function listReviews(
  api: Api,
  project: string,
  scene: string,
  offset: number,
  signal: AbortSignal,
) {
  return (
    await api.GET(collection, {
      params: { path: sceneParams(project, scene), query: { offset } },
      signal,
    })
  ).data!;
}

export async function readReview(
  api: Api,
  project: string,
  id: string,
  signal: AbortSignal,
) {
  return (
    await api.GET(review, {
      params: { path: reviewParams(project, id) },
      signal,
    })
  ).data!;
}

export async function previewReview(
  api: Api,
  project: string,
  scene: string,
  body: ReviewSource,
  signal: AbortSignal,
) {
  return (
    await api.POST(
      "/api/projects/{project_id}/scenes/{scene_id}/reviews/preview",
      {
        params: { path: sceneParams(project, scene) },
        body,
        signal,
      },
    )
  ).data!;
}

export async function startReview(
  api: Api,
  project: string,
  scene: string,
  body: ReviewSource,
) {
  return (
    await api.POST(collection, {
      params: { path: sceneParams(project, scene) },
      body,
    })
  ).data!;
}

export async function stopReview(api: Api, project: string, id: string) {
  await api.POST("/api/projects/{project_id}/reviews/{run_id}/stop", {
    params: { path: reviewParams(project, id) },
  });
}

export async function eraseReview(api: Api, project: string, id: string) {
  await api.DELETE(review, { params: { path: reviewParams(project, id) } });
}

export async function changeFinding(
  api: Api,
  project: string,
  id: string,
  finding_id: string,
  state: FindingState,
) {
  return (
    await api.PATCH(
      "/api/projects/{project_id}/reviews/{run_id}/findings/{finding_id}",
      {
        params: { path: { ...reviewParams(project, id), finding_id } },
        body: { state },
      },
    )
  ).data!;
}

export function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function count(value: unknown) {
  return typeof value === "number" ? value : 0;
}

export const severities = ["hard", "soft", "minor"] as const;
export type Severity = (typeof severities)[number];

export function filterFindings(
  findings: Finding[],
  severity: Severity | "all",
  hardOnly: boolean,
  showIgnored: boolean,
) {
  const visible = findings.filter(
    ({ state }) => showIgnored || state !== "ignored",
  );
  return {
    folded: hardOnly
      ? visible.filter(({ severity }) => severity !== "hard").length
      : 0,
    findings: visible.filter((finding) =>
      severity === "all"
        ? !hardOnly || finding.severity === "hard"
        : finding.severity === severity,
    ),
  };
}

export function reviewParagraphs(text: string) {
  const paragraphs: { text: string; start: number; end: number }[] = [];
  let start = 0;
  // Match the server's line boundaries while retaining UTF-16 offsets.
  for (const match of text.matchAll(
    /\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]|$/gu,
  )) {
    const end = match.index;
    const line = text.slice(start, end);
    if (line.trim()) paragraphs.push({ text: line, start, end });
    start = end + match[0].length;
  }
  return paragraphs;
}

export function quoteSegments(text: string, start: number, marks: Finding[]) {
  const end = start + text.length;
  const anchors = marks.filter(
    (mark) =>
      mark.state !== "ignored" &&
      mark.utf16_start >= start &&
      mark.utf16_end <= end &&
      mark.utf16_start < mark.utf16_end,
  );
  const boundaries = [
    ...new Set([
      start,
      end,
      ...anchors.flatMap((mark) => [mark.utf16_start, mark.utf16_end]),
    ]),
  ].sort((left, right) => left - right);
  return boundaries.slice(0, -1).map((from, index) => ({
    start: from,
    text: text.slice(from - start, (boundaries[index + 1] ?? end) - start),
    marks: anchors.filter(
      (mark) => mark.utf16_start <= from && mark.utf16_end > from,
    ),
  }));
}
